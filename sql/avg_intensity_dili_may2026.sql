-- avg_intensity_dili_may2026.sql
--
-- Part 3: SQL & Analysis
--
-- Assumes a Postgres table `outcomes` with flattened geography columns,
-- matching the output of the Signal Normalizer in this prototype:
--
--   CREATE TABLE outcomes (
--       sage_id          UUID PRIMARY KEY,
--       programme_id     UUID NOT NULL,
--       metric_id        TEXT NOT NULL,
--       metric_label     TEXT NOT NULL,
--       value            NUMERIC,
--       unit             TEXT NOT NULL,
--       measurement_date TIMESTAMPTZ,        -- NULL when recorded_at was malformed/missing
--       confidence       FLOAT NOT NULL,
--       region_name      TEXT,
--       country_name     TEXT,
--       country_iso3     TEXT,
--       lat              FLOAT,
--       lon              FLOAT
--   );
--
-- Note: measurement_date is nullable because our anomaly-handling logic
-- (Requirement 1) deliberately sets it to NULL when recorded_at could not
-- be parsed, rather than guessing a date. Those rows are naturally
-- excluded by the date range filter below, which is the correct behavior
-- for a month-specific average.

-- ============================================================
-- Primary query: simple average, all confidence levels included
-- ============================================================
SELECT
    region_name,
    country_iso3,
    AVG(value)                              AS avg_intensity,
    COUNT(*)                                AS sample_count,
    MIN(measurement_date)                   AS earliest_reading,
    MAX(measurement_date)                   AS latest_reading
FROM outcomes
WHERE region_name = 'Dili'
  AND metric_id = 'PD5730'
  AND measurement_date >= '2026-05-01T00:00:00Z'
  AND measurement_date <  '2026-06-01T00:00:00Z'
  AND value IS NOT NULL
GROUP BY region_name, country_iso3;


-- ============================================================
-- Alternative: confidence-weighted average, excluding low-trust rows
-- ============================================================
-- Rationale (see README "Confidence in analysis" section): a record
-- with confidence 0.2 (e.g. malformed timestamp) may still have a
-- perfectly valid intensity `value`, but we cannot be sure its
-- measurement_date is even correct, so including it in a
-- month-bounded average is questionable. Since measurement_date is
-- NULL for those rows in our schema, they are already excluded by
-- the date filter above. This second version makes that exclusion an
-- explicit, visible business rule instead of an accidental side
-- effect of NULL filtering, and additionally drops any row below a
-- chosen confidence threshold for analyses where the date IS valid
-- but other fields (coordinates, country) were flagged.

SELECT
    region_name,
    country_iso3,
    AVG(value)      AS avg_intensity_high_confidence,
    COUNT(*)        AS sample_count
FROM outcomes
WHERE region_name = 'Dili'
  AND metric_id = 'PD5730'
  AND measurement_date >= '2026-05-01T00:00:00Z'
  AND measurement_date <  '2026-06-01T00:00:00Z'
  AND value IS NOT NULL
  AND confidence >= 0.5   -- threshold is a tunable analytical choice, not a hard rule
GROUP BY region_name, country_iso3;
