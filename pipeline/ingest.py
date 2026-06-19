"""
ingest.py

Part 1: Ingestion.

IMPORTANT CONTEXT (see README for full explanation):
The actual World Bank "Light Every Night" dataset is distributed as
raw Cloud-Optimized GeoTIFF rasters plus STAC JSON metadata files on a
public S3 bucket (s3://globalnightlight/). There is no REST API that
returns a flat record like the one given in this task's prompt
(lat/lon/intensity/recorded_at already extracted into a single JSON
object). That shape represents what a record would look like AFTER an
upstream extraction step has pulled a pixel/region value out of a
raster and paired it with the STAC timestamp and a reverse-geocoded
region/country name.

This module therefore supports two ingestion paths:

1. `load_local_record(path)` / `load_local_batch(path)`
   Reads the already-extracted JSON record(s) from disk. This is the
   path actually exercised in this prototype, using sample_input.json
   / sample_batch.json.

2. `fetch_remote_stac_metadata(url)`
   A real, working illustration of step 1 of the *actual* ingestion
   you'd do against the real dataset: fetching a STAC `.json` sidecar
   file from the public S3 bucket via HTTPS (no credentials needed,
   bucket is public-read). This does NOT return the same record shape
   as the prompt's sample - it returns genuine STAC metadata
   (timestamp, bounding box, etc.) for a real VIIRS aggregate. It is
   included to show where real network ingestion would plug in, and
   is clearly separated from the synthetic-record path used in Parts
   2 and 3.

All loading functions raise nothing to the caller on malformed input;
they return (record_or_None, error_or_None) tuples so the pipeline can
keep moving instead of crashing on one bad record.
"""

import json
from typing import Any, Dict, List, Optional, Tuple

import urllib.request
import urllib.error


def load_local_record(path: str) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Load a single raw JSON record from a local file path.

    Returns (record, None) on success, or (None, error_message) on
    failure. Never raises - file-not-found, permission errors, and
    JSON decode errors are all caught and reported back as data
    rather than exceptions, so a batch run doesn't die on one bad file.
    """
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw_text = f.read()
    except FileNotFoundError:
        return None, f"file_not_found: {path}"
    except OSError as e:
        return None, f"os_error reading {path}: {e}"

    try:
        record = json.loads(raw_text)
    except json.JSONDecodeError as e:
        return None, f"json_decode_error in {path}: {e}"

    if not isinstance(record, dict):
        return None, f"unexpected_top_level_type in {path}: expected object, got {type(record).__name__}"

    return record, None


def load_local_batch(path: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Load a JSON array of raw records from a local file path.

    Returns (records, errors). `records` contains only the entries
    that parsed as JSON objects; `errors` collects a message for every
    entry that did not, plus any top-level file/parse failure. This
    means a single malformed entry in a large batch does not block the
    rest of the batch from being processed.
    """
    records: List[Dict[str, Any]] = []
    errors: List[str] = []

    try:
        with open(path, "r", encoding="utf-8") as f:
            raw_text = f.read()
    except FileNotFoundError:
        return records, [f"file_not_found: {path}"]
    except OSError as e:
        return records, [f"os_error reading {path}: {e}"]

    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError as e:
        return records, [f"json_decode_error in {path}: {e}"]

    if not isinstance(parsed, list):
        return records, [f"unexpected_top_level_type in {path}: expected array, got {type(parsed).__name__}"]

    for i, entry in enumerate(parsed):
        if isinstance(entry, dict):
            records.append(entry)
        else:
            errors.append(f"batch_entry_{i}_not_an_object: got {type(entry).__name__}")

    return records, errors


def fetch_remote_stac_metadata(url: str, timeout_seconds: int = 10) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Fetch a real STAC metadata JSON sidecar file from the public
    Light Every Night S3 bucket (or any HTTPS URL).

    This is illustrative of real network ingestion against the actual
    dataset and is NOT used to produce the SAGE records in this
    prototype (the sample record's shape does not exist as a public
    endpoint - see module docstring). Network failures, timeouts, and
    non-200 responses are all caught and returned as an error string
    rather than raised, consistent with the "do not fail silently, but
    do not crash either" requirement.

    Example real URL (VIIRS STAC sidecar for May 2015, NPP satellite):
        https://globalnightlight.s3.amazonaws.com/<prefix>.rade9.co.json
    """
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "sage-pipeline-prototype/1.0"})
        with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
            if resp.status != 200:
                return None, f"http_status_{resp.status} fetching {url}"
            body = resp.read().decode("utf-8")
    except urllib.error.URLError as e:
        return None, f"network_error fetching {url}: {e}"
    except TimeoutError:
        return None, f"timeout fetching {url}"

    try:
        record = json.loads(body)
    except json.JSONDecodeError as e:
        return None, f"json_decode_error fetching {url}: {e}"

    return record, None
