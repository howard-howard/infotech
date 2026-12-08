"""Quality Gate Verification for gfw-c3s-warehouse.duckdb.

Reproduces Table 1 (7-Table Fact Constellation Catalog) and Table 2
(6-Path Foreign Key Anti-Join Audit & Physical Domain Validation).

Usage:
    python scripts/verify_warehouse.py --db data/load/gfw-c3s-warehouse.duckdb
"""

import argparse
from pathlib import Path
import duckdb

NATUNA_BBOX = {
    "min_lat": -3.226,
    "max_lat": 4.800,
    "min_lon": 102.681,
    "max_lon": 110.304,
}


def verify(db_path: Path) -> None:
    if not db_path.exists():
        raise FileNotFoundError(f"DuckDB warehouse not found: {db_path}")

    with duckdb.connect(str(db_path), read_only=True) as con:
        print("=" * 78)
        print(f"QUALITY GATE AUDIT: {db_path.name} ({db_path.stat().st_size / (1024*1024):.2f} MB)")
        print("=" * 78)

        print("\n[Table 1] 7-Table Fact Constellation Catalog:")
        for tbl in [
            "Dim_Waktu",
            "Dim_Lokasi_Fishing",
            "Dim_Lokasi_C3S",
            "Dim_Flag",
            "Dim_Gear",
            "Fact_Fishing",
            "Fact_Cuaca",
        ]:
            cnt = con.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
            print(f"  {tbl:22s} | rows = {cnt:>10,}")

        checks = [
            ("FK: Fact_Fishing -> Dim_Waktu", "SELECT COUNT(*) FROM Fact_Fishing f LEFT JOIN Dim_Waktu w ON f.waktu_key = w.waktu_key WHERE w.waktu_key IS NULL"),
            ("FK: Fact_Fishing -> Dim_Lokasi_Fishing", "SELECT COUNT(*) FROM Fact_Fishing f LEFT JOIN Dim_Lokasi_Fishing l ON f.lokasi_key_fishing = l.lokasi_key_fishing WHERE l.lokasi_key_fishing IS NULL"),
            ("FK: Fact_Fishing -> Dim_Flag", "SELECT COUNT(*) FROM Fact_Fishing f LEFT JOIN Dim_Flag fl ON f.flag_key = fl.flag_key WHERE fl.flag_key IS NULL"),
            ("FK: Fact_Fishing -> Dim_Gear", "SELECT COUNT(*) FROM Fact_Fishing f LEFT JOIN Dim_Gear g ON f.geartype_key = g.geartype_key WHERE g.geartype_key IS NULL"),
            ("FK: Fact_Cuaca -> Dim_Waktu", "SELECT COUNT(*) FROM Fact_Cuaca c LEFT JOIN Dim_Waktu w ON c.waktu_key = w.waktu_key WHERE w.waktu_key IS NULL"),
            ("FK: Fact_Cuaca -> Dim_Lokasi_C3S", "SELECT COUNT(*) FROM Fact_Cuaca c LEFT JOIN Dim_Lokasi_C3S l ON c.lokasi_key_c3s = l.lokasi_key_c3s WHERE l.lokasi_key_c3s IS NULL"),
            ("Domain: Fact_Fishing (hours/fishing_hours/mmsi)", "SELECT COUNT(*) FROM Fact_Fishing WHERE hours < 0 OR fishing_hours < 0 OR fishing_hours > hours OR mmsi_present < 0"),
            ("Domain: Fact_Cuaca (wind/swh/mwp/precip)", "SELECT COUNT(*) FROM Fact_Cuaca WHERE wind_speed_mean_ms < 0 OR wind_speed_max_ms < 0 OR wave_height_mean_m < 0 OR wave_height_max_m < 0 OR mean_wave_period <= 0 OR precipitation_total_mm < 0"),
            ("BBox: Dim_Lokasi_Fishing coordinates", f"SELECT COUNT(*) FROM Dim_Lokasi_Fishing WHERE grid_001_lat < {NATUNA_BBOX['min_lat']} OR grid_001_lat > {NATUNA_BBOX['max_lat']} OR grid_001_lon < {NATUNA_BBOX['min_lon']} OR grid_001_lon > {NATUNA_BBOX['max_lon']}"),
        ]

        print("\n[Table 2] Referential Integrity & Physical Domain Audit:")
        all_pass = True
        for label, sql in checks:
            n = int(con.execute(sql).fetchone()[0])
            status = "PASS" if n == 0 else "FAIL"
            if n != 0:
                all_pass = False
            print(f"  {label:48s} | violations = {n:>3} | {status}")

        assert all_pass, "One or more quality gate checks failed!"
        print("\nALL QUALITY GATE CHECKS PASSED (0 ORPHAN FK, 0 DOMAIN VIOLATIONS).")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Verify WPPNRI 711 DuckDB Data Warehouse")
    parser.add_argument("--db", type=Path, default=Path("data/load/gfw-c3s-warehouse.duckdb"))
    args = parser.parse_args()
    verify(args.db)
