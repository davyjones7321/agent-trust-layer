"""Evaluates a proposed action against the active rule set.

Deterministic and auditable — this component never makes judgment calls.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, Protocol


class PolicyProtocol(Protocol):
    """Protocol defining the interface for a policy object."""

    @property
    def policy_id(self) -> str:
        ...

    @property
    def start_date(self) -> date:
        ...

    @property
    def end_date(self) -> date:
        ...

    @property
    def limit(self) -> Decimal:
        ...


@dataclass
class RuleResult:
    """The outcome of evaluating a single rule against an action."""

    rule_id: str
    passed: bool
    reason: str


@dataclass
class PolicyEvaluation:
    """Aggregated result of evaluating all applicable rules for an action."""

    action_id: str
    results: list[RuleResult] = field(default_factory=list)
    all_passed: bool = True


async def evaluate(
    action_id: str,
    claim: Any,  # ClaimPayload instance
    get_policy_cb: Callable[[str], Awaitable[PolicyProtocol | None]],
    current_date: date | None = None,
) -> PolicyEvaluation:
    """Evaluate a proposed claim action against the active rule set.

    Evaluation is exhaustive — all rules run even if some fail.

    Args:
        action_id: The ID of the action being evaluated.
        claim: The ClaimPayload containing claim details.
        get_policy_cb: Callback to look up policy details by ID.
        current_date: The system date to use for checks (defaults to UTC today).

    Returns:
        A PolicyEvaluation summarising all rule outcomes.
    """
    if current_date is None:
        current_date = datetime.now(UTC).date()

    results: list[RuleResult] = []

    # 1. policy_existence_check
    policy = await get_policy_cb(claim.policy_id)
    policy_exists = policy is not None
    results.append(
        RuleResult(
            rule_id="policy_existence_check",
            passed=policy_exists,
            reason="Policy exists" if policy_exists else "Policy not found",
        )
    )

    # 2. policy_limit_check
    if not policy_exists:
        results.append(
            RuleResult(
                rule_id="policy_limit_check",
                passed=False,
                reason="Skipped: Policy not found",
            )
        )
    else:
        assert policy is not None
        limit_passed = claim.amount <= policy.limit
        results.append(
            RuleResult(
                rule_id="policy_limit_check",
                passed=limit_passed,
                reason=(
                    f"Claim amount {claim.amount} is within policy limit {policy.limit}"
                    if limit_passed
                    else f"Claim amount {claim.amount} exceeds policy limit {policy.limit}"
                ),
            )
        )

    # 3. policy_active_date_check
    if not policy_exists:
        results.append(
            RuleResult(
                rule_id="policy_active_date_check",
                passed=False,
                reason="Skipped: Policy not found",
            )
        )
    else:
        assert policy is not None
        date_passed = policy.start_date <= claim.date_of_service <= policy.end_date
        results.append(
            RuleResult(
                rule_id="policy_active_date_check",
                passed=date_passed,
                reason=(
                    f"Date of service {claim.date_of_service} is within active range "
                    f"[{policy.start_date}, {policy.end_date}]"
                    if date_passed
                    else f"Date of service {claim.date_of_service} is outside active range "
                    f"[{policy.start_date}, {policy.end_date}]"
                ),
            )
        )

    # 4. future_date_check
    future_passed = claim.date_of_service <= current_date
    results.append(
        RuleResult(
            rule_id="future_date_check",
            passed=future_passed,
            reason=(
                f"Date of service {claim.date_of_service} is not in the future "
                f"(current date: {current_date})"
                if future_passed
                else f"Date of service {claim.date_of_service} is in the future "
                f"(current date: {current_date})"
            ),
        )
    )

    # 5. positive_amount_check
    positive_passed = claim.amount > Decimal("0.00")
    results.append(
        RuleResult(
            rule_id="positive_amount_check",
            passed=positive_passed,
            reason=(
                f"Claim amount {claim.amount} is positive"
                if positive_passed
                else f"Claim amount {claim.amount} must be greater than zero"
            ),
        )
    )

    all_passed = all(r.passed for r in results)
    return PolicyEvaluation(
        action_id=action_id,
        results=results,
        all_passed=all_passed,
    )
