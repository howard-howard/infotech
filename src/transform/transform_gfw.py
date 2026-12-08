"""Transform Global Fishing Watch (GFW) daily AIS CSVs into DuckDB staging tables.

Cleans vessel-activity records for the Natuna Sea (WPPNRI 711), indexes each
0.01-degree grid cell with H3 (hexagonal map grid, resolution 6), joins lookup
dimensions, and writes staging tables to DuckDB.

Inputs:
    Clipped GFW CSVs in data\\transform\\gfw (or raw CSVs in
    data\\raw\\gfw if fewer than 1,461 clipped files exist), plus
    dim_flag.parquet, dim_gear.parquet, and dim_waktu.parquet in
    data\\load.

Outputs:
    Dim_Lokasi_Fishing and Fact_Fishing tables in
    data\\transform\\gfw_transformed.duckdb.

Usage:
    python src/transform/transform_gfw.py
"""

import os
import time
from pathlib import Path

import duckdb
import h3
import polars as pl

# Paths and Natuna Sea (WPPNRI 711) bounding box.
DATA_ROOT = Path(os.getenv("DATA_DIR", "data"))
RAW_GFW_DIR = DATA_ROOT / "raw" / "gfw"
CLIPPED_GFW_DIR = DATA_ROOT / "transform" / "gfw"
LOAD_DIR = DATA_ROOT / "load"
TRANSFORM_DIR = DATA_ROOT / "transform"
STAGING_GFW_DB = TRANSFORM_DIR / "gfw_transformed.duckdb"

DIM_FLAG_PARQUET = LOAD_DIR / "dim_flag.parquet"
DIM_GEAR_PARQUET = LOAD_DIR / "dim_gear.parquet"
DIM_WAKTU_PARQUET = LOAD_DIR / "dim_waktu.parquet"

MIN_LAT = -3.226
MAX_LAT = 4.800
MIN_LON = 102.681
MAX_LON = 110.304
H3_RESOLUTION = 6


def clean_gfw_lazyframe(
    lf_raw: pl.LazyFrame,
    min_lat: float = MIN_LAT,
    max_lat: float = MAX_LAT,
    min_lon: float = MIN_LON,
    max_lon: float = MAX_LON,
) -> pl.LazyFrame:
    """Filter GFW rows to valid Natuna records, derive waktu_key, and fill null labels.

    Keeps rows within the bounding box where 0 <= fishing_hours <= hours and
    mmsi_present >= 0, and fills missing flag/geartype values with 'UNK'/'unknown'.
    """
    return (
        lf_raw.filter(
            pl.col("cell_ll_lat").is_between(min_lat, max_lat)
            & pl.col("cell_ll_lon").is_between(min_lon, max_lon)
            & pl.col("hours").is_not_null()
            & pl.col("fishing_hours").is_not_null()
            & pl.col("mmsi_present").is_not_null()
            & (pl.col("hours") >= 0.0)
            & (pl.col("fishing_hours") >= 0.0)
            & (pl.col("fishing_hours") <= pl.col("hours"))
            & (pl.col("mmsi_present") >= 0)
        )
        .with_columns(
            [
                pl.col("cell_ll_lat").round(2).alias("latitude"),
                pl.col("cell_ll_lon").round(2).alias("longitude"),
                pl.col("date")
                .str.replace_all("-", "")
                .cast(pl.Int32)
                .alias("waktu_key"),
                pl.col("flag").fill_null("UNK"),
                pl.col("geartype").fill_null("unknown"),
            ]
        )
        .select(
            [
                "waktu_key",
                "latitude",
                "longitude",
                "flag",
                "geartype",
                "hours",
                "fishing_hours",
                "mmsi_present",
            ]
        )
    )


def build_dim_lokasi_fishing(
    df_cleaned: pl.DataFrame, h3_resolution: int = H3_RESOLUTION
) -> pl.DataFrame:
    """Build Dim_Lokasi_Fishing with sequential lokasi_key_fishing IDs and H3 hex IDs."""
    if df_cleaned.is_empty():
        return pl.DataFrame(
            schema={
                "lokasi_key_fishing": pl.Int32,
                "latitude": pl.Float64,
                "longitude": pl.Float64,
                "hex_id": pl.String,
            }
        )

    unique_coords = (
        df_cleaned.select(["latitude", "longitude"])
        .unique()
        .sort(["latitude", "longitude"])
    )

    # Offset by +0.005 degrees to index the center of each 0.01-degree lower-left cell.
    hex_ids = [
        h3.latlng_to_cell(float(lat) + 0.005, float(lon) + 0.005, h3_resolution)
        for lat, lon in zip(
            unique_coords["latitude"].to_list(),
            unique_coords["longitude"].to_list(),
        )
    ]

    return (
        unique_coords.with_columns(pl.Series("hex_id", hex_ids, dtype=pl.String))
        .with_row_index(name="lokasi_key_fishing", offset=1)
        .with_columns(pl.col("lokasi_key_fishing").cast(pl.Int32))
        .select(["lokasi_key_fishing", "latitude", "longitude", "hex_id"])
    )


def build_fact_fishing(
    df_cleaned: pl.DataFrame,
    dim_waktu: pl.DataFrame,
    dim_lokasi_fishing: pl.DataFrame,
    dim_flag: pl.DataFrame,
    dim_gear: pl.DataFrame,
) -> pl.DataFrame:
    """Join cleaned GFW records to dimension keys and sum metrics per day/cell/flag/gear."""
    return (
        df_cleaned.lazy()
        .join(dim_waktu.lazy(), on="waktu_key", how="inner")
        .join(
            dim_lokasi_fishing.lazy().select(["lokasi_key_fishing", "latitude", "longitude"]),
            on=["latitude", "longitude"],
            how="inner",
        )
        .join(dim_flag.lazy(), left_on="flag", right_on="nama_flag", how="inner")
        .join(dim_gear.lazy(), left_on="geartype", right_on="nama_geartype", how="inner")
        .group_by(["waktu_key", "lokasi_key_fishing", "flag_key", "geartype_key"])
        .agg(
            [
                pl.col("hours").sum().round(4).alias("hours"),
                pl.col("fishing_hours").sum().round(4).alias("fishing_hours"),
                pl.col("mmsi_present").sum().cast(pl.Int64).alias("mmsi_present"),
            ]
        )
        .sort(["waktu_key", "lokasi_key_fishing", "flag_key", "geartype_key"])
        .collect()
    )


def main() -> None:  # pragma: no cover
    """Scan GFW daily CSVs, build Dim_Lokasi_Fishing and Fact_Fishing, and save to DuckDB."""
    t0 = time.perf_counter()
    print("=" * 72)
    print("RUNNING POLARS GFW (AIS FISHING EFFORT) SPATIAL TRANSFORMATION")
    print("=" * 72)

    TRANSFORM_DIR.mkdir(parents=True, exist_ok=True)

    # Prefer pre-clipped Natuna CSVs (from get_gfw.py) when all 1,461 days are present.
    clipped_files = sorted(CLIPPED_GFW_DIR.rglob("*.csv")) if CLIPPED_GFW_DIR.exists() else []
    source_files = clipped_files if len(clipped_files) >= 1461 else sorted(RAW_GFW_DIR.rglob("*.csv"))
    if not source_files:
        raise FileNotFoundError(f"No GFW CSV files found in {RAW_GFW_DIR}")

    print(f"Scanning {len(source_files):,} GFW daily CSV files with Polars...")

    lf_raw = pl.scan_csv(
        source_files,
        schema_overrides={
            "date": pl.String,
            "cell_ll_lat": pl.Float64,
            "cell_ll_lon": pl.Float64,
            "flag": pl.String,
            "geartype": pl.String,
            "hours": pl.Float64,
            "fishing_hours": pl.Float64,
            "mmsi_present": pl.Int64,
        },
    )
    df_cleaned = clean_gfw_lazyframe(lf_raw).collect()

    print(f"Filtered valid GFW records in Natuna BBox: {df_cleaned.height:,} rows.")

    # Build Dim_Lokasi_Fishing with deterministic sequential IDs (for incremental loads,
    # preserve existing coordinate-to-key mappings in a persistent lookup table).
    print("Generating Uber H3 indexes ('hex_id') for unique 0.01-degree grid coordinates...")
    dim_lokasi_fishing = build_dim_lokasi_fishing(df_cleaned, H3_RESOLUTION)

    # Load lookup dimensions and build Fact_Fishing.
    dim_flag = pl.read_parquet(DIM_FLAG_PARQUET).select(
        [pl.col("flag_key").cast(pl.Int16), pl.col("nama_flag")]
    )
    dim_gear = pl.read_parquet(DIM_GEAR_PARQUET).select(
        [pl.col("gear_key").cast(pl.Int16).alias("geartype_key"), pl.col("nama_geartype")]
    )
    dim_waktu = pl.read_parquet(DIM_WAKTU_PARQUET).select(
        [pl.col("waktu_key").cast(pl.Int32)]
    )

    fact_fishing = build_fact_fishing(
        df_cleaned, dim_waktu, dim_lokasi_fishing, dim_flag, dim_gear
    )

    if STAGING_GFW_DB.exists():
        STAGING_GFW_DB.unlink()

    with duckdb.connect(str(STAGING_GFW_DB)) as con:
        con.register("df_dim_fishing", dim_lokasi_fishing)
        con.register("df_fact_fishing", fact_fishing)
        con.execute("CREATE TABLE Dim_Lokasi_Fishing AS SELECT * FROM df_dim_fishing;")
        con.execute("CREATE TABLE Fact_Fishing AS SELECT * FROM df_fact_fishing;")

    print(
        f"Saved GFW staging DB ({STAGING_GFW_DB.name}): "
        f"Dim_Lokasi_Fishing={dim_lokasi_fishing.height:,} rows, "
        f"Fact_Fishing={fact_fishing.height:,} rows in {time.perf_counter() - t0:.2f}s."
    )


if __name__ == "__main__":  # pragma: no cover
    main()
