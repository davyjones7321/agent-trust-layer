"""Tests for the is_reviewer_ready gate.

Written test-first: every Phase 3 field gets an individual test case
confirming that a missing/None/empty value correctly returns (False, reason).
The all-fields-present case confirms (True, "").
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from src.core.interception.gateway import ClaimPayload, is_reviewer_ready


def _complete_claim() -> ClaimPayload:
    """Helper returning a fully-populated ClaimPayload."""
    return ClaimPayload(
        policy_id="POL-ACTIVE",
        amount=Decimal("150.00"),
        date_of_service=date(2026, 7, 10),
        patient_id="PAT-001",
        patient_gender="Male",
        patient_age=45,
        procedure_code="99213",
        procedure_description="Standard outpatient office visit",
        provider_id="PROV-101",
        location="New York, NY",
    )


def test_reviewer_ready_all_fields_present() -> None:
    """A fully populated claim should be reviewer-ready."""
    claim = _complete_claim()
    ready, reason = is_reviewer_ready(claim)
    assert ready is True
    assert reason == ""


def test_reviewer_not_ready_patient_id_empty() -> None:
    """Missing patient_id should fail the readiness check."""
    claim = _complete_claim()
    claim.patient_id = ""
    ready, reason = is_reviewer_ready(claim)
    assert ready is False
    assert "patient_id" in reason


def test_reviewer_not_ready_patient_gender_none() -> None:
    """None patient_gender should fail the readiness check."""
    claim = _complete_claim()
    claim.patient_gender = None
    ready, reason = is_reviewer_ready(claim)
    assert ready is False
    assert "patient_gender" in reason


def test_reviewer_not_ready_patient_age_none() -> None:
    """None patient_age should fail the readiness check."""
    claim = _complete_claim()
    claim.patient_age = None
    ready, reason = is_reviewer_ready(claim)
    assert ready is False
    assert "patient_age" in reason


def test_reviewer_not_ready_procedure_code_empty() -> None:
    """Empty procedure_code should fail the readiness check."""
    claim = _complete_claim()
    claim.procedure_code = ""
    ready, reason = is_reviewer_ready(claim)
    assert ready is False
    assert "procedure_code" in reason


def test_reviewer_not_ready_procedure_description_empty() -> None:
    """Empty procedure_description should fail the readiness check."""
    claim = _complete_claim()
    claim.procedure_description = ""
    ready, reason = is_reviewer_ready(claim)
    assert ready is False
    assert "procedure_description" in reason


def test_reviewer_not_ready_provider_id_empty() -> None:
    """Empty provider_id should fail the readiness check."""
    claim = _complete_claim()
    claim.provider_id = ""
    ready, reason = is_reviewer_ready(claim)
    assert ready is False
    assert "provider_id" in reason


def test_reviewer_ready_location_optional() -> None:
    """Location is optional — a claim without it should still be reviewer-ready."""
    claim = _complete_claim()
    claim.location = None
    ready, reason = is_reviewer_ready(claim)
    assert ready is True
    assert reason == ""


def test_reviewer_not_ready_default_constructed() -> None:
    """A default-constructed ClaimPayload (Phase 1 style) should NOT be ready."""
    claim = ClaimPayload(
        policy_id="POL-ACTIVE",
        amount=Decimal("150.00"),
        date_of_service=date(2026, 7, 10),
    )
    ready, _reason = is_reviewer_ready(claim)
    assert ready is False
