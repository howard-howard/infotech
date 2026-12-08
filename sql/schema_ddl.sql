-- Kimball Fact Constellation DDL for WPPNRI 711 Multi-Source Data Warehouse
-- Engine: DuckDB (gfw-c3s-warehouse.duckdb)
-- Tables: 5 Dimension Tables + 2 Fact Tables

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

CREATE TABLE Dim_Gear (
    geartype_key SMALLINT PRIMARY KEY,
    nama_geartype VARCHAR NOT NULL,
    geartype VARCHAR NOT NULL
);

CREATE TABLE Dim_Flag (
    flag_key SMALLINT PRIMARY KEY,
    nama_flag VARCHAR NOT NULL,
    flag_name VARCHAR NOT NULL,
    flag_name_full VARCHAR NOT NULL
);

CREATE TABLE Dim_Lokasi_C3S (
    lokasi_key_c3s INTEGER PRIMARY KEY,
    latitude DOUBLE NOT NULL,
    longitude DOUBLE NOT NULL,
    grid_025_lat DOUBLE NOT NULL,
    grid_025_lon DOUBLE NOT NULL,
    hex_id VARCHAR NOT NULL
);

CREATE TABLE Dim_Lokasi_Fishing (
    lokasi_key_fishing INTEGER PRIMARY KEY,
    latitude DOUBLE NOT NULL,
    longitude DOUBLE NOT NULL,
    grid_001_lat DOUBLE NOT NULL,
    grid_001_lon DOUBLE NOT NULL,
    hex_id VARCHAR NOT NULL
);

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
