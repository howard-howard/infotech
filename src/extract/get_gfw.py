"""Clip raw Global Fishing Watch (GFW) daily CSV files to the Natuna Sea.

Streams each global AIS (Automatic Identification System) vessel-activity CSV
with Polars and keeps only rows inside the Natuna Sea bounding box.

Inputs:
    Raw daily CSV files organized by year in data\\raw\\gfw\\<year>\\*.csv.

Outputs:
    Clipped CSV files written to data\\transform\\gfw\\<year>\\*.csv.

Usage:
    python src/extract/get_gfw.py
"""

import os
import polars as pl
from pathlib import Path


DATA_ROOT = Path(os.getenv("DATA_DIR", "data"))
RAW_DIR = DATA_ROOT / "raw" / "gfw"
OUTPUT_DIR = DATA_ROOT / "transform" / "gfw"

# Natuna Sea (WPPNRI 711) bounding box in decimal degrees.
MIN_LAT = -3.226
MAX_LAT = 4.800
MIN_LON = 102.681
MAX_LON = 110.304


def filter_gfw_file(input_file: Path, output_file: Path) -> None:
    """Filter one GFW CSV file to the Natuna bounding box and stream it to disk."""
    print(f"Processing: {input_file}")

    df = (
        pl.scan_csv(
            input_file,

            # Pin numeric column types so Polars does not misinfer mixed or sparse files.
            schema_overrides={
                "cell_ll_lat": pl.Float64,
                "cell_ll_lon": pl.Float64,
                "hours": pl.Float64,
                "fishing_hours": pl.Float64,
                "mmsi_present": pl.Int64,
            },

            # Sample more rows so remaining string columns are inferred reliably.
            infer_schema_length=10000,
        )
        .filter(
            (pl.col("cell_ll_lat") >= MIN_LAT)
            & (pl.col("cell_ll_lat") <= MAX_LAT)
            & (pl.col("cell_ll_lon") >= MIN_LON)
            & (pl.col("cell_ll_lon") <= MAX_LON)
        )
    )

    df.sink_csv(output_file)

    print(f"Saved    : {output_file}")


def process_gfw_data():
    """Clip all yearly GFW CSV folders under RAW_DIR and save them to OUTPUT_DIR."""
    if not RAW_DIR.exists():
        raise FileNotFoundError(
            f"Raw GFW directory does not exist: {RAW_DIR}"
        )

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    total_files = 0

    for year_dir in sorted(RAW_DIR.iterdir()):

        if not year_dir.is_dir():
            continue

        year = year_dir.name

        output_year_dir = OUTPUT_DIR / year
        output_year_dir.mkdir(
            parents=True,
            exist_ok=True
        )

        csv_files = sorted(year_dir.glob("*.csv"))

        print()
        print("=" * 60)
        print(f"YEAR: {year}")
        print(f"FILES: {len(csv_files)}")
        print("=" * 60)

        for input_file in csv_files:

            output_file = output_year_dir / input_file.name

            filter_gfw_file(
                input_file,
                output_file
            )

            total_files += 1

    print()
    print("=" * 60)
    print("PROCESSING COMPLETE")
    print(f"Total files processed: {total_files}")
    print(f"Output directory: {OUTPUT_DIR}")
    print("=" * 60)


if __name__ == "__main__":
    process_gfw_data()