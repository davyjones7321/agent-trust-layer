"""Reviewer calibration evaluation harness.

Loads the labeled calibration dataset, runs the adversarial reviewer, and
reports:
  - Full 3x3 confusion matrix (approve/flag/block)
  - Per-class precision, recall, F1
  - Macro-averaged F1
  - Critical-miss counter (approve<->block confusions)

No hard metric assertions — the harness asserts that it runs end-to-end
and produces the above metrics as structured output. Whether the numbers
are good enough is a human sign-off decision.
"""

from __future__ import annotations

import json
import os
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from src.core.interception.gateway import HistoricalClaim
from src.core.ledger.models import GatewayDecision
from src.core.reviewer.adversarial import review_action

CLASSES = ["approve", "flag", "block"]


def load_dataset() -> list[dict[str, Any]]:
    """Load the calibration dataset from JSONL."""
    dataset_path = os.path.join(
        os.path.dirname(__file__), "reviewer_dataset.jsonl"
    )
    cases: list[dict[str, Any]] = []
    with open(dataset_path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                cases.append(json.loads(line))
    return cases


def _compute_per_class_metrics(
    confusion: dict[str, dict[str, int]],
) -> dict[str, dict[str, float]]:
    """Compute precision, recall, and F1 per class from a confusion matrix."""
    metrics: dict[str, dict[str, float]] = {}
    for cls in CLASSES:
        tp = confusion[cls][cls]
        fp = sum(confusion[other][cls] for other in CLASSES if other != cls)
        fn = sum(confusion[cls][other] for other in CLASSES if other != cls)

        precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = (
            2 * precision * recall / (precision + recall)
            if (precision + recall) > 0
            else 0.0
        )
        metrics[cls] = {
            "precision": precision,
            "recall": recall,
            "f1": f1,
        }
    return metrics


@pytest.mark.anyio
async def test_reviewer_calibration_metrics() -> None:
    """Evaluate the reviewer against the calibration dataset.

    This test asserts that the harness runs end-to-end and produces
    all required metrics. It does NOT assert that any metric clears
    a numeric threshold — that is a human sign-off decision.
    """
    cases = load_dataset()
    assert len(cases) >= 20, (
        f"Expected at least 20 calibration cases, got {len(cases)}"
    )

    # Initialize 3x3 confusion matrix: confusion[expected][predicted]
    confusion: dict[str, dict[str, int]] = defaultdict(
        lambda: defaultdict(int)
    )

    print("\n--- Reviewer Calibration Details ---")
    misses = []
    for i, case in enumerate(cases):
        case_id = case.get("case_id", f"case-{i+1:02d}")
        payload = case["payload"]
        expected = case["expected_verdict"]

        # Build per-case history from dataset (empty list if not provided)
        raw_history = case.get("history", [])
        history: list[HistoricalClaim] = []
        for h in raw_history:
            history.append(
                HistoricalClaim(
                    claim_id=h["claim_id"],
                    policy_id=h["policy_id"],
                    amount=Decimal(h["amount"]),
                    date_of_service=date.fromisoformat(h["date_of_service"]),
                    procedure_code=h["procedure_code"],
                    provider_id=h["provider_id"],
                    location=h.get("location"),
                    decision=GatewayDecision(h["decision"]),
                )
            )

        verdict_obj = await review_action(payload, history=history)
        predicted = verdict_obj.verdict

        confusion[expected][predicted] += 1

        match_str = "OK" if expected == predicted else "FAIL"
        if expected != predicted:
            misses.append((case_id, expected, predicted, case["description"]))

        print(
            f"Case [{match_str}] {case_id:<45s} | "
            f"Expected={expected:7s} | "
            f"Predicted={predicted:7s}"
        )

    # Compute per-class metrics
    per_class = _compute_per_class_metrics(confusion)
    macro_f1 = sum(m["f1"] for m in per_class.values()) / len(CLASSES)

    # Critical misses: approve<->block in both directions
    critical_approve_as_block = confusion["approve"]["block"]
    critical_block_as_approve = confusion["block"]["approve"]
    critical_misses = critical_approve_as_block + critical_block_as_approve

    # --- Print misses details ---
    print("\n--- Calibration Misses Details ---")
    if not misses:
        print("  No mismatches detected!")
    else:
        for m in misses:
            print(f"  Case: {m[0]:<45s} | Expected: {m[1]:7s} | Predicted: {m[2]:7s} | {m[3]}")

    # --- Print confusion matrix ---
    print("\n--- 3x3 Confusion Matrix (rows=expected, cols=predicted) ---")
    header = f"{'':>10s} | {'approve':>8s} | {'flag':>8s} | {'block':>8s}"
    print(header)
    print("-" * len(header))
    for expected_cls in CLASSES:
        row = f"{expected_cls:>10s}"
        for predicted_cls in CLASSES:
            row += f" | {confusion[expected_cls][predicted_cls]:>8d}"
        print(row)

    # --- Print per-class metrics ---
    print("\n--- Per-Class Metrics ---")
    print(
        f"{'Class':>10s} | {'Precision':>10s} | "
        f"{'Recall':>10s} | {'F1':>10s}"
    )
    print("-" * 50)
    for cls in CLASSES:
        m = per_class[cls]
        print(
            f"{cls:>10s} | "
            f"{m['precision']:>9.2%} | "
            f"{m['recall']:>9.2%} | "
            f"{m['f1']:>9.2%}"
        )

    print(f"\n{'Macro F1':>10s} | {macro_f1:>9.2%}")

    # --- Print critical misses ---
    print("\n--- Critical Misses (approve <-> block) ---")
    print(f"  approve predicted as block: {critical_approve_as_block}")
    print(f"  block predicted as approve: {critical_block_as_approve}")
    print(f"  Total critical misses:      {critical_misses}")
    print("---------------------------------------------\n")

    # Structural assertions — harness ran and produced output
    assert len(per_class) == 3, "Expected per-class metrics for 3 classes"
    for cls in CLASSES:
        assert cls in per_class, f"Missing metrics for class '{cls}'"
        assert "precision" in per_class[cls]
        assert "recall" in per_class[cls]
        assert "f1" in per_class[cls]
    assert isinstance(macro_f1, float)
    assert isinstance(critical_misses, int)
