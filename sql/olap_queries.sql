-- Descriptive OLAP Queries for INFOTECH Paper (Tables 3, 4, and 5)

-- [Table 3] Annual Roll-Up & Fishing Effort Ratio (FER)
SELECT
    w.tahun,
    COUNT(*) AS jumlah_observasi,
    ROUND(SUM(f.hours), 2) AS total_jam_kehadiran,
    ROUND(SUM(f.fishing_hours), 2) AS total_jam_penangkapan,
    ROUND(SUM(f.fishing_hours) / NULLIF(SUM(f.hours), 0) * 100.0, 2) AS fer_pct
FROM Fact_Fishing f
JOIN Dim_Waktu w ON f.waktu_key = w.waktu_key
GROUP BY w.tahun
ORDER BY w.tahun;

-- [Table 4a] Slice: Top-5 Vessel Flags
SELECT
    fl.flag_name,
    ROUND(SUM(f.fishing_hours), 2) AS jam_penangkapan
FROM Fact_Fishing f
JOIN Dim_Flag fl ON f.flag_key = fl.flag_key
GROUP BY fl.flag_name
ORDER BY jam_penangkapan DESC
LIMIT 5;

-- [Table 4b] Slice: Top-5 Fishing Gear Types
SELECT
    g.geartype,
    ROUND(SUM(f.fishing_hours), 2) AS jam_penangkapan
FROM Fact_Fishing f
JOIN Dim_Gear g ON f.geartype_key = g.geartype_key
GROUP BY g.geartype
ORDER BY jam_penangkapan DESC
LIMIT 5;

-- [Table 5] Cross-Fact Temporal Drill-Across (Pre-Aggregated CTE Pattern Anti-Fan-Out)
WITH agg_fishing AS (
    SELECT
        w.monsoon_season,
        COUNT(DISTINCT l.hex_id) AS sel_h3_aktif,
        ROUND(SUM(CASE WHEN fl.flag_name = 'IDN' THEN f.fishing_hours ELSE 0 END), 2) AS tangkap_idn,
        ROUND(SUM(CASE WHEN fl.flag_name <> 'IDN' THEN f.fishing_hours ELSE 0 END), 2) AS tangkap_asing,
        ROUND(SUM(f.fishing_hours), 2) AS total_tangkap
    FROM Fact_Fishing f
    JOIN Dim_Waktu w ON f.waktu_key = w.waktu_key
    JOIN Dim_Lokasi_Fishing l ON f.lokasi_key_fishing = l.lokasi_key_fishing
    JOIN Dim_Flag fl ON f.flag_key = fl.flag_key
    GROUP BY w.monsoon_season
),
agg_cuaca AS (
    SELECT
        w.monsoon_season,
        ROUND(AVG(c.wind_speed_mean_ms), 2) AS angin_ms,
        ROUND(AVG(c.wave_height_mean_m), 2) AS gel_rata_m,
        ROUND(MAX(c.wave_height_max_m), 2) AS gel_maks_m,
        ROUND(AVG(c.sst_mean_c), 2) AS sst_c,
        ROUND(AVG(c.precipitation_total_mm), 2) AS hujan_mm_hari
    FROM Fact_Cuaca c
    JOIN Dim_Waktu w ON c.waktu_key = w.waktu_key
    GROUP BY w.monsoon_season
)
SELECT
    f.monsoon_season,
    f.sel_h3_aktif,
    f.tangkap_idn,
    f.tangkap_asing,
    f.total_tangkap,
    c.angin_ms,
    c.gel_rata_m,
    c.gel_maks_m,
    c.sst_c,
    c.hujan_mm_hari
FROM agg_fishing f
JOIN agg_cuaca c ON f.monsoon_season = c.monsoon_season
ORDER BY CASE f.monsoon_season
    WHEN 'West_Monsoon' THEN 1
    WHEN 'Transition_1' THEN 2
    WHEN 'East_Monsoon' THEN 3
    ELSE 4
END;
