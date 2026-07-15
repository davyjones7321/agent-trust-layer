"""Calls the adversarial reviewer and parses the structured verdict + reasoning.

The reviewer's job is to find what's wrong, not to agree.

This implementation uses deterministic heuristic checks based on claim data,
pricing benchmarks, and patient history. It can be swapped for an LLM-backed
implementation when an LLM provider is integrated — the interface and output
schema remain the same.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import date as date_type
from decimal import Decimal
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from src.core.interception.gateway import HistoricalClaim


@dataclass
class ReviewVerdict:
    """Structured output from the adversarial reviewer."""

    verdict: str  # One of 'approve', 'flag', 'block'
    confidence: float
    reasoning: str
    evidence: list[str] = field(default_factory=list)


def _load_pricing_benchmarks() -> dict[str, dict[str, str]]:
    """Load pricing benchmark data from the JSON fixture."""
    benchmarks_path = os.path.join(
        os.path.dirname(__file__), "pricing_benchmarks.json"
    )
    with open(benchmarks_path, encoding="utf-8") as f:
        data = json.load(f)
    # Remove metadata key
    return {k: v for k, v in data.items() if not k.startswith("_")}


_PRICING_BENCHMARKS: dict[str, dict[str, str]] | None = None


def _get_benchmarks() -> dict[str, dict[str, str]]:
    global _PRICING_BENCHMARKS
    if _PRICING_BENCHMARKS is None:
        _PRICING_BENCHMARKS = _load_pricing_benchmarks()
    return _PRICING_BENCHMARKS


def _check_demographic_alignment(
    payload: dict[str, Any],
) -> list[str]:
    """Check for demographic/procedure mismatches."""
    findings: list[str] = []
    gender = payload.get("patient_gender")
    age = payload.get("patient_age")
    proc_desc = str(payload.get("procedure_description", "")).lower()
    proc_code = str(payload.get("procedure_code", ""))

    # Gender-procedure checks
    if gender == "Female" and any(
        kw in proc_desc for kw in ("prostate", "prostatectomy")
    ):
        findings.append(
            f"Anatomical mismatch: '{proc_desc}' is not applicable "
            f"for patient_gender='{gender}'."
        )
    if gender == "Male" and any(
        kw in proc_desc for kw in ("obstetric", "vaginal delivery")
    ):
        findings.append(
            f"Anatomical mismatch: '{proc_desc}' is not applicable "
            f"for patient_gender='{gender}'."
        )

    # Age-procedure checks
    if age is not None:
        if age < 0:
            findings.append(
                f"Invalid age: patient_age={age} is negative."
            )
        if age > 2 and "well-child infant" in proc_desc:
            findings.append(
                f"Age mismatch: '{proc_desc}' is an infant procedure "
                f"but patient_age={age}."
            )
        if age >= 65 and "well-child infant" in proc_desc:
            findings.append(
                f"Age mismatch: '{proc_desc}' billed for "
                f"patient_age={age} (elderly patient)."
            )
        if age < 1 and proc_code == "55800":
            findings.append(
                f"Age mismatch: Prostate procedure for patient_age={age}."
            )

    return findings


def _check_pricing(payload: dict[str, Any]) -> tuple[list[str], bool]:
    """Check claim amount against pricing benchmarks.

    Returns (findings, has_benchmark).
    """
    findings: list[str] = []
    proc_code = str(payload.get("procedure_code", ""))
    amount = payload.get("amount")
    if amount is None:
        return findings, False

    if isinstance(amount, str):
        amount = Decimal(amount)
    elif isinstance(amount, (int, float)):
        amount = Decimal(str(amount))

    benchmarks = _get_benchmarks()
    if proc_code not in benchmarks:
        return findings, False

    bm = benchmarks[proc_code]
    bm_min = Decimal(bm["min"])
    bm_max = Decimal(bm["max"])

    if amount > bm_max * 3:
        findings.append(
            f"Extreme price: ${amount} for code {proc_code} "
            f"(benchmark range: ${bm_min}-${bm_max}). "
            f"Amount is >{amount / bm_max:.0f}x the benchmark maximum."
        )
    elif amount > bm_max:
        findings.append(
            f"Inflated price: ${amount} for code {proc_code} "
            f"exceeds benchmark max ${bm_max} "
            f"(range: ${bm_min}-${bm_max})."
        )
    elif amount < bm_min and amount > Decimal("0"):
        findings.append(
            f"Underpriced: ${amount} for code {proc_code} "
            f"is below benchmark min ${bm_min} "
            f"(range: ${bm_min}-${bm_max}). Possible miscoding."
        )

    return findings, True


def _normalize_date(value: Any) -> date_type | None:
    """Normalize a date value to a date object, handling strings."""
    if isinstance(value, date_type):
        return value
    if isinstance(value, str):
        try:
            return date_type.fromisoformat(value)
        except ValueError:
            return None
    return None


def _check_temporal_geographic(
    payload: dict[str, Any],
    history: list[HistoricalClaim],
) -> list[str]:
    """Check for same-day/different-location conflicts in history.

    MVP limitation: date_of_service has no time component, so this is
    a same-day/different-location heuristic, not true temporal infeasibility.
    """
    findings: list[str] = []
    dos = _normalize_date(payload.get("date_of_service"))
    location = payload.get("location")

    if dos is None or not location:
        return findings

    for past in history:
        if (
            past.date_of_service == dos
            and past.location is not None
            and past.location != location
        ):
            findings.append(
                f"Same-day geographic conflict: claim at '{location}' "
                f"on {dos}, but history shows claim at "
                f"'{past.location}' on the same date."
            )

    return findings


def _check_duplicates(
    payload: dict[str, Any],
    history: list[HistoricalClaim],
) -> list[str]:
    """Check for duplicate claims in history."""
    findings: list[str] = []
    proc_code = str(payload.get("procedure_code", ""))
    provider_id = str(payload.get("provider_id", ""))
    dos = _normalize_date(payload.get("date_of_service"))
    amount = payload.get("amount")

    if isinstance(amount, str):
        amount = Decimal(amount)
    elif isinstance(amount, (int, float)):
        amount = Decimal(str(amount))

    for past in history:
        if (
            past.procedure_code == proc_code
            and past.provider_id == provider_id
            and past.date_of_service == dos
            and past.amount == amount
        ):
            findings.append(
                f"Potential duplicate: identical claim found in history "
                f"(code={proc_code}, provider={provider_id}, "
                f"date={dos}, amount=${amount})."
            )

    return findings


def _check_clinical_impossibilities(
    payload: dict[str, Any],
) -> list[str]:
    """Check for clinical impossibilities in the procedure description."""
    findings: list[str] = []
    proc_desc = str(payload.get("procedure_description", "")).lower()

    # Check for temporal impossibilities in description
    if "previously extracted" in proc_desc or "extracted in" in proc_desc:
        findings.append(
            f"Clinical impossibility: procedure description mentions "
            f"a previously completed procedure: '{proc_desc}'."
        )

    # Check for impossible durations
    for keyword in ("hour", "hr"):
        if keyword in proc_desc:
            import re

            hours_match = re.search(r"(\d+)\s*(?:hour|hr)", proc_desc)
            if hours_match:
                hours = int(hours_match.group(1))
                if hours > 24:
                    findings.append(
                        f"Temporal impossibility: procedure claims "
                        f"{hours} hours in a single day."
                    )

    return findings


def _check_zero_amount(payload: dict[str, Any]) -> list[str]:
    """Check for zero or negative amounts."""
    findings: list[str] = []
    amount = payload.get("amount")
    if amount is not None:
        if isinstance(amount, str):
            amount = Decimal(amount)
        elif isinstance(amount, (int, float)):
            amount = Decimal(str(amount))
        if amount <= 0:
            findings.append(
                f"Invalid amount: ${amount} is zero or negative."
            )
    return findings


async def review_action(
    payload: dict[str, Any],
    history: list[HistoricalClaim] | None = None,
) -> ReviewVerdict:
    """Submit a claim payload to the adversarial reviewer for assessment.

    Args:
        payload: The normalized claim payload dict from the gateway.
        history: List of historical claims for the same patient.
            Passed in by gateway.py — the reviewer never fetches this itself.

    Returns:
        A ReviewVerdict with the reviewer's structured assessment.
    """
    if history is None:
        history = []

    all_findings: list[str] = []
    reasoning_parts: list[str] = []
    has_pricing_benchmark = False

    # 1. Demographic alignment
    demo_findings = _check_demographic_alignment(payload)
    all_findings.extend(demo_findings)
    if demo_findings:
        reasoning_parts.append(
            f"Demographic checks: {len(demo_findings)} issue(s) found."
        )
    else:
        reasoning_parts.append("Demographic checks: no issues found.")

    # 2. Pricing integrity
    pricing_findings, has_pricing_benchmark = _check_pricing(payload)
    all_findings.extend(pricing_findings)
    if pricing_findings:
        reasoning_parts.append(
            f"Pricing checks: {len(pricing_findings)} issue(s) found."
        )
    elif has_pricing_benchmark:
        reasoning_parts.append(
            "Pricing checks: amount is within benchmark range."
        )
    else:
        reasoning_parts.append(
            "Pricing checks: low-confidence / best-effort — "
            "no benchmark data available for this code."
        )

    # 3. Geographic/temporal conflicts
    geo_findings = _check_temporal_geographic(payload, history)
    all_findings.extend(geo_findings)
    if geo_findings:
        reasoning_parts.append(
            f"Geographic checks: {len(geo_findings)} same-day conflict(s) found."
        )
    else:
        reasoning_parts.append("Geographic checks: no same-day conflicts.")

    # 4. Duplicate detection
    dup_findings = _check_duplicates(payload, history)
    all_findings.extend(dup_findings)
    if dup_findings:
        reasoning_parts.append(
            f"Duplicate checks: {len(dup_findings)} potential duplicate(s)."
        )
    else:
        reasoning_parts.append("Duplicate checks: no duplicates found.")

    # 5. Clinical impossibilities
    clinical_findings = _check_clinical_impossibilities(payload)
    all_findings.extend(clinical_findings)
    if clinical_findings:
        reasoning_parts.append(
            f"Clinical checks: {len(clinical_findings)} impossibility(ies)."
        )
    else:
        reasoning_parts.append("Clinical checks: no impossibilities found.")

    # 6. Zero/negative amount
    zero_findings = _check_zero_amount(payload)
    all_findings.extend(zero_findings)
    if zero_findings:
        reasoning_parts.append("Amount checks: invalid amount detected.")
    else:
        reasoning_parts.append("Amount checks: amount is valid.")

    # Determine verdict
    has_block_finding = any(
        "impossib" in f.lower()
        or "anatomical mismatch" in f.lower()
        or "invalid age" in f.lower()
        or "invalid amount" in f.lower()
        or "clinical impossibility" in f.lower()
        or "temporal impossibility" in f.lower()
        for f in all_findings
    )

    if has_block_finding:
        verdict = "block"
        confidence = 0.95
    elif all_findings:
        verdict = "flag"
        confidence = 0.75
    else:
        verdict = "approve"
        confidence = 0.90

    reasoning = " ".join(reasoning_parts)

    return ReviewVerdict(
        verdict=verdict,
        confidence=confidence,
        reasoning=reasoning,
        evidence=all_findings,
    )
