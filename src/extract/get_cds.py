"""Download hourly ERA5 atmospheric and wave-height data for the Natuna Sea.

Retrieves 2021-2024 reanalysis data from the Copernicus Climate Data Store (CDS)
by splitting the study area into 2x2 degree tiles to stay within API limits.

Inputs:
    CDSAPI_KEY (and optional CDSAPI_URL) from the local .env file.

Outputs:
    Monthly GRIB (binary weather grid format) tile files written to:
    data\\raw\\cds\\<year>\\<year>_<month>_tile_<id>.grib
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
OUTPUT_DIR = Path(os.getenv("DATA_DIR", "data")) / "raw" / "cds"

DATASET = "reanalysis-era5-single-levels"

# First-batch ERA5 variables: wind components, pressure, sea surface temp, wave height.
VARIABLES = [
    "10m_u_component_of_wind",
    "10m_v_component_of_wind",
    "mean_sea_level_pressure",
    "sea_surface_temperature",
    "significant_height_of_combined_wind_waves_and_swell"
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

# Each API request covers a 2x2 degree tile aligned to the 0.25-degree grid.
TILE_SIZE = 2.0

client = cdsapi.Client(
    url=api_url,
    key=api_key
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
            north - TILE_SIZE
        )

        west = WEST

        while west < EAST:

            tile_east = min(
                EAST,
                west + TILE_SIZE
            )

            tiles.append({
                "id": tile_id,
                "north": round(north, 2),
                "west": round(west, 2),
                "south": round(tile_south, 2),
                "east": round(tile_east, 2)
            })

            tile_id += 1

            west = tile_east

        north = tile_south

    return tiles


tiles = create_tiles()


# Print download configuration summary.

print()
print("=" * 70)
print("ERA5 DOWNLOAD")
print("=" * 70)

print(f"Dataset:       {DATASET}")
print(f"Variables:     {len(VARIABLES)}")
print(f"Tiles:         {len(tiles)}")
print(f"Years:         {START_YEAR} - {END_YEAR}")
print(f"Tile size:     {TILE_SIZE} degrees")
print()
print("Requested area:")
print(
    f"  North = {ORIGINAL_NORTH}"
)
print(
    f"  West  = {ORIGINAL_WEST}"
)
print(
    f"  South = {ORIGINAL_SOUTH}"
)
print(
    f"  East  = {ORIGINAL_EAST}"
)
print()
print("ERA5 grid-aligned area:")
print(
    f"  North = {NORTH}"
)
print(
    f"  West  = {WEST}"
)
print(
    f"  South = {SOUTH}"
)
print(
    f"  East  = {EAST}"
)

print("=" * 70)
print()


# Download monthly GRIB files for every year, month, and tile.

for year in range(
    START_YEAR,
    END_YEAR + 1
):

    year_folder = (
        OUTPUT_DIR / str(year)
    )

    year_folder.mkdir(
        parents=True,
        exist_ok=True
    )

    for month in range(1, 13):

        # Build the full list of days and 24 hourly timestamps for this month.
        last_day_number = calendar.monthrange(
            year,
            month
        )[1]

        days = [
            f"{day:02d}"
            for day in range(
                1,
                last_day_number + 1
            )
        ]

        times = [
            f"{hour:02d}:00"
            for hour in range(24)
        ]

        for tile in tiles:

            tile_id = tile["id"]

            output_file = (
                year_folder
                / (
                    f"{year}_"
                    f"{month:02d}_"
                    f"tile_{tile_id:03d}.grib"
                )
            )

            # Skip tiles that were already downloaded so runs can be resumed.
            if (
                output_file.exists()
                and output_file.stat().st_size > 0
            ):

                size_mb = (
                    output_file.stat().st_size
                    / 1024
                    / 1024
                )

                print(
                    f"[SKIP] "
                    f"{year}-{month:02d} "
                    f"tile {tile_id:03d} "
                    f"({size_mb:.2f} MB)"
                )

                continue


            print()
            print("=" * 70)

            print(
                f"Downloading "
                f"{year}-{month:02d} "
                f"tile {tile_id:03d}"
            )

            print(
                "Area:"
                f" N={tile['north']}"
                f" W={tile['west']}"
                f" S={tile['south']}"
                f" E={tile['east']}"
            )

            print(
                f"Output: {output_file}"
            )

            print("=" * 70)


            request = {

                "product_type": [
                    "reanalysis"
                ],

                "variable": VARIABLES,

                "year": [
                    str(year)
                ],

                "month": [
                    f"{month:02d}"
                ],

                "day": days,

                "time": times,

                "area": [
                    tile["north"],
                    tile["west"],
                    tile["south"],
                    tile["east"]
                ],

                "data_format": "grib",

                "download_format": "unarchived"
            }


            # Retry up to 3 times with a 30-second pause between failed attempts.
            success = False

            for attempt in range(1, 4):

                try:

                    print(
                        f"Attempt {attempt}/3..."
                    )

                    client.retrieve(
                        DATASET,
                        request,
                        str(output_file)
                    )

                    print()
                    print(
                        f"[DONE] "
                        f"{year}-{month:02d} "
                        f"tile {tile_id:03d}"
                    )

                    success = True

                    break


                except Exception as error:

                    print()
                    print(
                        f"[ERROR] "
                        f"{year}-{month:02d} "
                        f"tile {tile_id:03d}"
                    )

                    print(error)


                    if attempt < 3:

                        print(
                            "Waiting 30 seconds..."
                        )

                        time.sleep(30)


            if not success:

                print()
                print(
                    f"[FAILED] "
                    f"{year}-{month:02d} "
                    f"tile {tile_id:03d}"
                )

                print(
                    "Moving to next tile."
                )

                continue


print()
print("=" * 70)
print("ALL DOWNLOADS COMPLETED")
print("=" * 70)