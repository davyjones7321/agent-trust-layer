"""Unit tests for the deterministic rule engine. Table-driven, boundary-value focused."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from src.core.interception.gateway import ClaimPayload
from src.core.policy.engine import evaluate
from tests.integration.mock_systems.claims import MockPolicy

# Injected current date for test stability
TEST_CURRENT_DATE = date(2026, 7, 11)


async def mock_get_policy(policy_id: str) -> MockPolicy | None:
    """Mock policy lookup callback for unit tests."""
    if policy_id == "POL-ACTIVE":
        return MockPolicy(
            policy_id="POL-ACTIVE",
            start_date=date(2026, 1, 1),
            end_date=date(2026, 12, 31),
            limit=Decimal("10000.00"),
        )
    if policy_id == "POL-EXPIRED":
        return MockPolicy(
            policy_id="POL-EXPIRED",
            start_date=date(2025, 1, 1),
            end_date=date(2025, 12, 31),
            limit=Decimal("5000.00"),
        )
    return None


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("policy_id", "amount", "date_of_service", "expected_results"),
    [
        # Happy Path
        (
            "POL-ACTIVE",
            Decimal("150.00"),
            date(2026, 7, 10),
            {
                "policy_existence_check": True,
                "policy_limit_check": True,
                "policy_active_date_check": True,
                "future_date_check": True,
                "positive_amount_check": True,
            },
        ),
        # Limit boundary inclusive exactly at limit
        (
            "POL-ACTIVE",
            Decimal("10000.00"),
            date(2026, 7, 10),
            {
                "policy_existence_check": True,
                "policy_limit_check": True,
                "policy_active_date_check": True,
                "future_date_check": True,
                "positive_amount_check": True,
            },
        ),
        # Limit exceeded
        (
            "POL-ACTIVE",
            Decimal("10000.01"),
            date(2026, 7, 10),
            {
                "policy_existence_check": True,
                "policy_limit_check": False,
                "policy_active_date_check": True,
                "future_date_check": True,
                "positive_amount_check": True,
            },
        ),
        # Policy does not exist
        (
            "POL-UNKNOWN",
            Decimal("150.00"),
            date(2026, 7, 10),
            {
                "policy_existence_check": False,
                "policy_limit_check": False,  # Should report failed (cannot verify)
                "policy_active_date_check": False,  # Should report failed (cannot verify)
                "future_date_check": True,
                "positive_amount_check": True,
            },
        ),
        # Policy is expired (outside date of service range)
        (
            "POL-EXPIRED",
            Decimal("150.00"),
            date(2026, 7, 10),  # Active was 2025
            {
                "policy_existence_check": True,
                "policy_limit_check": True,  # $150 <= $5000 limit
                "policy_active_date_check": False,
                "future_date_check": True,
                "positive_amount_check": True,
            },
        ),
        # Date of service in the future
        (
            "POL-ACTIVE",
            Decimal("150.00"),
            date(2026, 7, 12),  # current test date is 2026-07-11
            {
                "policy_existence_check": True,
                "policy_limit_check": True,
                "policy_active_date_check": True,
                "future_date_check": False,
                "positive_amount_check": True,
            },
        ),
        # Non-positive amount (zero)
        (
            "POL-ACTIVE",
            Decimal("0.00"),
            date(2026, 7, 10),
            {
                "policy_existence_check": True,
                "policy_limit_check": True,
                "policy_active_date_check": True,
                "future_date_check": True,
                "positive_amount_check": False,
            },
        ),
        # Non-positive amount (negative)
        (
            "POL-ACTIVE",
            Decimal("-50.00"),
            date(2026, 7, 10),
            {
                "policy_existence_check": True,
                "policy_limit_check": True,
                "policy_active_date_check": True,
                "future_date_check": True,
                "positive_amount_check": False,
            },
        ),
    ],
)
async def test_policy_engine_rules(
    policy_id: str,
    amount: Decimal,
    date_of_service: date,
    expected_results: dict[str, bool],
) -> None:
    """Verify individual rules return correct pass/fail status in parametric test table."""
    claim = ClaimPayload(
        policy_id=policy_id,
        amount=amount,
        date_of_service=date_of_service,
    )
    evaluation = await evaluate(
        action_id="act-test",
        claim=claim,
        get_policy_cb=mock_get_policy,
        current_date=TEST_CURRENT_DATE,
    )

    results_map = {r.rule_id: r.passed for r in evaluation.results}
    assert results_map == expected_results
    assert evaluation.all_passed == all(expected_results.values())


# Hypothesis property test for the limit check boundary
@pytest.mark.anyio
@given(
    amount=st.decimals(
        min_value=Decimal("0.01"),
        max_value=Decimal("20000.00"),
        places=2,
        allow_nan=False,
        allow_infinity=False,
    )
)
@example(amount=Decimal("10000.00"))  # Pinned exactly at limit
@example(amount=Decimal("9999.99"))   # Pinned one cent below
@example(amount=Decimal("10000.01"))  # Pinned one cent above
async def test_policy_limit_boundary_property(amount: Decimal) -> None:
    """Hypothesis-based property test to verify inclusive policy limit boundary enforcement."""
    claim = ClaimPayload(
        policy_id="POL-ACTIVE",
        amount=amount,
        date_of_service=date(2026, 7, 10),
    )
    evaluation = await evaluate(
        action_id="act-test-hyp",
        claim=claim,
        get_policy_cb=mock_get_policy,
        current_date=TEST_CURRENT_DATE,
    )

    limit_rule = next(r for r in evaluation.results if r.rule_id == "policy_limit_check")

    # In the mock, POL-ACTIVE has a limit of Decimal("10000.00")
    limit = Decimal("10000.00")
    expected_passed = amount <= limit

    assert limit_rule.passed == expected_passed
