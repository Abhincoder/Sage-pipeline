"""
test_normalizer.py

Lightweight unit tests for the Signal Normalizer. Uses plain asserts
and unittest so no extra test framework needs to be installed.

Run with:
    python -m unittest tests/test_normalizer.py -v
or:
    python -m pytest tests/  (if pytest is available)
"""

import sys
import os
import unittest

# Allow running this file directly (python tests/test_normalizer.py)
# as well as via `python -m unittest`.
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from pipeline.normalizer import normalize_record
from pipeline.anomalies import AnomalyLog
from pipeline.geography import resolve_country_iso3


class TestGeographyResolution(unittest.TestCase):
    def test_timor_leste_resolves_to_tls(self):
        self.assertEqual(resolve_country_iso3("Timor-Leste"), "TLS")

    def test_case_insensitive_match(self):
        self.assertEqual(resolve_country_iso3("timor-leste"), "TLS")

    def test_unknown_country_returns_none(self):
        self.assertIsNone(resolve_country_iso3("Atlantis"))

    def test_missing_country_returns_none(self):
        self.assertIsNone(resolve_country_iso3(None))
        self.assertIsNone(resolve_country_iso3(""))


class TestNormalizer(unittest.TestCase):
    def _base_record(self):
        return {
            "source": "VIIRS_DMSP_WB",
            "observation": {
                "lat": -8.5586,
                "lon": 125.5736,
                "intensity": 42.8,
                "recorded_at": "2026-05-25T12:00:00Z",
            },
            "metadata": {
                "region_name": "Dili",
                "country_name": "Timor-Leste",
            },
        }

    def test_clean_record_gets_full_confidence(self):
        log = AnomalyLog()
        result = normalize_record(self._base_record(), programme_id="prog-1", anomaly_log=log)

        self.assertEqual(result["metric_id"], "PD5730")
        self.assertEqual(result["metric_label"], "Nighttime Light Intensity")
        self.assertEqual(result["unit"], "intensity_units")
        self.assertEqual(result["value"], 42.8)
        self.assertEqual(result["measurement_date"], "2026-05-25T12:00:00Z")
        self.assertEqual(result["confidence"], 1.0)
        self.assertEqual(result["geography"]["country_iso3"], "TLS")
        self.assertFalse(log.has_anomalies())

    def test_malformed_timestamp_forces_confidence_0_2(self):
        record = self._base_record()
        record["observation"]["recorded_at"] = "not-a-real-date"
        log = AnomalyLog()

        result = normalize_record(record, programme_id="prog-1", anomaly_log=log)

        self.assertEqual(result["confidence"], 0.2)
        self.assertIsNone(result["measurement_date"])
        # Record must still be processed, not dropped.
        self.assertEqual(result["value"], 42.8)
        self.assertTrue(log.has_anomalies())

    def test_missing_timestamp_forces_confidence_0_2(self):
        record = self._base_record()
        del record["observation"]["recorded_at"]
        log = AnomalyLog()

        result = normalize_record(record, programme_id="prog-1", anomaly_log=log)

        self.assertEqual(result["confidence"], 0.2)
        self.assertIsNone(result["measurement_date"])

    def test_unresolvable_country_deducts_but_does_not_override(self):
        record = self._base_record()
        record["metadata"]["country_name"] = "Atlantis"
        log = AnomalyLog()

        result = normalize_record(record, programme_id="prog-1", anomaly_log=log)

        self.assertAlmostEqual(result["confidence"], 0.85)
        self.assertIsNone(result["geography"]["country_iso3"])

    def test_out_of_range_latitude_deducts_confidence(self):
        record = self._base_record()
        record["observation"]["lat"] = 999
        log = AnomalyLog()

        result = normalize_record(record, programme_id="prog-1", anomaly_log=log)

        self.assertAlmostEqual(result["confidence"], 0.75)
        self.assertIsNone(result["geography"]["lat"])

    def test_missing_intensity_deducts_confidence_and_nulls_value(self):
        record = self._base_record()
        del record["observation"]["intensity"]
        log = AnomalyLog()

        result = normalize_record(record, programme_id="prog-1", anomaly_log=log)

        self.assertAlmostEqual(result["confidence"], 0.75)
        self.assertIsNone(result["value"])

    def test_sage_id_is_a_valid_uuid(self):
        import uuid as uuid_module
        log = AnomalyLog()
        result = normalize_record(self._base_record(), programme_id="prog-1", anomaly_log=log)
        # Will raise ValueError if not a valid UUID string.
        uuid_module.UUID(result["sage_id"])


if __name__ == "__main__":
    unittest.main()
