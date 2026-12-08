"""Generate the calendar time dimension (Dim_Waktu) and Natuna monsoon helpers.

Builds one row per day from 2021-01-01 to 2024-12-31 using a compact YYYYMMDD
integer key ('waktu_key') plus Indonesian day and month names. Both GFW and ERA5
sources have non-null UTC dates, so no unknown-date placeholder row is needed.

Outputs:
    data\\load\\dim_waktu.parquet

Usage:
    python src/extract/get_time.py
"""

import os
import polars as pl
from datetime import date
from pathlib import Path

def classify_monsoon_season(month: int) -> str:
    """Map a calendar month (1..12) to its Natuna Sea monsoon season label."""
    if not isinstance(month, int) or isinstance(month, bool) or month < 1 or month > 12:
        raise ValueError(f"Month must be an integer in [1, 12], got {month!r}")
    if month in (12, 1, 2):
        return "West_Monsoon"
    if month in (3, 4, 5):
        return "Transition_1"
    if month in (6, 7, 8):
        return "East_Monsoon"
    return "Transition_2"


def generate_time_dimension_polars(
    start_date: date,
    end_date: date
) -> pl.DataFrame:
    """Build a daily calendar DataFrame from start_date through end_date (inclusive).

    Returns columns: waktu_key, tanggal, hari, nama_hari, bulan, nama_bulan,
    kuartal, and tahun. Raises ValueError if start_date is after end_date.
    """
    if start_date > end_date:
        raise ValueError(f"start_date ({start_date}) must be <= end_date ({end_date})")

    hari_map = {
        1: "Senin",
        2: "Selasa",
        3: "Rabu",
        4: "Kamis",
        5: "Jumat",
        6: "Sabtu",
        7: "Minggu",
    }

    bulan_map = {
        1: "Januari",
        2: "Februari",
        3: "Maret",
        4: "April",
        5: "Mei",
        6: "Juni",
        7: "Juli",
        8: "Agustus",
        9: "September",
        10: "Oktober",
        11: "November",
        12: "Desember",
    }

    df = (
        pl.DataFrame(
            {
                "tanggal": pl.date_range(
                    start=start_date,
                    end=end_date,
                    interval="1d",
                    eager=True,
                )
            }
        )
        .with_columns(
            [
                # Integer date key in YYYYMMDD format.
                pl.col("tanggal")
                .dt.strftime("%Y%m%d")
                .cast(pl.Int32)
                .alias("waktu_key"),

                # Day of week numbered 1=Sunday through 7=Saturday (converted from ISO 1=Monday..7=Sunday).
                ((pl.col("tanggal").dt.weekday() % 7) + 1)
                .cast(pl.Int8)
                .alias("hari"),

                # Indonesian day name mapped from ISO weekday (1=Monday..7=Sunday).
                pl.col("tanggal")
                .dt.weekday()
                .replace_strict(
                    hari_map,
                    return_dtype=pl.String,
                )
                .alias("nama_hari"),

                pl.col("tanggal")
                .dt.month()
                .cast(pl.Int8)
                .alias("bulan"),

                pl.col("tanggal")
                .dt.month()
                .replace_strict(
                    bulan_map,
                    return_dtype=pl.String,
                )
                .alias("nama_bulan"),

                pl.col("tanggal")
                .dt.quarter()
                .cast(pl.Int8)
                .alias("kuartal"),

                pl.col("tanggal")
                .dt.year()
                .cast(pl.Int16)
                .alias("tahun"),
            ]
        )
        .select(
            [
                "waktu_key",
                "tanggal",
                "hari",
                "nama_hari",
                "bulan",
                "nama_bulan",
                "kuartal",
                "tahun",
            ]
        )
    )

    return df

if __name__ == "__main__":  # pragma: no cover
    df_dim_waktu = generate_time_dimension_polars(
        date(2021, 1, 1),
        date(2024, 12, 31),
    )

    save_dir = Path(os.getenv("DATA_DIR", "data")) / "load"
    save_dir.mkdir(parents=True, exist_ok=True)

    file_path = save_dir / "dim_waktu.parquet"
    df_dim_waktu.write_parquet(file_path)

    print(df_dim_waktu)
    print(f"\nJumlah baris : {df_dim_waktu.height}")
    print(f"Jumlah kolom: {df_dim_waktu.width}")
    print(f"File saved  : {file_path}")