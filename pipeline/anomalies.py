"""
anomalies.py

Centralized anomaly logging for the pipeline.

Design decision (per task requirements): anomalies are recorded in a
SEPARATE log, not embedded as extra fields inside the SAGE Outcome
record. This keeps the SAGE record strictly schema-compliant (only the
fields defined in the SAGE Common Data Schema are present), while
still satisfying the "do not fail silently" requirement - every
anomaly is captured somewhere durable and inspectable.

Each anomaly entry captures enough context to debug or re-process the
record later:
    - sage_id:      the SAGE record this anomaly is attached to
    - field:        which input field triggered the anomaly
    - issue:        short machine-readable issue code
    - raw_value:    the original offending value (or None if absent)
    - action_taken: what the normalizer did in response
    - severity:     "critical" (forced confidence override) vs "minor"
                     (partial confidence deduction)
"""

from typing import Any, Dict, List, Optional


class AnomalyLog:
    """In-memory anomaly collector. Call `.dump()` to get a plain list
    of dicts suitable for json.dump, or use `.extend_from()` to merge
    logs when processing in batches."""

    def __init__(self) -> None:
        self._entries: List[Dict[str, Any]] = []

    def record(
        self,
        sage_id: str,
        field: str,
        issue: str,
        raw_value: Optional[Any],
        action_taken: str,
        severity: str = "minor",
    ) -> None:
        self._entries.append(
            {
                "sage_id": sage_id,
                "field": field,
                "issue": issue,
                "raw_value": raw_value,
                "action_taken": action_taken,
                "severity": severity,
            }
        )

    def has_anomalies(self) -> bool:
        return len(self._entries) > 0

    def dump(self) -> List[Dict[str, Any]]:
        return list(self._entries)

    def __len__(self) -> int:
        return len(self._entries)
