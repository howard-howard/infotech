"""Shared configuration for the WPPNRI 711 Multi-Source Fact Constellation Data Warehouse.

Defines configurable directory paths (via DATA_DIR environment variable),
the WPPNRI 711 study bounding box, H3 spatial resolution, and monsoon seasons.
"""

import os
from pathlib import Path
from typing import Dict, List

# Base data directory (override via DATA_DIR env var; defaults to ./data)
DATA_ROOT: Path = Path(os.getenv("DATA_DIR", "data"))
RAW_DIR: Path = DATA_ROOT / "raw"
TRANSFORM_DIR: Path = DATA_ROOT / "transform"
LOAD_DIR: Path = DATA_ROOT / "load"

WAREHOUSE_DB_PATH: Path = LOAD_DIR / "gfw-c3s-warehouse.duckdb"
GFW_STAGING_DB: Path = TRANSFORM_DIR / "gfw_transformed.duckdb"
CDS_STAGING_DB: Path = TRANSFORM_DIR / "cds_transformed.duckdb"

# Geographic bounding box encompassing WPPNRI 711 (decimal degrees)
NATUNA_BBOX: Dict[str, float] = {
    "min_lat": -3.226,
    "max_lat": 4.800,
    "min_lon": 102.681,
    "max_lon": 110.304,
}

# Expanded ERA5 extraction bounding box aligned to 0.25-degree grid
ERA5_BBOX: Dict[str, float] = {
    "north": 5.00,
    "west": 102.50,
    "south": -3.25,
    "east": 110.50,
}

H3_RESOLUTION: int = 6
START_YEAR: int = 2021
END_YEAR: int = 2024

MONSOON_SEASONS_ORDER: List[str] = [
    "West_Monsoon",
    "Transition_1",
    "East_Monsoon",
    "Transition_2",
]

MONSOON_MONTH_MAP: Dict[str, List[int]] = {
    "West_Monsoon": [12, 1, 2],
    "Transition_1": [3, 4, 5],
    "East_Monsoon": [6, 7, 8],
    "Transition_2": [9, 10, 11],
}
