"""The single entry point every agent action must call.

No action reaches a system-of-record adapter except through this gateway.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from src.core.interception.adapters.base import BaseAdapter

from src.core.ledger.models import AuditRecord, GatewayDecision
from src.core.ledger.store import append_record
from src.core.policy.engine import PolicyProtocol, evaluate
from src.core.policy.rules.history_rules import HISTORY_LOOKBACK_DAYS

# Placeholder — "Male"/"Female" binary is a simplification for this development
# phase. Real claims data may include "Other", "Unknown", or "Decline to state".
# Must be confirmed against a real schema before production use.
PatientGender = Literal["Male", "Female"]


@dataclass
class ClaimPayload:
    """Typed schema for the claim payload itself."""

    # Phase 1 fields (required, no defaults)
    policy_id: str
    amount: Decimal
    date_of_service: date
    # Phase 3 fields (defaulted for backward compatibility)
    patient_id: str = ""
    patient_gender: PatientGender | None = None
    patient_age: int | None = None
    procedure_code: str = ""
    procedure_description: str = ""
    provider_id: str = ""
    location: str | None = None


@dataclass
class HistoricalClaim:
    """Typed representation of a past claim for history-based review."""

    claim_id: str
    policy_id: str
    amount: Decimal
    date_of_service: date
    procedure_code: str
    provider_id: str
    location: str | None
    decision: GatewayDecision


@dataclass
class AgentAction:
    """Represents a single action submitted by an agent for trust verification."""

    action_id: str
    agent_id: str
    action_type: str
    payload: dict[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(
        default_factory=lambda: datetime.now(UTC).replace(tzinfo=None)
    )


def parse_claim_payload(payload: dict[str, Any]) -> ClaimPayload:
    """Validate and parse a raw dictionary into a ClaimPayload.

    Args:
        payload: The raw dictionary containing claim information.

    Returns:
        A validated ClaimPayload instance.

    Raises:
        ValueError: If any fields are missing, have wrong types, or are malformed.
    """
    # --- Phase 1 required fields ---
    for required_field in ("policy_id", "amount", "date_of_service"):
        if required_field not in payload:
            raise ValueError(f"Missing required field: '{required_field}'")

    policy_id = payload["policy_id"]
    if not isinstance(policy_id, str):
        raise ValueError("Field 'policy_id' must be a string")

    amount_val = payload["amount"]
    if isinstance(amount_val, float):
        raise ValueError("Floating point amount is not permitted. Use string, integer or Decimal.")
    try:
        if isinstance(amount_val, (int, str)):
            amount = Decimal(amount_val)
        elif isinstance(amount_val, Decimal):
            amount = amount_val
        else:
            raise ValueError()
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError(
            "Field 'amount' must be a valid integer, decimal, or numeric string"
        ) from None

    dos_val = payload["date_of_service"]
    if isinstance(dos_val, date) and not isinstance(dos_val, datetime):
        date_of_service = dos_val
    elif isinstance(dos_val, str):
        try:
            date_of_service = date.fromisoformat(dos_val)
        except ValueError as e:
            raise ValueError("Field 'date_of_service' must be in YYYY-MM-DD format") from e
    else:
        raise ValueError("Field 'date_of_service' must be a YYYY-MM-DD date string or date object")

    # --- Phase 3 optional fields (validated when present) ---
    patient_id: str = ""
    if "patient_id" in payload:
        patient_id = payload["patient_id"]
        if not isinstance(patient_id, str) or not patient_id.strip():
            raise ValueError("Field 'patient_id' must be a non-empty string")

    patient_gender: PatientGender | None = None
    if "patient_gender" in payload:
        pg = payload["patient_gender"]
        if pg not in ("Male", "Female"):
            raise ValueError(
                "Field 'patient_gender' must be 'Male' or 'Female'"
            )
        patient_gender = pg

    patient_age: int | None = None
    if "patient_age" in payload:
        pa = payload["patient_age"]
        if not isinstance(pa, int) or pa < 0:
            raise ValueError(
                "Field 'patient_age' must be a non-negative integer"
            )
        patient_age = pa

    procedure_code: str = ""
    if "procedure_code" in payload:
        procedure_code = payload["procedure_code"]
        if not isinstance(procedure_code, str) or not procedure_code.strip():
            raise ValueError("Field 'procedure_code' must be a non-empty string")

    procedure_description: str = ""
    if "procedure_description" in payload:
        procedure_description = payload["procedure_description"]
        if not isinstance(procedure_description, str) or not procedure_description.strip():
            raise ValueError("Field 'procedure_description' must be a non-empty string")

    provider_id: str = ""
    if "provider_id" in payload:
        provider_id = payload["provider_id"]
        if not isinstance(provider_id, str) or not provider_id.strip():
            raise ValueError("Field 'provider_id' must be a non-empty string")

    location: str | None = None
    if "location" in payload:
        loc = payload["location"]
        if not isinstance(loc, str) or not loc.strip():
            raise ValueError("Field 'location' must be a non-empty string")
        location = loc

    return ClaimPayload(
        policy_id=policy_id,
        amount=amount,
        date_of_service=date_of_service,
        patient_id=patient_id,
        patient_gender=patient_gender,
        patient_age=patient_age,
        procedure_code=procedure_code,
        procedure_description=procedure_description,
        provider_id=provider_id,
        location=location,
    )


def is_reviewer_ready(claim: ClaimPayload) -> tuple[bool, str]:
    """Check whether a ClaimPayload has sufficient data for adversarial review.

    Returns (True, "") if ready, or (False, reason) if not.

    This is NOT validation — parse_claim_payload handles that.
    This is a completeness check for reviewer-specific fields that must all
    be populated before the LLM reviewer can produce meaningful output.
    Without this gate, old-style 3-field payloads (or payloads constructed
    directly via ClaimPayload() bypassing parse_claim_payload) would carry
    None/empty sentinels into the reviewer and produce confident-looking
    structured verdicts based on fabricated placeholder data.
    """
    if not claim.patient_id:
        return False, "patient_id is missing"
    if claim.patient_gender is None:
        return False, "patient_gender is missing"
    if claim.patient_age is None:
        return False, "patient_age is missing"
    if not claim.procedure_code:
        return False, "procedure_code is missing"
    if not claim.procedure_description:
        return False, "procedure_description is missing"
    if not claim.provider_id:
        return False, "provider_id is missing"
    return True, ""


async def process_action(
    action: AgentAction,
    get_policy_cb: Callable[[str], Awaitable[PolicyProtocol | None]],
    adapter: BaseAdapter | None = None,
    current_date: date | None = None,
    get_history_cb: (
        Callable[[str, int], Awaitable[list[HistoricalClaim]]] | None
    ) = None,
) -> dict[str, Any]:
    """Process an incoming agent action through the trust verification pipeline.

    Args:
        action: The agent action to evaluate.
        get_policy_cb: Callback to look up policy details.
        adapter: The adapter to execute the action on if approved.
        current_date: The system date to use for rules (defaults to UTC today).
        get_history_cb: Callback to look up patient claim history.
            The gateway calls this — never the reviewer directly.

    Returns:
        A dict containing the processing result (status, evaluation, and execution).
    """
    async def _log_audit(
        decision: GatewayDecision,
        original_payload: dict[str, Any],
        rules_fired: list[dict[str, Any]] | None = None,
        reviewer_verdict: dict[str, Any] | None = None,
        confidence_score: float = 0.0,
    ) -> None:
        record = AuditRecord(
            record_id=str(uuid.uuid4()),
            action_id=action.action_id,
            timestamp=datetime.now(UTC),
            original_payload=original_payload,
            decision=decision,
            rules_fired=rules_fired or [],
            reviewer_verdict=reviewer_verdict,
            confidence_score=confidence_score,
        )
        await append_record(record)

    if action.action_type != "submit_claim":
        await _log_audit(GatewayDecision.INVALID_ACTION_TYPE, action.payload)
        return {
            "status": "blocked",
            "verdict": "INVALID_ACTION_TYPE",
            "reason": f"Unsupported action type: '{action.action_type}'",
        }

    try:
        claim_payload = parse_claim_payload(action.payload)
    except ValueError as e:
        await _log_audit(GatewayDecision.INVALID_PAYLOAD, action.payload)
        return {
            "status": "blocked",
            "verdict": "INVALID_PAYLOAD",
            "reason": str(e),
        }

    # Normalize action.payload to parsed typed values
    payload_for_audit: dict[str, Any] = {
        "policy_id": claim_payload.policy_id,
        "amount": claim_payload.amount,
        "date_of_service": claim_payload.date_of_service,
        "patient_id": claim_payload.patient_id,
        "patient_gender": claim_payload.patient_gender,
        "patient_age": claim_payload.patient_age,
        "procedure_code": claim_payload.procedure_code,
        "procedure_description": claim_payload.procedure_description,
        "provider_id": claim_payload.provider_id,
        "location": claim_payload.location,
        "_lookback_days_applied": HISTORY_LOOKBACK_DAYS,
    }
    action.payload = payload_for_audit

    evaluation = await evaluate(
        action_id=action.action_id,
        claim=claim_payload,
        get_policy_cb=get_policy_cb,
        current_date=current_date,
    )

    rules_fired_list = [
        {
            "rule_id": r.rule_id,
            "passed": r.passed,
            "reason": r.reason,
        }
        for r in evaluation.results
    ]

    if not evaluation.all_passed:
        await _log_audit(
            GatewayDecision.POLICY_VIOLATION, action.payload, rules_fired_list
        )
        return {
            "status": "blocked",
            "verdict": "POLICY_VIOLATION",
            "evaluation": evaluation,
        }

    # --- Phase 3: Reviewer-readiness gate and adversarial review ---
    ready, reason = is_reviewer_ready(claim_payload)
    if not ready:
        await _log_audit(
            GatewayDecision.INCOMPLETE_PAYLOAD,
            action.payload,
            rules_fired_list,
        )
        return {
            "status": "escalated",
            "verdict": "INCOMPLETE_PAYLOAD",
            "reason": (
                f"Claim passed policy checks but lacks reviewer fields: "
                f"{reason}. Queued for human review."
            ),
            "evaluation": evaluation,
        }

    # Fetch history context — gateway calls this, never the reviewer
    history: list[HistoricalClaim] = []
    if get_history_cb is not None:
        try:
            history = await get_history_cb(
                claim_payload.patient_id, HISTORY_LOOKBACK_DAYS
            )
        except Exception as exc:
            await _log_audit(
                GatewayDecision.HISTORY_UNAVAILABLE,
                action.payload,
                rules_fired_list,
            )
            return {
                "status": "escalated",
                "verdict": "HISTORY_UNAVAILABLE",
                "reason": (
                    f"History lookup failed: {exc}. "
                    "Claim queued for human review."
                ),
                "evaluation": evaluation,
            }

    # Run adversarial review
    from src.core.reviewer.adversarial import review_action

    reviewer_result = await review_action(action.payload, history)
    reviewer_dict = {
        "verdict": reviewer_result.verdict,
        "confidence": reviewer_result.confidence,
        "reasoning": reviewer_result.reasoning,
        "evidence": reviewer_result.evidence,
    }

    execution_result = None
    if adapter is not None:
        from src.core.interception.token import GatewayToken

        token = GatewayToken()
        execution_result = await adapter.execute(action, token)

    await _log_audit(
        GatewayDecision.AUTO_APPROVED,
        action.payload,
        rules_fired_list,
        reviewer_verdict=reviewer_dict,
        confidence_score=reviewer_result.confidence,
    )
    return {
        "status": "approved",
        "verdict": "AUTO_APPROVED",
        "evaluation": evaluation,
        "reviewer": reviewer_dict,
        "execution_result": execution_result,
    }
