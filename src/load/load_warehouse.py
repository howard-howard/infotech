"""Build the DuckDB data warehouse from staged weather and vessel datasets.

Creates a Fact Constellation schema in ``data\\load\\gfw-c3s-warehouse.duckdb``
with enforced primary and foreign key constraints:
  - Shared dimensions loaded from Parquet files in ``data\\load``:
      * Dim_Waktu (date dimension keyed by YYYYMMDD integer, plus monsoon season)
      * Dim_Gear (fishing gear types)
      * Dim_Flag (vessel flag states)
  - Spatial dimensions loaded from staged DuckDB databases in ``data\\transform``:
      * Dim_Lokasi_C3S (Copernicus ERA5 0.25-degree weather grid with H3 hexagonal cell IDs)
      * Dim_Lokasi_Fishing (Global Fishing Watch 0.01-degree grid with H3 hexagonal cell IDs)
  - Fact tables with composite primary keys and foreign key references:
      * Fact_Cuaca (daily weather metrics per ERA5 cell)
      * Fact_Fishing (daily vessel presence and fishing hours per location, flag, and gear)

Run directly from the repository root:
    python src/load/load_warehouse.py
"""

import os
import time
from pathlib import Path
import duckdb

# Input staging paths and target warehouse file.
DATA_ROOT = Path(os.getenv("DATA_DIR", "data"))
LOAD_DIR = DATA_ROOT / "load"
TRANSFORM_DIR = DATA_ROOT / "transform"

CDS_STAGING_DB = TRANSFORM_DIR / "cds_transformed.duckdb"
GFW_STAGING_DB = TRANSFORM_DIR / "gfw_transformed.duckdb"
WAREHOUSE_DB_PATH = LOAD_DIR / "gfw-c3s-warehouse.duckdb"


def main() -> None:
    """Recreate the warehouse database and load all dimension and fact tables."""
    t0 = time.perf_counter()
    print("=" * 72)
    print("BUILDING FACT CONSTELLATION DATA WAREHOUSE: gfw-c3s-warehouse.duckdb")
    print("=" * 72)

    for p in (CDS_STAGING_DB, GFW_STAGING_DB):
        if not p.exists():
            raise FileNotFoundError(f"Missing staging database: {p}")

    if WAREHOUSE_DB_PATH.exists():
        WAREHOUSE_DB_PATH.unlink()

    dim_waktu_pq = (LOAD_DIR / "dim_waktu.parquet").as_posix()
    dim_gear_pq = (LOAD_DIR / "dim_gear.parquet").as_posix()
    dim_flag_pq = (LOAD_DIR / "dim_flag.parquet").as_posix()

    with duckdb.connect(str(WAREHOUSE_DB_PATH)) as con:
        con.execute(f"ATTACH '{CDS_STAGING_DB.as_posix()}' AS cds_stg (READ_ONLY);")
        con.execute(f"ATTACH '{GFW_STAGING_DB.as_posix()}' AS gfw_stg (READ_ONLY);")

        # 1. Load shared date, gear, and flag dimensions from Parquet files.
        print("[1/4] Ingesting Parquet Dimensions (Dim_Waktu, Dim_Gear, Dim_Flag)...")

        con.execute(
            f"""
            CREATE TABLE Dim_Waktu (
                waktu_key INTEGER PRIMARY KEY,
                tanggal DATE NOT NULL,
                hari TINYINT NOT NULL,
                nama_hari VARCHAR NOT NULL,
                bulan TINYINT NOT NULL,
                nama_bulan VARCHAR NOT NULL,
                kuartal TINYINT NOT NULL,
                tahun SMALLINT NOT NULL,
                monsoon_season VARCHAR NOT NULL
            );
            INSERT INTO Dim_Waktu
            SELECT
                waktu_key,
                tanggal,
                hari,
                nama_hari,
                bulan,
                nama_bulan,
                kuartal,
                tahun,
                CASE
                    WHEN bulan IN (12, 1, 2) THEN 'West_Monsoon'
                    WHEN bulan IN (3, 4, 5)  THEN 'Transition_1'
                    WHEN bulan IN (6, 7, 8)  THEN 'East_Monsoon'
                    ELSE 'Transition_2'
                END AS monsoon_season
            FROM read_parquet('{dim_waktu_pq}');
            """
        )

        con.execute(
            f"""
            CREATE TABLE Dim_Gear (
                geartype_key SMALLINT PRIMARY KEY,
                nama_geartype VARCHAR NOT NULL,
                geartype VARCHAR NOT NULL
            );
            INSERT INTO Dim_Gear
            SELECT
                CAST(gear_key AS SMALLINT) AS geartype_key,
                nama_geartype,
                nama_geartype AS geartype
            FROM read_parquet('{dim_gear_pq}');
            """
        )

        con.execute(
            f"""
            CREATE TABLE Dim_Flag (
                flag_key SMALLINT PRIMARY KEY,
                nama_flag VARCHAR NOT NULL,
                flag_name VARCHAR NOT NULL,
                flag_name_full VARCHAR NOT NULL
            );
            INSERT INTO Dim_Flag
            SELECT
                CAST(flag_key AS SMALLINT) AS flag_key,
                nama_flag,
                nama_flag AS flag_name,
                nama_flag AS flag_name_full
            FROM read_parquet('{dim_flag_pq}');
            """
        )

        # 2. Load weather and fishing spatial dimensions from staging databases.
        print("[2/4] Ingesting Spatial Dimensions (Dim_Lokasi_C3S, Dim_Lokasi_Fishing)...")

        con.execute(
            """
            CREATE TABLE Dim_Lokasi_C3S (
                lokasi_key_c3s INTEGER PRIMARY KEY,
                latitude DOUBLE NOT NULL,
                longitude DOUBLE NOT NULL,
                grid_025_lat DOUBLE NOT NULL,
                grid_025_lon DOUBLE NOT NULL,
                hex_id VARCHAR NOT NULL
            );
            INSERT INTO Dim_Lokasi_C3S
            SELECT
                lokasi_key_c3s,
                latitude,
                longitude,
                latitude AS grid_025_lat,
                longitude AS grid_025_lon,
                hex_id
            FROM cds_stg.Dim_Lokasi_C3S;
            """
        )

        con.execute(
            """
            CREATE TABLE Dim_Lokasi_Fishing (
                lokasi_key_fishing INTEGER PRIMARY KEY,
                latitude DOUBLE NOT NULL,
                longitude DOUBLE NOT NULL,
                grid_001_lat DOUBLE NOT NULL,
                grid_001_lon DOUBLE NOT NULL,
                hex_id VARCHAR NOT NULL
            );
            INSERT INTO Dim_Lokasi_Fishing
            SELECT
                lokasi_key_fishing,
                latitude,
                longitude,
                latitude AS grid_001_lat,
                longitude AS grid_001_lon,
                hex_id
            FROM gfw_stg.Dim_Lokasi_Fishing;
            """
        )

        # 3. Load daily weather observations with primary and foreign keys.
        print("[3/4] Ingesting Fact_Cuaca with PK/FK referential integrity...")

        con.execute(
            """
            CREATE TABLE Fact_Cuaca (
                waktu_key INTEGER NOT NULL,
                lokasi_key_c3s INTEGER NOT NULL,
                wind_speed_mean_ms DOUBLE NOT NULL,
                wind_speed_max_ms DOUBLE NOT NULL,
                msl_pressure_mean_hpa DOUBLE NOT NULL,
                sst_mean_c DOUBLE NOT NULL,
                SST DOUBLE NOT NULL,
                swh_mean_m DOUBLE NOT NULL,
                swh_max_m DOUBLE NOT NULL,
                wave_height_mean_m DOUBLE NOT NULL,
                wave_height_max_m DOUBLE NOT NULL,
                mean_wave_period_s DOUBLE NOT NULL,
                mean_wave_period DOUBLE NOT NULL,
                mean_wave_direction DOUBLE NOT NULL,
                precipitation_total_mm DOUBLE NOT NULL,
                PRIMARY KEY (waktu_key, lokasi_key_c3s),
                FOREIGN KEY (waktu_key) REFERENCES Dim_Waktu (waktu_key),
                FOREIGN KEY (lokasi_key_c3s) REFERENCES Dim_Lokasi_C3S (lokasi_key_c3s)
            );
            INSERT INTO Fact_Cuaca
            SELECT
                waktu_key,
                lokasi_key_c3s,
                wind_speed_mean_ms,
                wind_speed_max_ms,
                msl_pressure_mean_hpa,
                sst_mean_c,
                ROUND(sst_mean_c + 273.15, 3) AS SST,
                swh_mean_m,
                swh_max_m,
                swh_mean_m AS wave_height_mean_m,
                swh_max_m AS wave_height_max_m,
                mean_wave_period_s,
                mean_wave_period_s AS mean_wave_period,
                mean_wave_direction,
                precipitation_total_mm
            FROM cds_stg.Fact_Cuaca;
            """
        )

        # 4. Load daily fishing activity records with primary and foreign keys.
        print("[4/4] Ingesting Fact_Fishing with PK/FK referential integrity...")

        con.execute(
            """
            CREATE TABLE Fact_Fishing (
                waktu_key INTEGER NOT NULL,
                lokasi_key_fishing INTEGER NOT NULL,
                flag_key SMALLINT NOT NULL,
                geartype_key SMALLINT NOT NULL,
                hours DOUBLE NOT NULL,
                fishing_hours DOUBLE NOT NULL,
                mmsi_present BIGINT NOT NULL,
                PRIMARY KEY (waktu_key, lokasi_key_fishing, flag_key, geartype_key),
                FOREIGN KEY (waktu_key) REFERENCES Dim_Waktu (waktu_key),
                FOREIGN KEY (lokasi_key_fishing) REFERENCES Dim_Lokasi_Fishing (lokasi_key_fishing),
                FOREIGN KEY (flag_key) REFERENCES Dim_Flag (flag_key),
                FOREIGN KEY (geartype_key) REFERENCES Dim_Gear (geartype_key)
            );
            INSERT INTO Fact_Fishing
            SELECT
                waktu_key,
                lokasi_key_fishing,
                flag_key,
                geartype_key,
                hours,
                fishing_hours,
                mmsi_present
            FROM gfw_stg.Fact_Fishing;
            """
        )

        con.execute("DETACH cds_stg;")
        con.execute("DETACH gfw_stg;")

        catalog_summary = con.execute(
            """
            SELECT 'Dim_Waktu' AS table_name, COUNT(*) AS row_count FROM Dim_Waktu
            UNION ALL SELECT 'Dim_Gear', COUNT(*) FROM Dim_Gear
            UNION ALL SELECT 'Dim_Flag', COUNT(*) FROM Dim_Flag
            UNION ALL SELECT 'Dim_Lokasi_C3S', COUNT(*) FROM Dim_Lokasi_C3S
            UNION ALL SELECT 'Dim_Lokasi_Fishing', COUNT(*) FROM Dim_Lokasi_Fishing
            UNION ALL SELECT 'Fact_Cuaca', COUNT(*) FROM Fact_Cuaca
            UNION ALL SELECT 'Fact_Fishing', COUNT(*) FROM Fact_Fishing;
            """
        ).pl()
        print("\nWarehouse Catalog Summary:")
        print(catalog_summary)

    print(
        f"\nCompleted loading '{WAREHOUSE_DB_PATH}' in {time.perf_counter() - t0:.2f}s."
    )


if __name__ == "__main__":
    main()

