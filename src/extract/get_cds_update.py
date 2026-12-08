"""Download supplemental hourly ERA5 wave and precipitation data for the Natuna Sea.

Retrieves the second batch of 2021-2024 Copernicus Climate Data Store (CDS)
variables (mean wave period, mean wave direction, and total precipitation) in
2x2 degree tiles, using temporary files so interrupted downloads are not kept.

Inputs:
    CDSAPI_KEY (and optional CDSAPI_URL) from the local .env file.

Outputs:
    Monthly GRIB (binary weather grid format) tile files written to:
    data\\raw\\cds\\mwp\\<year>\\<year>_<month>_tile_<id>.grib
"""

import os
import calendar
import time
from pathlib import Path

import cdsapi
from dotenv import load_dotenv


# Load CDS API credentials from .env.
load_dotenv()

api_url = os.getenv("CDSAPI_URL")
api_key = os.getenv("CDSAPI_KEY")

if not api_key:
    raise RuntimeError(
        "CDSAPI_KEY was not found in your .env file."
    )

if not api_url:
    api_url = "https://cds.climate.copernicus.eu/api"


# Output path and ERA5 dataset name.
OUTPUT_DIR = Path(os.getenv("DATA_DIR", "data")) / "raw" / "cds" / "mwp"

DATASET = "reanalysis-era5-single-levels"

# Second-batch ERA5 variables requested separately from get_cds.py.
VARIABLES = [
    "mean_wave_period",
    "mean_wave_direction",
    "total_precipitation",
]

# Original Natuna Sea bounding box (decimal degrees).
ORIGINAL_NORTH = 4.7993
ORIGINAL_WEST = 102.6814
ORIGINAL_SOUTH = -3.2257
ORIGINAL_EAST = 110.3039

# Expanded bounding box aligned to the 0.25-degree ERA5 grid so no edge cells are clipped.
NORTH = 5.00
WEST = 102.50
SOUTH = -3.25
EAST = 110.50

START_YEAR = 2021
END_YEAR = 2024

TILE_SIZE = 2.0

MAX_ATTEMPTS = 3
RETRY_DELAY_SECONDS = 30

client = cdsapi.Client(
    url=api_url,
    key=api_key,
)


def create_tiles():
    """Split the grid-aligned bounding box into 2x2 degree tile definitions.

    Returns:
        List of dicts with keys 'id', 'north', 'west', 'south', and 'east'.
    """
    tiles = []
    tile_id = 1

    north = NORTH

    while north > SOUTH:
        tile_south = max(
            SOUTH,
            north - TILE_SIZE,
        )

        west = WEST

        while west < EAST:
            tile_east = min(
                EAST,
                west + TILE_SIZE,
            )

            tiles.append({
                "id": tile_id,
                "north": round(north, 4),
                "west": round(west, 4),
                "south": round(tile_south, 4),
                "east": round(tile_east, 4),
            })

            tile_id += 1
            west = tile_east

        north = tile_south

    return tiles


tiles = create_tiles()


# Print download configuration summary.

print()
print("=" * 70)
print("ERA5 HOURLY DATA DOWNLOAD")
print("=" * 70)

print(f"Dataset:   {DATASET}")
print(f"Variables: {VARIABLES}")
print(f"Years:     {START_YEAR} - {END_YEAR}")
print(f"Tiles:     {len(tiles)}")
print(f"Tile size: {TILE_SIZE} degrees")
print("Format:    GRIB")
print()
print("Output directory:")
print(OUTPUT_DIR)

print("=" * 70)


# Download monthly GRIB files for every year, month, and tile.

OUTPUT_DIR.mkdir(
    parents=True,
    exist_ok=True,
)

successful = 0
failed = 0
skipped = 0

for year in range(START_YEAR, END_YEAR + 1):

    year_folder = OUTPUT_DIR / str(year)

    year_folder.mkdir(
        parents=True,
        exist_ok=True,
    )

    for month in range(1, 13):

        last_day = calendar.monthrange(
            year,
            month,
        )[1]

        days = [
            f"{day:02d}"
            for day in range(1, last_day + 1)
        ]

        times = [
            f"{hour:02d}:00"
            for hour in range(24)
        ]

        for tile in tiles:

            tile_id = tile["id"]

            output_file = year_folder / (
                f"{year}_{month:02d}_"
                f"tile_{tile_id:03d}.grib"
            )

            # Skip tiles that were already downloaded so runs can be resumed.
            if (
                output_file.exists()
                and output_file.stat().st_size > 0
            ):
                print(
                    f"[SKIP] {year}-{month:02d} "
                    f"tile {tile_id:03d}"
                )
                skipped += 1
                continue

            temp_file = output_file.with_name(
                output_file.stem + ".part.grib"
            )

            print()
            print("-" * 70)
            print(
                f"Year: {year} | Month: {month:02d} "
                f"| Tile: {tile_id:03d}"
            )
            print(
                f"Area: N={tile['north']}, "
                f"W={tile['west']}, "
                f"S={tile['south']}, "
                f"E={tile['east']}"
            )
            print(f"Output: {output_file}")
            print("-" * 70)

            request = {
                "product_type": ["reanalysis"],
                "variable": VARIABLES,
                "year": [str(year)],
                "month": [f"{month:02d}"],
                "day": days,
                "time": times,
                "area": [
                    tile["north"],
                    tile["west"],
                    tile["south"],
                    tile["east"],
                ],
                "data_format": "grib",
            }

            # Download to a temporary .part.grib file and retry transient failures.
            success = False

            for attempt in range(
                1,
                MAX_ATTEMPTS + 1,
            ):
                try:
                    if temp_file.exists():
                        temp_file.unlink()

                    print(
                        f"Attempt {attempt}/{MAX_ATTEMPTS}"
                    )

                    result = client.retrieve(
                        DATASET,
                        request,
                    )

                    result.download(
                        str(temp_file)
                    )

                    if (
                        not temp_file.exists()
                        or temp_file.stat().st_size == 0
                    ):
                        raise RuntimeError(
                            "Downloaded file is missing or empty."
                        )

                    # Rename only after a successful download.
                    temp_file.replace(output_file)

                    size_mb = (
                        output_file.stat().st_size
                        / (1024 * 1024)
                    )

                    print(
                        f"[DONE] {output_file.name} "
                        f"({size_mb:.2f} MB)"
                    )

                    successful += 1
                    success = True
                    break

                except Exception as error:
                    print(
                        f"[ERROR] {year}-{month:02d} "
                        f"tile {tile_id:03d}: {error}"
                    )

                    if temp_file.exists():
                        temp_file.unlink()

                    error_text = str(error).lower()

                    # Stop immediately on non-retryable API or auth errors.
                    permanent_errors = [
                        "cost limits exceeded",
                        "request is too large",
                        "not valid",
                        "invalid",
                        "403 client error",
                        "401 client error",
                        "forbidden",
                    ]

                    if any(
                        term in error_text
                        for term in permanent_errors
                    ):
                        print(
                            "[STOP] Request rejected. "
                            "Reduce TILE_SIZE or check "
                            "the dataset request parameters."
                        )
                        break

                    if attempt < MAX_ATTEMPTS:
                        print(
                            f"Waiting {RETRY_DELAY_SECONDS} "
                            "seconds before retrying..."
                        )
                        time.sleep(
                            RETRY_DELAY_SECONDS
                        )

            if not success:
                failed += 1
                print(
                    f"[FAILED] {year}-{month:02d} "
                    f"tile {tile_id:03d}"
                )


# Print final download summary.

print()
print("=" * 70)
print("DOWNLOAD PROCESS FINISHED")
print("=" * 70)

print(f"Successful: {successful}")
print(f"Skipped:    {skipped}")
print(f"Failed:     {failed}")
print(f"Output:     {OUTPUT_DIR}")

print("=" * 70)
