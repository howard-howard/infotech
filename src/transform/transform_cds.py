"""Transform raw Copernicus ERA5 GRIB1 weather tiles into daily DuckDB staging tables.

Decodes hourly GRIB1 (binary weather grid format) tiles for the Natuna Sea,
converts units, computes daily atmospheric and ocean-wave aggregates, assigns
H3 (hexagonal map grid, resolution 6) cell IDs, and writes staging tables.

Inputs:
    Monthly GRIB1 tile files in data\\raw\\cds\\<year>\\ and
    data\\raw\\cds\\mwp\\<year>\\.

Outputs:
    Dim_Lokasi_C3S and Fact_Cuaca tables in
    data\\transform\\cds_transformed.duckdb.

Usage:
    python src/transform/transform_cds.py
"""

import calendar
import os
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Dict, List, Tuple

import duckdb
import h3
import numpy as np
import polars as pl

# Paths and processing settings.
DATA_ROOT = Path(os.getenv("DATA_DIR", "data"))
RAW_CDS_DIR = DATA_ROOT / "raw" / "cds"
RAW_MWP_DIR = RAW_CDS_DIR / "mwp"
TRANSFORM_DIR = DATA_ROOT / "transform"
STAGING_CDS_DB = TRANSFORM_DIR / "cds_transformed.duckdb"

START_YEAR = 2021
END_YEAR = 2024
NUM_TILES = 20
H3_RESOLUTION = 6

# ERA5 GRIB1 parameter codes (ECMWF Table 128).
PARAM_SST = 34
PARAM_MSL = 151
PARAM_U10 = 165
PARAM_V10 = 166
PARAM_TP = 228
PARAM_SWH = 229
PARAM_MWD = 230
PARAM_MWP = 232


# Binary GRIB1 decoder (reads raw ERA5 tiles without external C libraries).
def _ibm_to_float(b: bytes) -> float:
    """Convert a 4-byte IBM mainframe float (used in GRIB1) to a Python float."""
    u = int.from_bytes(b, "big")
    if u == 0:
        return 0.0
    sign = -1.0 if (u >> 31) else 1.0
    exp = ((u >> 24) & 0x7F) - 64
    mant = (u & 0xFFFFFF) / 16777216.0
    return sign * mant * (16.0**exp)


def _signed_24bit(b: bytes) -> int:
    """Decode GRIB1 3-byte sign-magnitude coordinate integer (millidegrees)."""
    v = int.from_bytes(b, "big")
    return -(v & 0x7FFFFF) if (v & 0x800000) else v


def decode_grib_tile(
    file_path: Path,
) -> Tuple[Dict[int, np.ndarray], Dict[int, Tuple[np.ndarray, np.ndarray, np.ndarray]]]:
    """Decode all hourly GRIB1 messages in a tile file into NumPy arrays.

    Returns:
        (values_by_param, grid_by_param), keyed by ECMWF parameter code.
        Each grid entry holds (valid_lats, valid_lons, land_sea_mask).
    """
    data = file_path.read_bytes()
    n_bytes = len(data)
    pos = 0

    raw_lists: Dict[int, List[np.ndarray]] = {}
    grid_meta: Dict[int, Tuple[int, int, np.ndarray, np.ndarray]] = {}
    masks: Dict[int, np.ndarray] = {}

    while pos < n_bytes:
        # Section 0 (Indicator) and Section 1 (PDS = Product Definition Section).
        total_len = int.from_bytes(data[pos + 4 : pos + 7], "big")
        pds_len = int.from_bytes(data[pos + 8 : pos + 11], "big")
        flags = data[pos + 15]
        param = data[pos + 16]

        d_raw = int.from_bytes(data[pos + 34 : pos + 36], "big")
        dec_scale = -(d_raw & 0x7FFF) if (d_raw & 0x8000) else d_raw

        # Section 2 (GDS = Grid Definition Section) gives grid dimensions and lat/lon bounds.
        gds_pos = pos + 8 + pds_len
        gds_len = int.from_bytes(data[gds_pos : gds_pos + 3], "big")

        if param not in grid_meta:
            ni = int.from_bytes(data[gds_pos + 6 : gds_pos + 8], "big")
            nj = int.from_bytes(data[gds_pos + 8 : gds_pos + 10], "big")
            la1 = _signed_24bit(data[gds_pos + 10 : gds_pos + 13]) / 1000.0
            lo1 = _signed_24bit(data[gds_pos + 13 : gds_pos + 16]) / 1000.0
            la2 = _signed_24bit(data[gds_pos + 17 : gds_pos + 20]) / 1000.0
            lo2 = _signed_24bit(data[gds_pos + 20 : gds_pos + 23]) / 1000.0

            lats = np.round(np.linspace(la1, la2, nj), 2)
            lons = np.round(np.linspace(lo1, lo2, ni), 2)
            lat_grid, lon_grid = np.meshgrid(lats, lons, indexing="ij")
            grid_meta[param] = (ni, nj, lat_grid.ravel(), lon_grid.ravel())
            raw_lists[param] = []

        ni, nj, _, _ = grid_meta[param]
        bms_pos = gds_pos + gds_len

        # Section 3 (BMS = Bitmap Section, optional) masks out land/missing grid cells.
        if flags & 0x40:
            bms_len = int.from_bytes(data[bms_pos : bms_pos + 3], "big")
            if param not in masks:
                bms_bytes = np.frombuffer(
                    data, dtype=np.uint8, count=bms_len - 6, offset=bms_pos + 6
                )
                masks[param] = np.unpackbits(bms_bytes)[: ni * nj].astype(bool)
            bds_pos = bms_pos + bms_len
            n_vals = int(masks[param].sum())
        else:
            bds_pos = bms_pos
            if param not in masks:
                masks[param] = np.ones(ni * nj, dtype=bool)
            n_vals = ni * nj

        # Section 4 (BDS = Binary Data Section) unpacks scaled grid values.
        e_raw = int.from_bytes(data[bds_pos + 4 : bds_pos + 6], "big")
        bin_scale = -(e_raw & 0x7FFF) if (e_raw & 0x8000) else e_raw
        ref_val = _ibm_to_float(data[bds_pos + 6 : bds_pos + 10])
        nbits = data[bds_pos + 10]
        factor_d = 10.0 ** (-dec_scale)

        if nbits == 0 or n_vals == 0:
            vals = np.full(n_vals, ref_val * factor_d, dtype=np.float32)
        elif nbits == 16:
            packed = np.frombuffer(
                data, dtype=">u2", count=n_vals, offset=bds_pos + 11
            ).astype(np.float32)
            vals = (ref_val + packed * (2.0**bin_scale)) * factor_d
        else:
            bds_len = int.from_bytes(data[bds_pos : bds_pos + 3], "big")
            raw_bits = np.frombuffer(
                data, dtype=np.uint8, count=bds_len - 11, offset=bds_pos + 11
            )
            bits = np.unpackbits(raw_bits)[: n_vals * nbits].reshape(n_vals, nbits)
            weights = 1 << np.arange(nbits - 1, -1, -1, dtype=np.uint64)
            packed = bits.dot(weights).astype(np.float32)
            vals = (ref_val + packed * (2.0**bin_scale)) * factor_d

        raw_lists[param].append(vals)
        pos += total_len

    values_by_param = {p: np.vstack(rows) for p, rows in raw_lists.items()}
    grid_by_param = {
        p: (grid_meta[p][2][masks[p]], grid_meta[p][3][masks[p]], masks[p])
        for p in grid_meta
    }
    return values_by_param, grid_by_param


# Unit conversion and daily aggregation helpers.
def aggregate_atmos_daily(df_atmos_hourly: pl.DataFrame) -> pl.DataFrame:
    """Deduplicate hourly atmospheric records and compute daily weather metrics.

    Computes hourly wind speed sqrt(u10^2 + v10^2) before daily mean/max,
    converts SST from Kelvin to Celsius, pressure from Pa to hPa, and
    precipitation from meters to millimeters (clipping negative noise to 0).
    """
    if df_atmos_hourly.is_empty():
        return pl.DataFrame(
            schema={
                "waktu_key": pl.Int32,
                "latitude": pl.Float64,
                "longitude": pl.Float64,
                "wind_speed_mean_ms": pl.Float64,
                "wind_speed_max_ms": pl.Float64,
                "msl_pressure_mean_hpa": pl.Float64,
                "sst_mean_c": pl.Float64,
                "precipitation_total_mm": pl.Float64,
            }
        )

    return (
        df_atmos_hourly.lazy()
        .unique(subset=["waktu_key", "hour", "latitude", "longitude"], keep="first")
        .with_columns(
            [
                # Hourly wind speed magnitude: sqrt(u^2 + v^2) prior to daily aggregation
                (pl.col("u10").cast(pl.Float64).pow(2) + pl.col("v10").cast(pl.Float64).pow(2))
                .sqrt()
                .alias("hourly_wind_speed_ms"),
                (pl.col("sst").cast(pl.Float64) - 273.15).alias("sst_c"),
                (pl.col("msl").cast(pl.Float64) / 100.0).alias("msl_hpa"),
                # Precipitation scaling: meters * 1000 -> millimeters
                (pl.col("tp").cast(pl.Float64).clip(lower_bound=0.0) * 1000.0).alias(
                    "precip_mm"
                ),
            ]
        )
        .group_by(["waktu_key", "latitude", "longitude"])
        .agg(
            [
                pl.col("hourly_wind_speed_ms").mean().alias("wind_speed_mean_ms"),
                pl.col("hourly_wind_speed_ms").max().alias("wind_speed_max_ms"),
                pl.col("msl_hpa").mean().alias("msl_pressure_mean_hpa"),
                pl.col("sst_c").mean().alias("sst_mean_c"),
                pl.col("precip_mm").sum().alias("precipitation_total_mm"),
            ]
        )
        .collect()
    )


def aggregate_wave_daily(df_wave_hourly: pl.DataFrame) -> pl.DataFrame:
    """Deduplicate hourly wave records and compute daily wave stats.

    Uses circular mean (via sin/cos and arctan2) so wave directions near 0/360
    degrees average correctly.
    """
    if df_wave_hourly.is_empty():
        return pl.DataFrame(
            schema={
                "waktu_key": pl.Int32,
                "wave_lat": pl.Float64,
                "wave_lon": pl.Float64,
                "swh_mean_m": pl.Float64,
                "swh_max_m": pl.Float64,
                "mean_wave_period_s": pl.Float64,
                "mean_wave_direction": pl.Float64,
            }
        )

    return (
        df_wave_hourly.lazy()
        .unique(subset=["waktu_key", "hour", "wave_lat", "wave_lon"], keep="first")
        .with_columns(
            [
                # Trigonometric vector decomposition on hourly wave direction (degrees -> radians)
                pl.col("mwd").cast(pl.Float64).radians().sin().alias("sin_mwd"),
                pl.col("mwd").cast(pl.Float64).radians().cos().alias("cos_mwd"),
            ]
        )
        .group_by(["waktu_key", "wave_lat", "wave_lon"])
        .agg(
            [
                pl.col("swh").cast(pl.Float64).mean().alias("swh_mean_m"),
                pl.col("swh").cast(pl.Float64).max().alias("swh_max_m"),
                pl.col("mwp").cast(pl.Float64).mean().alias("mean_wave_period_s"),
                # Circular mean via arctan2(mean(sin), mean(cos)) normalized to [0, 360)
                pl.arctan2(pl.col("sin_mwd").mean(), pl.col("cos_mwd").mean())
                .degrees()
                .add(360.0)
                .mod(360.0)
                .alias("mean_wave_direction"),
            ]
        )
        .collect()
    )


def build_fact_cuaca(
    df_atmos_daily: pl.DataFrame,
    df_wave_daily: pl.DataFrame,
    full_mapping: pl.DataFrame,
) -> pl.DataFrame:
    """Join daily atmospheric and wave tables using the nearest wave cell per location."""
    return (
        df_atmos_daily.lazy()
        .join(
            full_mapping.lazy().select(
                ["lokasi_key_c3s", "latitude", "longitude", "wave_lat", "wave_lon"]
            ),
            on=["latitude", "longitude"],
            how="inner",
        )
        .join(
            df_wave_daily.lazy(),
            on=["waktu_key", "wave_lat", "wave_lon"],
            how="inner",
        )
        .select(
            [
                pl.col("waktu_key").cast(pl.Int32),
                pl.col("lokasi_key_c3s").cast(pl.Int32),
                pl.col("wind_speed_mean_ms").round(4),
                pl.col("wind_speed_max_ms").round(4),
                pl.col("msl_pressure_mean_hpa").round(3),
                pl.col("sst_mean_c").round(3),
                pl.col("swh_mean_m").round(4),
                pl.col("swh_max_m").round(4),
                pl.col("mean_wave_period_s").round(4),
                pl.col("mean_wave_direction").round(3),
                pl.col("precipitation_total_mm").round(4),
            ]
        )
        .sort(["waktu_key", "lokasi_key_c3s"])
        .collect()
    )


# Monthly parallel worker.
def process_YearMonth(args: Tuple[int, int]) -> Tuple[pl.DataFrame, pl.DataFrame]:  # pragma: no cover
    """Decode all 20 GRIB1 tiles for one (year, month) and return daily tables."""
    year, month = args
    n_days = calendar.monthrange(year, month)[1]
    n_hours = n_days * 24

    days_arr = np.repeat(np.arange(1, n_days + 1, dtype=np.int32), 24)
    hours_arr = np.tile(np.arange(24, dtype=np.int8), n_days)
    waktu_keys_hourly = (year * 10000 + month * 100 + days_arr).astype(np.int32)

    atmos_frames: List[pl.DataFrame] = []
    wave_frames: List[pl.DataFrame] = []

    for tile_idx in range(1, NUM_TILES + 1):
        main_file = RAW_CDS_DIR / str(year) / f"{year}_{month:02d}_tile_{tile_idx:03d}.grib"
        mwp_file = RAW_MWP_DIR / str(year) / f"{year}_{month:02d}_tile_{tile_idx:03d}.grib"

        main_vals, main_grids = decode_grib_tile(main_file)
        mwp_vals, mwp_grids = decode_grib_tile(mwp_file)

        # Keep only valid marine (non-land) 0.25-degree atmospheric grid cells.
        sst_mask = main_grids[PARAM_SST][2]
        lat_025 = main_grids[PARAM_SST][0]
        lon_025 = main_grids[PARAM_SST][1]
        n_marine = len(lat_025)

        if n_marine > 0:
            atmos_frames.append(
                pl.DataFrame(
                    {
                        "waktu_key": np.repeat(waktu_keys_hourly, n_marine),
                        "hour": np.repeat(hours_arr, n_marine),
                        "latitude": np.tile(lat_025, n_hours),
                        "longitude": np.tile(lon_025, n_hours),
                        "u10": main_vals[PARAM_U10][:, sst_mask].ravel(),
                        "v10": main_vals[PARAM_V10][:, sst_mask].ravel(),
                        "msl": main_vals[PARAM_MSL][:, sst_mask].ravel(),
                        "sst": main_vals[PARAM_SST].ravel(),
                        "tp": mwp_vals[PARAM_TP][:, sst_mask].ravel(),
                    }
                )
            )

        # Keep valid ocean 0.50-degree wave grid cells.
        lat_050 = main_grids[PARAM_SWH][0]
        lon_050 = main_grids[PARAM_SWH][1]
        n_wave = len(lat_050)

        if n_wave > 0:
            wave_frames.append(
                pl.DataFrame(
                    {
                        "waktu_key": np.repeat(waktu_keys_hourly, n_wave),
                        "hour": np.repeat(hours_arr, n_wave),
                        "wave_lat": np.tile(lat_050, n_hours),
                        "wave_lon": np.tile(lon_050, n_hours),
                        "swh": main_vals[PARAM_SWH].ravel(),
                        "mwp": mwp_vals[PARAM_MWP].ravel(),
                        "mwd": mwp_vals[PARAM_MWD].ravel(),
                    }
                )
            )

    df_atmos_daily = aggregate_atmos_daily(pl.concat(atmos_frames, rechunk=False))
    df_wave_daily = aggregate_wave_daily(pl.concat(wave_frames, rechunk=False))

    return df_atmos_daily, df_wave_daily


# Spatial dimension builder (Dim_Lokasi_C3S).
def build_dim_lokasi_c3s(
    df_atmos_sample: pl.DataFrame, df_wave_sample: pl.DataFrame
) -> Tuple[pl.DataFrame, pl.DataFrame]:
    """Build Dim_Lokasi_C3S and a lookup mapping each atmospheric cell to its nearest wave cell.

    Assigns sequential integer IDs (lokasi_key_c3s starting at 1) and computes
    H3 resolution-6 hex IDs. For incremental loads, use a persistent coordinate
    lookup so existing keys do not shift.
    """
    atmos_coords = (
        df_atmos_sample.select(["latitude", "longitude"])
        .unique()
        .sort(["latitude", "longitude"])
    )
    wave_coords = (
        df_wave_sample.select(["wave_lat", "wave_lon"])
        .unique()
        .sort(["wave_lat", "wave_lon"])
    )

    if atmos_coords.is_empty():
        empty_full = pl.DataFrame(
            schema={
                "lokasi_key_c3s": pl.Int32,
                "latitude": pl.Float64,
                "longitude": pl.Float64,
                "wave_lat": pl.Float64,
                "wave_lon": pl.Float64,
                "hex_id": pl.String,
            }
        )
        return empty_full.select(["lokasi_key_c3s", "latitude", "longitude", "hex_id"]), empty_full

    if wave_coords.is_empty():
        raise ValueError("df_wave_sample must contain at least one wave coordinate.")

    w_lats = wave_coords["wave_lat"].to_numpy()
    w_lons = wave_coords["wave_lon"].to_numpy()

    mapped_w_lat = []
    mapped_w_lon = []
    hex_ids = []

    for row in atmos_coords.iter_rows(named=True):
        lat = float(row["latitude"])
        lon = float(row["longitude"])

        dist_sq = (w_lats - lat) ** 2 + (w_lons - lon) ** 2
        idx = int(np.argmin(dist_sq))
        mapped_w_lat.append(float(w_lats[idx]))
        mapped_w_lon.append(float(w_lons[idx]))

        hex_ids.append(h3.latlng_to_cell(lat, lon, H3_RESOLUTION))

    full_mapping = (
        atmos_coords.with_columns(
            [
                pl.Series("wave_lat", mapped_w_lat, dtype=pl.Float64),
                pl.Series("wave_lon", mapped_w_lon, dtype=pl.Float64),
                pl.Series("hex_id", hex_ids, dtype=pl.String),
            ]
        )
        .with_row_index(name="lokasi_key_c3s", offset=1)
        .with_columns(pl.col("lokasi_key_c3s").cast(pl.Int32))
    )

    dim_lokasi_c3s = full_mapping.select(
        ["lokasi_key_c3s", "latitude", "longitude", "hex_id"]
    )
    return dim_lokasi_c3s, full_mapping


def main() -> None:  # pragma: no cover
    """Run the full 2021-2024 ERA5 transformation in parallel and save to DuckDB."""
    t0 = time.perf_counter()
    print("=" * 72)
    print("RUNNING POLARS C3S (ERA5) SCIENTIFIC TRANSFORMATION")
    print("=" * 72)

    TRANSFORM_DIR.mkdir(parents=True, exist_ok=True)
    tasks = [
        (year, month)
        for year in range(START_YEAR, END_YEAR + 1)
        for month in range(1, 13)
    ]

    atmos_list: List[pl.DataFrame] = []
    wave_list: List[pl.DataFrame] = []

    with ProcessPoolExecutor() as executor:
        for idx, (df_a, df_w) in enumerate(executor.map(process_YearMonth, tasks), 1):
            atmos_list.append(df_a)
            wave_list.append(df_w)
            if idx % 12 == 0 or idx == len(tasks):
                print(f"  [CDS] Processed {idx}/{len(tasks)} months ({time.perf_counter() - t0:.1f}s)")

    df_atmos_all = pl.concat(atmos_list, rechunk=True)
    df_wave_all = pl.concat(wave_list, rechunk=True)

    dim_lokasi_c3s, full_mapping = build_dim_lokasi_c3s(atmos_list[0], wave_list[0])
    fact_cuaca = build_fact_cuaca(df_atmos_all, df_wave_all, full_mapping)

    if STAGING_CDS_DB.exists():
        STAGING_CDS_DB.unlink()

    with duckdb.connect(str(STAGING_CDS_DB)) as con:
        con.register("df_dim_c3s", dim_lokasi_c3s)
        con.register("df_fact_cuaca", fact_cuaca)
        con.execute("CREATE TABLE Dim_Lokasi_C3S AS SELECT * FROM df_dim_c3s;")
        con.execute("CREATE TABLE Fact_Cuaca AS SELECT * FROM df_fact_cuaca;")

    print(
        f"Saved CDS staging DB ({STAGING_CDS_DB.name}): "
        f"Dim_Lokasi_C3S={dim_lokasi_c3s.height:,} rows, Fact_Cuaca={fact_cuaca.height:,} rows "
        f"in {time.perf_counter() - t0:.2f}s."
    )


if __name__ == "__main__":  # pragma: no cover
    main()

