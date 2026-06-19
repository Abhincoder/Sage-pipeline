#!/usr/bin/env python3
"""
run_pipeline.py

CLI entrypoint that ties Part 1 (ingestion) and Part 2 (normalization)
together.

Usage:
    python run_pipeline.py                     # runs on sample_input.json
    python run_pipeline.py --input sample_batch.json --batch
    python run_pipeline.py --input sample_input.json --out-dir output

Outputs:
    output/outcomes.json       - list of normalized SAGE Outcome records
    output/anomaly_log.json    - list of anomaly entries (may be empty)

Exit behavior: this script never crashes on a single bad record. It
prints a summary at the end (records processed, anomalies found) so
problems are visible without digging through logs, satisfying the
"do not fail silently" requirement end-to-end.
"""

import argparse
import json
import os
import sys
import uuid

from pipeline.ingest import load_local_record, load_local_batch
from pipeline.normalizer import normalize_record
from pipeline.anomalies import AnomalyLog


def main() -> int:
    parser = argparse.ArgumentParser(description="SAGE Signal Normalizer pipeline")
    parser.add_argument(
        "--input",
        default="sample_input.json",
        help="Path to a raw record (single object) or batch (JSON array) file.",
    )
    parser.add_argument(
        "--batch",
        action="store_true",
        help="Treat --input as a JSON array of raw records instead of a single object.",
    )
    parser.add_argument(
        "--out-dir",
        default="output",
        help="Directory to write outcomes.json and anomaly_log.json into.",
    )
    args = parser.parse_args()

    anomaly_log = AnomalyLog()
    outcomes = []
    load_errors = []

    # A single dummy programme_id is shared across the whole run, to
    # simulate "these observations all belong to one monitoring
    # programme." In a real system this would come from a programme
    # registry lookup keyed off something in the raw record (e.g.
    # source + project), not be invented locally.
    programme_id = str(uuid.uuid4())

    if args.batch:
        raw_records, errs = load_local_batch(args.input)
        load_errors.extend(errs)
    else:
        record, err = load_local_record(args.input)
        raw_records = [record] if record is not None else []
        if err:
            load_errors.append(err)

    for err in load_errors:
        # File-level / parse-level failures get logged with a
        # placeholder sage_id since normalization never ran for them.
        anomaly_log.record(
            sage_id="N/A",
            field="ingestion",
            issue="load_error",
            raw_value=err,
            action_taken="record_skipped_entirely",
            severity="critical",
        )

    for raw_record in raw_records:
        outcome = normalize_record(raw_record, programme_id=programme_id, anomaly_log=anomaly_log)
        outcomes.append(outcome)

    os.makedirs(args.out_dir, exist_ok=True)
    outcomes_path = os.path.join(args.out_dir, "outcomes.json")
    anomaly_path = os.path.join(args.out_dir, "anomaly_log.json")

    with open(outcomes_path, "w", encoding="utf-8") as f:
        json.dump(outcomes, f, indent=2)

    with open(anomaly_path, "w", encoding="utf-8") as f:
        json.dump(anomaly_log.dump(), f, indent=2)

    print(f"Processed {len(raw_records)} raw record(s) -> {len(outcomes)} SAGE Outcome record(s).")
    print(f"Anomalies logged: {len(anomaly_log)}")
    print(f"  -> {outcomes_path}")
    print(f"  -> {anomaly_path}")

    if load_errors:
        print(f"WARNING: {len(load_errors)} record(s)/file(s) failed to load entirely. See anomaly log.", file=sys.stderr)

    return 0


if __name__ == "__main__":
    sys.exit(main())
