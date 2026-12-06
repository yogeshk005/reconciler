#!/usr/bin/env python3
"""Evaluate matches.csv against the labeled A-record sample."""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path


def read_rows(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def evaluate(key_path: str, matches_path: str) -> dict[str, float | int]:
    key = read_rows(key_path)
    if not key or not {"a_record_id", "b_record_id"}.issubset(key[0]):
        raise ValueError("sample key must have a_record_id and b_record_id columns")

    sampled_a = {row["a_record_id"].strip() for row in key if row.get("a_record_id", "").strip()}
    truth = {
        (row["a_record_id"].strip(), row["b_record_id"].strip())
        for row in key
        if row.get("a_record_id", "").strip() and row.get("b_record_id", "").strip()
    }
    if not sampled_a:
        raise ValueError("sample key contains no A-record IDs")

    predictions: set[tuple[str, str]] = set()
    with open(matches_path, newline="", encoding="utf-8-sig") as f:
        for line_number, row in enumerate(csv.reader(f), start=1):
            if not row or (len(row) == 1 and not row[0].strip()):
                continue
            if len(row) != 2:
                raise ValueError(f"matches line {line_number}: expected exactly two columns")
            pair = row[0].strip(), row[1].strip()
            if pair[0] == "a_record_id" and pair[1] == "b_record_id":
                raise ValueError("matches.csv must not contain a header")
            if pair in predictions:
                raise ValueError(f"matches line {line_number}: duplicate pair {pair[0]},{pair[1]}")
            predictions.add(pair)

    sample_predictions = {pair for pair in predictions if pair[0] in sampled_a}
    true_positives = len(sample_predictions & truth)
    false_positives = len(sample_predictions - truth)
    false_negatives = len(truth - sample_predictions)
    precision = true_positives / (true_positives + false_positives) if true_positives + false_positives else 0.0
    recall = true_positives / (true_positives + false_negatives) if true_positives + false_negatives else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "sampled_a_records": len(sampled_a),
        "expected_pairs": len(truth),
        "predicted_pairs_for_sampled_a": len(sample_predictions),
        "true_positives": true_positives,
        "false_positives": false_positives,
        "false_negatives": false_negatives,
        "precision": precision,
        "recall": recall,
        "f1": f1,
    }


def main() -> int:
    if len(sys.argv) not in (3, 4):
        raise SystemExit("Usage: python3 evaluate.py sample_key.csv matches.csv [claims.json]")
    try:
        result = evaluate(sys.argv[1], sys.argv[2])
    except (OSError, ValueError, csv.Error) as exc:
        raise SystemExit(f"evaluate: {exc}") from exc

    print(f"Sampled A records: {result['sampled_a_records']:,}")
    print(f"Expected positive pairs: {result['expected_pairs']:,}")
    print(f"Predictions on sampled A records: {result['predicted_pairs_for_sampled_a']:,}")
    print(f"TP={result['true_positives']:,}  FP={result['false_positives']:,}  FN={result['false_negatives']:,}")
    print(f"Precision={result['precision']:.4f}  Recall={result['recall']:.4f}  F1={result['f1']:.4f}")
    print("Only sampled A IDs are scored. Blank B IDs in the key mean no labeled positive pair.")

    if len(sys.argv) == 4:
        claims = {
            "expected_precision": round(float(result["precision"]), 4),
            "expected_recall": round(float(result["recall"]), 4),
            "expected_f1": round(float(result["f1"]), 4),
            "how_you_measured": (
                f"Evaluated only the {result['sampled_a_records']} A IDs in sample_key.csv; "
                f"{result['expected_pairs']} nonblank labeled pairs gave "
                f"TP={result['true_positives']}, FP={result['false_positives']}, "
                f"FN={result['false_negatives']}. This sample estimate is not an "
                "independent hidden-test result."
            ),
        }
        Path(sys.argv[3]).write_text(json.dumps(claims, indent=2) + "\n", encoding="utf-8")
        print(f"Updated {sys.argv[3]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
