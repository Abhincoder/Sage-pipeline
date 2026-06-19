"""
normalizer.py

Part 2: The "Signal Normalizer" agent.

Transforms a raw VIIRS/DMSP-style record into a SAGE Outcome Entity,
per the SAGE Common Data Schema:

    {
      "sage_id": "uuid",
      "programme_id": "uuid (dummy)",
      "metric_id": "PD5730",
      "metric_label": "Nighttime Light Intensity",
      "value": <number>,
      "unit": "intensity_units",
      "measurement_date": "ISO 8601",
      "confidence": <float 0-1>
    }

Plus a `geography` sub-object (not strictly required by the schema as
given, but implied by Requirement 2 - "Ensure the geography object
maps Timor-Leste to TLS" - so we add it as a clearly-separated
extension field rather than overloading the required fields):

    "geography": {
      "region_name": ...,
      "country_name": ...,
      "country_iso3": ...,
      "lat": ...,
      "lon": ...
    }

CONFIDENCE SCORE METHODOLOGY
-----------------------------
We treat confidence as a transparent, additive checklist rather than a
black box. Start at a baseline of 1.0 and apply deductions for each
data-quality concern found. This makes the score auditable: anyone
can look at the anomaly log and know exactly why a record scored what
it did.

Checks and deductions:

  1. Timestamp validity (HARD OVERRIDE, per task spec):
     - If `recorded_at` is missing, empty, or fails ISO 8601 parsing,
       confidence is FORCED to exactly 0.2, regardless of any other
       factor. This is a direct implementation of Requirement 1: the
       record is still processed (never dropped), but heavily
       discounted, because a measurement without a reliable timestamp
       cannot be reliably placed in a time series.
     - This override takes priority over all other deductions below -
       if the timestamp is bad, the other checks still run (and are
       logged as anomalies if they fail) but they do not further
       reduce confidence below or push it back above 0.2. 0.2 is a
       fixed penalty floor for this specific failure mode, as
       specified.

  2. Coordinate validity (deduct 0.25 if failed):
     - lat must be a number in [-90, 90]; lon must be a number in
       [-180, 180]. Out-of-range or non-numeric coordinates mean the
       observation cannot be reliably geolocated.

  3. Intensity validity (deduct 0.25 if failed):
     - `intensity` must be present and a non-negative number. A
       missing or negative light-intensity reading indicates a sensor
       or upstream extraction problem.

  4. Country resolution (deduct 0.15 if failed):
     - `country_name` must resolve to a known ISO3 code via
       geography.py. An unresolvable country name doesn't invalidate
       the measurement itself, but it weakens downstream usability
       (can't reliably join to country-level aggregates), hence a
       smaller deduction than coordinates/intensity.

  5. Region name presence (deduct 0.05 if failed):
     - `region_name` missing is a minor completeness issue - the
       record is still usable at country level - so it gets the
       smallest deduction.

Final confidence (when the timestamp is valid) is:
    max(0.0, 1.0 - sum_of_applicable_deductions)

This is a deliberately simple, explainable linear model appropriate
for a prototype. A production version would likely calibrate these
weights against known-good vs known-bad historical records rather
than assigning them by judgment.
"""

import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple

from . import geography
from .anomalies import AnomalyLog


METRIC_ID = "PD5730"
METRIC_LABEL = "Nighttime Light Intensity"
UNIT = "intensity_units"
BAD_TIMESTAMP_CONFIDENCE = 0.2

# ISO 8601 parsing: Python's datetime.fromisoformat() (3.11+) handles
# the trailing "Z" directly. We support older Python by normalizing
# "Z" -> "+00:00" ourselves, since that's a common real-world quirk.
_ISO_Z_SUFFIX = re.compile(r"Z$")


def _parse_iso8601(value: Any) -> Tuple[Optional[datetime], Optional[str]]:
    """Attempt to parse a value as an ISO 8601 timestamp.

    Returns (datetime, None) on success, or (None, reason) on
    failure. Treats missing, non-string, or unparseable values all as
    failure - this is intentionally strict, since a malformed
    timestamp is exactly the anomaly case Requirement 1 asks us to
    handle.
    """
    if value is None:
        return None, "missing"
    if not isinstance(value, str) or not value.strip():
        return None, f"not_a_nonempty_string: {value!r}"

    normalized = _ISO_Z_SUFFIX.sub("+00:00", value.strip())
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        return None, f"unparseable: {value!r}"

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)

    return dt, None


def _is_valid_lat(lat: Any) -> bool:
    return isinstance(lat, (int, float)) and not isinstance(lat, bool) and -90.0 <= lat <= 90.0


def _is_valid_lon(lon: Any) -> bool:
    return isinstance(lon, (int, float)) and not isinstance(lon, bool) and -180.0 <= lon <= 180.0


def _is_valid_intensity(intensity: Any) -> bool:
    return isinstance(intensity, (int, float)) and not isinstance(intensity, bool) and intensity >= 0


def normalize_record(
    raw_record: Dict[str, Any],
    programme_id: Optional[str],
    anomaly_log: AnomalyLog,
) -> Dict[str, Any]:
    """Transform one raw record into one SAGE Outcome Entity.

    `programme_id` lets a caller pass a consistent dummy programme
    UUID across a whole batch (representing "all these readings
    belong to the same monitoring programme"); if None, a fresh UUID
    is generated per record.

    All anomalies encountered are written to `anomaly_log` rather than
    raised or embedded in the returned record, per the chosen design
    (separate anomaly log, SAGE record stays schema-pure).
    """
    sage_id = str(uuid.uuid4())
    resolved_programme_id = programme_id or str(uuid.uuid4())

    observation = raw_record.get("observation") or {}
    metadata = raw_record.get("metadata") or {}

    if not isinstance(observation, dict):
        anomaly_log.record(
            sage_id=sage_id,
            field="observation",
            issue="observation_not_an_object",
            raw_value=observation,
            action_taken="treated_as_empty",
            severity="critical",
        )
        observation = {}

    if not isinstance(metadata, dict):
        anomaly_log.record(
            sage_id=sage_id,
            field="metadata",
            issue="metadata_not_an_object",
            raw_value=metadata,
            action_taken="treated_as_empty",
            severity="critical",
        )
        metadata = {}

    # --- Timestamp (Requirement 1: anomaly handling) -----------------
    raw_recorded_at = observation.get("recorded_at")
    parsed_dt, ts_error = _parse_iso8601(raw_recorded_at)

    timestamp_is_bad = ts_error is not None
    if timestamp_is_bad:
        anomaly_log.record(
            sage_id=sage_id,
            field="observation.recorded_at",
            issue=f"invalid_timestamp ({ts_error})",
            raw_value=raw_recorded_at,
            action_taken=f"confidence forced to {BAD_TIMESTAMP_CONFIDENCE}; "
                          f"measurement_date set to null",
            severity="critical",
        )
        measurement_date_str = None
    else:
        measurement_date_str = parsed_dt.isoformat().replace("+00:00", "Z")

    # --- Coordinates ---------------------------------------------------
    lat = observation.get("lat")
    lon = observation.get("lon")
    coords_valid = _is_valid_lat(lat) and _is_valid_lon(lon)
    if not coords_valid:
        anomaly_log.record(
            sage_id=sage_id,
            field="observation.lat/lon",
            issue="missing_or_out_of_range_coordinates",
            raw_value={"lat": lat, "lon": lon},
            action_taken="confidence deduction applied; coordinates passed through as-is",
            severity="minor",
        )

    # --- Intensity -----------------------------------------------------
    intensity = observation.get("intensity")
    intensity_valid = _is_valid_intensity(intensity)
    if not intensity_valid:
        anomaly_log.record(
            sage_id=sage_id,
            field="observation.intensity",
            issue="missing_or_negative_intensity",
            raw_value=intensity,
            action_taken="confidence deduction applied; value passed through as null",
            severity="minor",
        )

    # --- Geography (Requirement 2) -----------------------------------
    region_name = metadata.get("region_name")
    country_name = metadata.get("country_name")
    country_iso3 = geography.resolve_country_iso3(country_name)

    if not region_name:
        anomaly_log.record(
            sage_id=sage_id,
            field="metadata.region_name",
            issue="missing_region_name",
            raw_value=region_name,
            action_taken="confidence deduction applied",
            severity="minor",
        )

    if country_name and country_iso3 is None:
        anomaly_log.record(
            sage_id=sage_id,
            field="metadata.country_name",
            issue="unresolvable_country_name",
            raw_value=country_name,
            action_taken="country_iso3 set to null; confidence deduction applied",
            severity="minor",
        )
    elif not country_name:
        anomaly_log.record(
            sage_id=sage_id,
            field="metadata.country_name",
            issue="missing_country_name",
            raw_value=country_name,
            action_taken="country_iso3 set to null; confidence deduction applied",
            severity="minor",
        )

    # --- Confidence scoring ---------------------------------------------
    if timestamp_is_bad:
        confidence = BAD_TIMESTAMP_CONFIDENCE
    else:
        confidence = 1.0
        if not coords_valid:
            confidence -= 0.25
        if not intensity_valid:
            confidence -= 0.25
        if not (country_name and country_iso3):
            confidence -= 0.15
        if not region_name:
            confidence -= 0.05
        confidence = max(0.0, round(confidence, 4))

    # --- Assemble SAGE Outcome Entity -----------------------------------
    sage_record: Dict[str, Any] = {
        "sage_id": sage_id,
        "programme_id": resolved_programme_id,
        "metric_id": METRIC_ID,
        "metric_label": METRIC_LABEL,
        "value": intensity if intensity_valid else None,
        "unit": UNIT,
        "measurement_date": measurement_date_str,
        "confidence": confidence,
        "geography": {
            "region_name": region_name,
            "country_name": country_name,
            "country_iso3": country_iso3,
            "lat": lat if coords_valid else None,
            "lon": lon if coords_valid else None,
        },
    }

    return sage_record
