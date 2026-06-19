# SAGE Outcome Pipeline

A Python pipeline that ingests raw nighttime-lights observations (VIIRS/DMSP format) and normalizes them into SAGE Outcome Entities, complete with confidence scoring, anomaly logging, and geography resolution.

---

## Project Structure

```
sage-pipeline/
├── run_pipeline.py          # CLI entrypoint - ties ingestion + normalization together
├── sample_input.json        # Single clean record (the task sample)
├── sample_batch.json        # 7-record batch covering all edge cases
├── pipeline/
│   ├── ingest.py            # Part 1: loads local JSON and fetches remote STAC metadata
│   ├── normalizer.py        # Part 2: validates fields, scores confidence, builds SAGE record
│   ├── geography.py         # ISO3 resolver - alias table + optional pycountry fallback
│   └── anomalies.py         # In-memory anomaly collector, serialized to JSON at end of run
├── output/
│   ├── outcomes.json        # Normalized SAGE Outcome records (generated)
│   └── anomaly_log.json     # Per-field anomaly entries (generated)
├── sql/
│   └── avg_intensity_dili_may2026.sql
└── tests/
    └── test_normalizer.py
```

---

## How to Run

No external dependencies. Everything runs on Python 3.8+ stdlib.

```bash
# Single record
python run_pipeline.py --input sample_input.json

# Batch (array of records)
python run_pipeline.py --input sample_batch.json --batch

# Custom output directory
python run_pipeline.py --input sample_input.json --out-dir results

# Tests
python -m unittest tests/test_normalizer.py -v
```

Optionally install `pycountry` for broader country-name coverage:

```bash
pip install pycountry
```

The pipeline runs correctly without it — `pycountry` is only a fallback for country names not in the built-in alias table.

---

## Architecture

### How a record flows through the pipeline

```
raw JSON file
      │
      ▼
┌─────────────┐
│  ingest.py  │  load_local_record() / load_local_batch()
│             │  Reads file, parses JSON, returns (record, error) tuples.
│             │  Never raises — all failures returned as data.
└──────┬──────┘
       │  raw dict
       ▼
┌──────────────────┐
│  normalizer.py   │  normalize_record(raw, programme_id, anomaly_log)
│                  │
│  1. Extract      │  Pulls observation{} and metadata{} sub-objects.
│  2. Validate     │  Checks timestamp, lat/lon, intensity, country name.
│  3. Score        │  Computes confidence (see methodology below).
│  4. Resolve geo  │  Calls geography.resolve_country_iso3(country_name).
│  5. Assemble     │  Builds the SAGE Outcome Entity dict.
└──────┬───────────┘
       │  SAGE record + anomaly entries
       ▼
┌──────────────────┐     ┌─────────────────────┐
│  outcomes.json   │     │  anomaly_log.json    │
│  (clean output)  │     │  (separate log)      │
└──────────────────┘     └─────────────────────┘
```

Each record produces exactly one SAGE Outcome Entity regardless of how many fields were bad. Anomalies are routed to the log — the output record stays schema-compliant and is never dropped.

### Why a separate anomaly log instead of inline error fields?

The SAGE schema has a fixed set of required fields. Embedding `_errors` or `_warnings` inside the record breaks schema compliance and makes downstream consumers harder to write (they have to defensively handle extra keys). A separate log keeps the output clean and queryable on its own, while still satisfying the "do not fail silently" requirement — every bad value is captured with its `sage_id`, the offending raw value, and what action was taken.

### Geography resolution

`geography.py` resolves a free-text country name to an ISO 3166-1 alpha-3 code in two steps:

1. **Alias table** (checked first): a hardcoded dict of known-inconsistent names (`"Timor-Leste"`, `"East Timor"`, `"UK"`, etc.) keyed in lowercase for case-insensitive matching. This is the highest-priority path — explicit aliases are always safer than fuzzy matching.
2. **pycountry** (fallback, if installed): covers the full ISO list for any name not in the alias table.
3. **None** if neither resolves it — never a guess. The caller logs it as an anomaly.

The alias table guarantees `"Timor-Leste" → "TLS"` works with zero dependencies.

---

## Confidence Score Methodology

Confidence is computed as a **transparent, additive deduction model** — start at `1.0` and subtract for each data quality problem found. This makes every score fully auditable against the anomaly log.

### Scoring table

| Check | Pass condition | Penalty on failure |
|---|---|---|
| Timestamp (`recorded_at`) | Parses as ISO 8601, non-empty string | **Hard override: confidence fixed at 0.2** |
| Coordinates (`lat`/`lon`) | `lat` ∈ [−90, 90], `lon` ∈ [−180, 180], both numeric | −0.25 |
| Intensity | Present, numeric, ≥ 0 | −0.25 |
| Country resolution | `country_name` maps to a known ISO3 | −0.15 |
| Region name | `region_name` present | −0.05 |

**Final score:** `max(0.0, 1.0 − sum_of_deductions)`

**Exception:** if the timestamp check fails, the score is fixed at exactly `0.2` regardless of every other check. The other checks still run (their anomalies are still logged), but they don't move the number — `0.2` is the floor for this specific failure mode, as required.

### Why these weights?

- **Timestamp gets a hard override** because the task explicitly requires `confidence = 0.2` for this case, and because a reading without a reliable timestamp cannot be placed in a time series at all — it's a categorically different kind of problem, not just "slightly less trustworthy."
- **Coordinates and intensity (−0.25 each)** are the largest deductions because they corrupt the measurement itself. A light reading you can't locate or whose value is missing/negative is barely usable.
- **Country resolution (−0.15)** is meaningful but smaller — the measurement is still valid, it just can't be joined to country-level aggregates reliably.
- **Region name (−0.05)** is the smallest — a completeness gap, not a correctness one. The record is still usable at country level.

### Example scores from the batch run

| Record | Issues | Score |
|---|---|---|
| Dili, clean timestamp | None | `1.0` |
| Dili, `"not-a-valid-timestamp"` | Bad timestamp | `0.2` |
| Dili, missing `recorded_at` | Missing timestamp | `0.2` |
| Westminster, UK, all clean | None | `1.0` |
| "Atlantis" (unknown country) | Unresolvable country | `0.85` |
| lat=999 (out of range) | Invalid coordinates | `0.75` |

---

## Schema Drift — Handling Field Name Changes

Schema drift is when an upstream source renames a field (e.g. `intensity` becomes `radiance`) or restructures a sub-object without notice. The pipeline handles this in three layers:

### Layer 1 — Field-mapping config (decouple lookup from use)

Instead of hardcoding `observation.get("intensity")`, the next iteration would use a config file:

```json
{
  "intensity": ["observation.intensity", "observation.radiance", "observation.value"],
  "recorded_at": ["observation.recorded_at", "observation.timestamp", "observation.ts"],
  "lat": ["observation.lat", "observation.latitude"],
  "lon": ["observation.lon", "observation.longitude", "observation.lng"]
}
```

The normalizer walks each candidate path in order and uses the first one present. When the source renames `intensity` to `radiance`, one line changes in the config — no code deployment, and both old and new field names work simultaneously during a migration window.

### Layer 2 — Boundary validation with quarantine, not crash

Before any field mapping, the raw payload is checked against a versioned JSON Schema. A record that doesn't match any known schema version gets routed to a dead-letter queue (or appended to the anomaly log with the full raw payload preserved), not processed silently or dropped silently. This gives a human the exact unmodified payload to diagnose what changed, rather than a vague error message with no context.

This is the same pattern already in use for individual bad fields in this prototype (every anomaly preserves `raw_value`) — just applied one level up, at "I don't recognize this record's shape at all."

### Layer 3 — Version the normalizer's output

Add a `normalizer_version` field to each SAGE record:

```json
"normalizer_version": "1.2.0"
```

This lets anyone debugging a sudden confidence-score shift or missing-field run query "which records were produced by which mapping version." A renamed field becomes a traceable event — "records after 2026-06-01 were processed under v1.3.0, after the source renamed `intensity` to `radiance`" — instead of a silent mystery.

---

## SQL Query — Average Intensity, Dili, May 2026

The SQL assumes a Postgres table with geography columns flattened to the top level:

```sql
-- Primary: simple average
SELECT
    region_name,
    country_iso3,
    AVG(value)            AS avg_intensity,
    COUNT(*)              AS sample_count,
    MIN(measurement_date) AS earliest_reading,
    MAX(measurement_date) AS latest_reading
FROM outcomes
WHERE region_name    = 'Dili'
  AND metric_id      = 'PD5730'
  AND measurement_date >= '2026-05-01T00:00:00Z'
  AND measurement_date <  '2026-06-01T00:00:00Z'
  AND value IS NOT NULL
GROUP BY region_name, country_iso3;
```

Records with a bad or missing timestamp have `measurement_date = NULL` by design, so they fall out of the date range filter automatically — a reading you can't date cannot contribute to a month-specific average.

A second confidence-filtered variant (`confidence >= 0.5`) is provided in `sql/avg_intensity_dili_may2026.sql` for analyses where records with flagged coordinates or unresolved countries should also be excluded.

---

## Assumptions

- The flat `{lat, lon, intensity, recorded_at}` JSON shape in the sample is treated as a post-extraction representation — the actual World Bank "Light Every Night" dataset is distributed as Cloud-Optimized GeoTIFFs, not a REST endpoint returning this shape.
- `programme_id` is a single UUID generated once per pipeline run, shared across all records in a batch, to simulate "these observations belong to one monitoring programme." In production this would come from a programme registry keyed on the record's source and project fields.
- Confidence deduction weights are judgment-based for this prototype and would be calibrated against labeled historical records in production.
- `measurement_date` is set to `null` (never a fabricated date) when `recorded_at` is bad, so bad records cannot silently distort time-series aggregates.
