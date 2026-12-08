# WPPNRI 711 Multi-Source Fact Constellation Data Warehouse (INFOTECH)

Official ETL pipeline, Kimball Fact Constellation DDL, quality-gate verification, and descriptive OLAP reproduction repository accompanying the manuscript:

> **Data Warehouse Konstelasi Fakta untuk Analisis Perikanan dan Oseanografi di WPPNRI 711**  
> (*Fact Constellation Data Warehouse for Fisheries and Oceanographic Analytics in WPPNRI 711*)  
> Howard Putra Deo, Dedi Trisnawarman\*, Hugeng Hugeng — Universitas Tarumanagara

---

## Architecture Overview

This repository integrates two heterogeneous marine datasets spanning **2021–2024 (1,461 days)** within the WPPNRI 711 study bounding box (`-3.226°` to `4.800° N`, `102.681°` to `110.304° E`) into a single embedded columnar **DuckDB** data warehouse (`gfw-c3s-warehouse.duckdb`, **290.01 MB**):

1. **Global Fishing Watch (GFW) v3.0.0** — 1,461 daily AIS CSV files (`0.01°` spatial grid)  
   DOI: <https://doi.org/10.5281/zenodo.14982712>
2. **Copernicus Climate Change Service (C3S) ERA5 Single Levels** — 1,920 hourly GRIB1 tiles (`20 tiles × 48 months × 2 variable groups`; `0.25°` atmospheric & `0.50°` wave grids)  
   Portal: <https://cds.climate.copernicus.eu>

### 7-Table Kimball Fact Constellation Schema

| Table | Role | Grain | Row Count |
| --- | --- | --- | ---: |
| `Dim_Waktu` | Conformed Dimension | Daily (`waktu_key` + `monsoon_season`) | 1,461 |
| `Dim_Lokasi_Fishing` | Spatial Dimension | `0.01°` AIS grid + Uber H3 Res 6 (7,480 unique cells) | 89,733 |
| `Dim_Lokasi_C3S` | Spatial Dimension | `0.25°` marine ERA5 grid + Uber H3 Res 6 (809 cells) | 809 |
| `Dim_Flag` | Categorical Dimension | Vessel flag code (ISO-3 & GFW attribution codes) | 46 |
| `Dim_Gear` | Categorical Dimension | GFW fishing gear class | 16 |
| `Fact_Fishing` | Fact Table (AIS) | `(waktu_key, lokasi_key_fishing, flag_key, geartype_key)` | 2,078,905 |
| `Fact_Cuaca` | Fact Table (ERA5) | `(waktu_key, lokasi_key_c3s)` | 1,181,949 |

---

## Pre-Built Data Warehouse Download

Because `gfw-c3s-warehouse.duckdb` (**290.01 MB**) exceeds GitHub's 100 MB per-file Git push limit, the pre-built 7-table DuckDB database is distributed via **GitHub Releases** (`v1.0.0`):

- Download `gfw-c3s-warehouse.duckdb` from the [Releases page](https://github.com/howard-howard/infotech/releases) and place it at `data/load/gfw-c3s-warehouse.duckdb`.
- **SHA-256 checksum:** `0362c68d51b99ff8c3df8c15a460427caa431f7d9a2a77c677bba135cd2dbb25`

---

## Execution Environment

All ETL, verification, and descriptive OLAP workloads were executed on a single consumer-grade machine:
- **CPU:** AMD Ryzen 7 5800HS (8 cores / 16 threads)
- **RAM:** 16 GB
- **Storage:** 512 GB SSD
- **OS & Software:** Windows 11, Python 3.14, Polars 1.44.1, Uber H3, DuckDB 1.5.4

---

## Quick Start

### 1. Install Dependencies
```bash
pip install -r requirements.txt
```

### 2. Verify Quality Gate & Reproduce Descriptive OLAP (Tables 1–5)
After downloading `gfw-c3s-warehouse.duckdb` to `data/load/gfw-c3s-warehouse.duckdb`:
```bash
python scripts/verify_warehouse.py --db data/load/gfw-c3s-warehouse.duckdb
python scripts/run_olap_descriptive.py --db data/load/gfw-c3s-warehouse.duckdb
```

### 3. Rebuild Warehouse from Raw Sources (Optional)
Configure `.env` from `.env.example` (providing `CDSAPI_KEY` and optional `DATA_DIR`), then run:
```bash
# Stage 1: Extract
python src/extract/get_time.py
python src/extract/get_gfw.py
python src/extract/get_cds.py
python src/extract/get_cds_update.py

# Stage 2: Transform (Polars + Parallel GRIB1 + Uber H3 Res 6)
python src/transform/transform_gfw.py
python src/transform/transform_cds.py

# Stage 3: In-Database DuckDB SQL Load (with PK/FK ART indexes)
python src/load/load_warehouse.py
```

---

## Repository Structure
- `src/config.py` — Configurable paths (`DATA_DIR`), WPPNRI 711 bounding box, and monsoon season mapping.
- `src/extract/` — GFW lazy CSV clipper, Copernicus ERA5 `2° × 2°` tile downloaders, and `Dim_Waktu` generator.
- `src/transform/` — GFW domain cleaning & H3 Res-6 indexing; ERA5 parallel GRIB1 decoder, hourly vector wind magnitude, circular wave direction averaging, unit conversions, and `0.50° → 0.25°` nearest-neighbor alignment.
- `src/load/load_warehouse.py` — In-database DuckDB SQL loader enforcing composite PKs and 6 FK paths.
- `sql/schema_ddl.sql` — Formal 7-table Fact Constellation DDL.
- `sql/olap_queries.sql` — Descriptive OLAP queries (Roll-Up, Slice, and pre-aggregated CTE Cross-Fact Drill-Across).
- `scripts/verify_warehouse.py` — Reproduces Table 1 (catalog) and Table 2 (6-FK anti-join & physical domain audit).
- `scripts/run_olap_descriptive.py` — Reproduces Tables 3, 4, and 5.

## Notes on Spatial Scope
Extraction uses a rectangular geographic bounding box (`-3.226°` to `4.800° N`, `102.681°` to `110.304° E`) aligned to the ERA5 `2° × 2°` tile grid; consequently, portions of adjacent waters (such as the Singapore Strait and Peninsular Malaysia coast) are included within the study box as documented in the manuscript.
