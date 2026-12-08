"""Reproduce Descriptive OLAP Results (Tables 3, 4, and 5) from gfw-c3s-warehouse.duckdb.

Usage:
    python scripts/run_olap_descriptive.py --db data/load/gfw-c3s-warehouse.duckdb
"""

import argparse
from pathlib import Path
import duckdb


def run_olap(db_path: Path) -> None:
    if not db_path.exists():
        raise FileNotFoundError(f"DuckDB warehouse not found: {db_path}")

    with duckdb.connect(str(db_path), read_only=True) as con:
        print("\n=== [Table 3] Annual Roll-Up & FER (2021-2024) ===")
        for row in con.execute("""
            SELECT w.tahun, COUNT(*) AS obs, ROUND(SUM(f.hours), 2),
                   ROUND(SUM(f.fishing_hours), 2),
                   ROUND(SUM(f.fishing_hours) / NULLIF(SUM(f.hours), 0) * 100.0, 2)
            FROM Fact_Fishing f JOIN Dim_Waktu w USING (waktu_key)
            GROUP BY w.tahun ORDER BY w.tahun
        """).fetchall():
            print(f"  {row[0]} | obs={row[1]:>7,} | presence={row[2]:>10,.2f}h | fishing={row[3]:>10,.2f}h | FER={row[4]:.2f}%")

        print("\n=== [Table 4a] Slice: Top-5 Flags ===")
        for i, row in enumerate(con.execute("""
            SELECT fl.flag_name, ROUND(SUM(f.fishing_hours), 2) AS fh
            FROM Fact_Fishing f JOIN Dim_Flag fl USING (flag_key)
            GROUP BY 1 ORDER BY fh DESC LIMIT 5
        """).fetchall(), 1):
            print(f"  {i}. {row[0]:15s} | {row[1]:>10,.2f}h")

        print("\n=== [Table 4b] Slice: Top-5 Gear Types ===")
        for i, row in enumerate(con.execute("""
            SELECT g.geartype, ROUND(SUM(f.fishing_hours), 2) AS fh
            FROM Fact_Fishing f JOIN Dim_Gear g USING (geartype_key)
            GROUP BY 1 ORDER BY fh DESC LIMIT 5
        """).fetchall(), 1):
            print(f"  {i}. {row[0]:20s} | {row[1]:>10,.2f}h")

        print("\n=== [Table 5] Cross-Fact Temporal Drill-Across (Pre-Aggregated CTEs) ===")
        for row in con.execute("""
            WITH agg_fishing AS (
                SELECT w.monsoon_season, COUNT(DISTINCT l.hex_id) AS sel_h3_aktif,
                       ROUND(SUM(CASE WHEN fl.flag_name = 'IDN' THEN f.fishing_hours ELSE 0 END), 2) AS tangkap_idn,
                       ROUND(SUM(CASE WHEN fl.flag_name <> 'IDN' THEN f.fishing_hours ELSE 0 END), 2) AS tangkap_asing,
                       ROUND(SUM(f.fishing_hours), 2) AS total_tangkap
                FROM Fact_Fishing f
                JOIN Dim_Waktu w ON f.waktu_key = w.waktu_key
                JOIN Dim_Lokasi_Fishing l ON f.lokasi_key_fishing = l.lokasi_key_fishing
                JOIN Dim_Flag fl ON f.flag_key = fl.flag_key
                GROUP BY w.monsoon_season
            ), agg_cuaca AS (
                SELECT w.monsoon_season, ROUND(AVG(c.wind_speed_mean_ms), 2) AS angin_ms,
                       ROUND(AVG(c.wave_height_mean_m), 2) AS gel_rata_m,
                       ROUND(MAX(c.wave_height_max_m), 2) AS gel_maks_m,
                       ROUND(AVG(c.sst_mean_c), 2) AS sst_c,
                       ROUND(AVG(c.precipitation_total_mm), 2) AS hujan_mm_hari
                FROM Fact_Cuaca c JOIN Dim_Waktu w ON c.waktu_key = w.waktu_key
                GROUP BY w.monsoon_season
            )
            SELECT f.monsoon_season, f.sel_h3_aktif, f.tangkap_idn, f.tangkap_asing,
                   f.total_tangkap, c.angin_ms, c.gel_rata_m, c.gel_maks_m, c.sst_c, c.hujan_mm_hari
            FROM agg_fishing f JOIN agg_cuaca c ON f.monsoon_season = c.monsoon_season
            ORDER BY CASE f.monsoon_season
                WHEN 'West_Monsoon' THEN 1 WHEN 'Transition_1' THEN 2
                WHEN 'East_Monsoon' THEN 3 ELSE 4 END
        """).fetchall():
            print(f"  {row[0]:13s} | H3={row[1]:>4} | IDN={row[2]:>9,.2f} | Foreign={row[3]:>10,.2f} | "
                  f"Total={row[4]:>10,.2f} | Wind={row[5]:.2f} | SWH={row[6]:.2f}/{row[7]:.2f} | "
                  f"SST={row[8]:.2f} | Rain={row[9]:.2f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run descriptive OLAP queries")
    parser.add_argument("--db", type=Path, default=Path("data/load/gfw-c3s-warehouse.duckdb"))
    args = parser.parse_args()
    run_olap(args.db)
