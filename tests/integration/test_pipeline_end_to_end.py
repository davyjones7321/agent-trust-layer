"""End-to-end pipeline tests against mock systems of record.

Tests the full flow: intercept → rule check → (optional adapter execution).
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from datetime import date
from decimal import Decimal
from typing import Any

import asyncpg  # type: ignore[import-untyped]
import pytest

from src.core.interception.adapters.claims_system import ClaimsSystemAdapter
from src.core.interception.gateway import AgentAction, process_action
from src.core.ledger.store import DATABASE_URL, get_pool, truncate_ledger, verify_chain, close_pool
from tests.integration.mock_systems.claims import MockClaimsSystem

# Current date injected for test stability
TEST_CURRENT_DATE = date(2026, 7, 11)


async def is_postgres_available() -> bool:
    """Helper to check if real Postgres is running."""

    try:
        conn = await asyncpg.connect(DATABASE_URL, timeout=1.0)
        await conn.close()
        return True
    except (TimeoutError, OSError):
        # Skip only if Docker/DB is actually offline (Connection refused / timed out)
        return False


@pytest.fixture(autouse=True)
async def clean_ledger_and_assert() -> AsyncGenerator[None, None]:
    """Ensure a clean ledger database before each test and verify integrity after."""
    if not await is_postgres_available():
        pytest.skip("Postgres is not running. Start Docker Desktop and run docker-compose up.")
    await truncate_ledger()
    yield
    pool = await get_pool()
    async with pool.acquire() as conn:
        count = await conn.fetchval("SELECT COUNT(*) FROM audit_records")
        assert count > 0, "No audit record was written during the E2E test execution"
    assert await verify_chain() is True
    await close_pool()


@pytest.fixture
def mock_backend() -> MockClaimsSystem:
    """Fixture providing a mock claims system database."""
    return MockClaimsSystem()


@pytest.fixture
def claims_adapter(mock_backend: MockClaimsSystem) -> ClaimsSystemAdapter:
    """Fixture providing an adapter connected to the mock claims system."""
    return ClaimsSystemAdapter(claims_system=mock_backend)


@pytest.mark.anyio
async def test_e2e_success_path(
    mock_backend: MockClaimsSystem, claims_adapter: ClaimsSystemAdapter
) -> None:
    """Test successful E2E claim interception and auto-approval execution."""
    action = AgentAction(
        action_id="act-001",
        agent_id="agent-claims-bot",
        action_type="submit_claim",
        payload={
            "policy_id": "POL-ACTIVE",
            "amount": "150.00",
            "date_of_service": "2026-07-10",
            "patient_id": "PAT-001",
            "patient_gender": "Male",
            "patient_age": 45,
            "procedure_code": "99213",
            "procedure_description": "Standard outpatient office visit",
            "provider_id": "PROV-101",
        },
    )

    result = await process_action(
        action=action,
        get_policy_cb=mock_backend.get_policy,
        adapter=claims_adapter,
        current_date=TEST_CURRENT_DATE,
    )

    assert result["status"] == "approved"
    assert result["verdict"] == "AUTO_APPROVED"
    assert result["evaluation"].all_passed is True

    # Assert mock system executed the action
    assert len(mock_backend.processed_claims) == 1
    assert mock_backend.processed_claims[0]["policy_id"] == "POL-ACTIVE"
    assert mock_backend.processed_claims[0]["amount"] == Decimal("150.00")
    assert mock_backend.processed_claims[0]["date_of_service"] == date(2026, 7, 10)

    # Check adapter returned the correct success payload
    assert result["execution_result"]["status"] == "success"


@pytest.mark.anyio
async def test_e2e_blocked_limit_exceeded(
    mock_backend: MockClaimsSystem, claims_adapter: ClaimsSystemAdapter
) -> None:
    """Test E2E interception correctly blocks a claim exceeding policy limit."""
    action = AgentAction(
        action_id="act-002",
        agent_id="agent-claims-bot",
        action_type="submit_claim",
        payload={
            "policy_id": "POL-ACTIVE",
            "amount": "10000.01",  # POL-ACTIVE limit is 10000.00
            "date_of_service": "2026-07-10",
        },
    )

    result = await process_action(
        action=action,
        get_policy_cb=mock_backend.get_policy,
        adapter=claims_adapter,
        current_date=TEST_CURRENT_DATE,
    )

    assert result["status"] == "blocked"
    assert result["verdict"] == "POLICY_VIOLATION"
    assert result["evaluation"].all_passed is False

    limit_rule = next(
        r for r in result["evaluation"].results if r.rule_id == "policy_limit_check"
    )
    assert limit_rule.passed is False

    # Assert adapter was NEVER called
    assert len(mock_backend.processed_claims) == 0


@pytest.mark.anyio
async def test_e2e_blocked_expired_policy(
    mock_backend: MockClaimsSystem, claims_adapter: ClaimsSystemAdapter
) -> None:
    """Test E2E interception blocks a claim with date of service outside policy dates."""
    action = AgentAction(
        action_id="act-003",
        agent_id="agent-claims-bot",
        action_type="submit_claim",
        payload={
            "policy_id": "POL-EXPIRED",  # Active in 2025
            "amount": "150.00",
            "date_of_service": "2026-07-10",
        },
    )

    result = await process_action(
        action=action,
        get_policy_cb=mock_backend.get_policy,
        adapter=claims_adapter,
        current_date=TEST_CURRENT_DATE,
    )

    assert result["status"] == "blocked"
    assert result["verdict"] == "POLICY_VIOLATION"
    assert result["evaluation"].all_passed is False

    date_rule = next(
        r for r in result["evaluation"].results if r.rule_id == "policy_active_date_check"
    )
    assert date_rule.passed is False
    assert len(mock_backend.processed_claims) == 0


@pytest.mark.anyio
async def test_e2e_blocked_nonexistent_policy(
    mock_backend: MockClaimsSystem, claims_adapter: ClaimsSystemAdapter
) -> None:
    """Test E2E interception blocks a claim referencing a policy that does not exist."""
    action = AgentAction(
        action_id="act-004",
        agent_id="agent-claims-bot",
        action_type="submit_claim",
        payload={
            "policy_id": "POL-UNKNOWN",
            "amount": "150.00",
            "date_of_service": "2026-07-10",
        },
    )

    result = await process_action(
        action=action,
        get_policy_cb=mock_backend.get_policy,
        adapter=claims_adapter,
        current_date=TEST_CURRENT_DATE,
    )

    assert result["status"] == "blocked"
    assert result["verdict"] == "POLICY_VIOLATION"
    assert result["evaluation"].all_passed is False

    exist_rule = next(
        r for r in result["evaluation"].results if r.rule_id == "policy_existence_check"
    )
    assert exist_rule.passed is False
    assert exist_rule.reason == "Policy not found"

    # Verify limit check reports policy not found reason
    limit_rule = next(
        r for r in result["evaluation"].results if r.rule_id == "policy_limit_check"
    )
    assert limit_rule.passed is False
    assert limit_rule.reason == "Skipped: Policy not found"

    assert len(mock_backend.processed_claims) == 0


@pytest.mark.anyio
async def test_e2e_blocked_future_date(
    mock_backend: MockClaimsSystem, claims_adapter: ClaimsSystemAdapter
) -> None:
    """Test E2E interception blocks a claim with date of service in the future."""
    action = AgentAction(
        action_id="act-005",
        agent_id="agent-claims-bot",
        action_type="submit_claim",
        payload={
            "policy_id": "POL-ACTIVE",
            "amount": "150.00",
            "date_of_service": "2026-07-12",  # Current is 2026-07-11
        },
    )

    result = await process_action(
        action=action,
        get_policy_cb=mock_backend.get_policy,
        adapter=claims_adapter,
        current_date=TEST_CURRENT_DATE,
    )

    assert result["status"] == "blocked"
    assert result["verdict"] == "POLICY_VIOLATION"

    future_rule = next(
        r for r in result["evaluation"].results if r.rule_id == "future_date_check"
    )
    assert future_rule.passed is False
    assert len(mock_backend.processed_claims) == 0


@pytest.mark.anyio
async def test_e2e_blocked_non_positive_amount(
    mock_backend: MockClaimsSystem, claims_adapter: ClaimsSystemAdapter
) -> None:
    """Test E2E interception blocks a claim with a negative or zero amount."""
    action = AgentAction(
        action_id="act-006",
        agent_id="agent-claims-bot",
        action_type="submit_claim",
        payload={
            "policy_id": "POL-ACTIVE",
            "amount": "-5.00",
            "date_of_service": "2026-07-10",
        },
    )

    result = await process_action(
        action=action,
        get_policy_cb=mock_backend.get_policy,
        adapter=claims_adapter,
        current_date=TEST_CURRENT_DATE,
    )

    assert result["status"] == "blocked"
    assert result["verdict"] == "POLICY_VIOLATION"

    pos_rule = next(
        r for r in result["evaluation"].results if r.rule_id == "positive_amount_check"
    )
    assert pos_rule.passed is False
    assert len(mock_backend.processed_claims) == 0


@pytest.mark.anyio
@pytest.mark.parametrize(
    "payload",
    [
        # Missing policy_id
        {"amount": "150.00", "date_of_service": "2026-07-10"},
        # Invalid amount format (float)
        {"policy_id": "POL-ACTIVE", "amount": 150.00, "date_of_service": "2026-07-10"},
        # Invalid date format
        {"policy_id": "POL-ACTIVE", "amount": "150.00", "date_of_service": "2026/07/10"},
        # Malformed object
        {"policy_id": 12345, "amount": "150.00", "date_of_service": "2026-07-10"},
    ],
)
async def test_e2e_blocked_invalid_payload(
    payload: dict[str, Any],
    mock_backend: MockClaimsSystem,
    claims_adapter: ClaimsSystemAdapter,
) -> None:
    """Test E2E interception returns INVALID_PAYLOAD when parsing fails."""
    action = AgentAction(
        action_id="act-invalid-payload",
        agent_id="agent-claims-bot",
        action_type="submit_claim",
        payload=payload,
    )

    result = await process_action(
        action=action,
        get_policy_cb=mock_backend.get_policy,
        adapter=claims_adapter,
        current_date=TEST_CURRENT_DATE,
    )

    assert result["status"] == "blocked"
    assert result["verdict"] == "INVALID_PAYLOAD"
    assert "reason" in result
    assert len(mock_backend.processed_claims) == 0


@pytest.mark.anyio
async def test_e2e_blocked_invalid_action_type(
    mock_backend: MockClaimsSystem, claims_adapter: ClaimsSystemAdapter
) -> None:
    """Test E2E interception blocks unsupported action types."""
    action = AgentAction(
        action_id="act-bad-type",
        agent_id="agent-claims-bot",
        action_type="unsupported_type",
        payload={
            "policy_id": "POL-ACTIVE",
            "amount": "150.00",
            "date_of_service": "2026-07-10",
        },
    )

    result = await process_action(
        action=action,
        get_policy_cb=mock_backend.get_policy,
        adapter=claims_adapter,
        current_date=TEST_CURRENT_DATE,
    )

    assert result["status"] == "blocked"
    assert result["verdict"] == "INVALID_ACTION_TYPE"
    assert len(mock_backend.processed_claims) == 0


@pytest.mark.anyio
async def test_e2e_escalated_incomplete_payload(
    mock_backend: MockClaimsSystem, claims_adapter: ClaimsSystemAdapter
) -> None:
    """Test E2E routing of incomplete payloads to INCOMPLETE_PAYLOAD."""
    # This payload is missing Phase 3 demographic fields (e.g., patient_id)
    # but is otherwise a valid Phase 1 payload.
    action = AgentAction(
        action_id="act-incomplete",
        agent_id="agent-claims-bot",
        action_type="submit_claim",
        payload={
            "policy_id": "POL-ACTIVE",
            "amount": "150.00",
            "date_of_service": "2026-07-10",
        },
    )

    result = await process_action(
        action=action,
        get_policy_cb=mock_backend.get_policy,
        adapter=claims_adapter,
        current_date=TEST_CURRENT_DATE,
    )

    assert result["status"] == "escalated"
    assert result["verdict"] == "INCOMPLETE_PAYLOAD"
    assert "lacks reviewer fields" in result["reason"]

    # Verify ledger state contains the INCOMPLETE_PAYLOAD record
    pool = await get_pool()
    async with pool.acquire() as conn:
        record = await conn.fetchrow(
            "SELECT * FROM audit_records WHERE action_id = $1", "act-incomplete"
        )
        assert record is not None
        assert record["decision"] == "INCOMPLETE_PAYLOAD"


@pytest.mark.anyio
async def test_e2e_escalated_history_unavailable(
    mock_backend: MockClaimsSystem, claims_adapter: ClaimsSystemAdapter
) -> None:
    """Test E2E routing of history retrieval failures to HISTORY_UNAVAILABLE."""
    # A fully complete payload that passes readiness checks
    action = AgentAction(
        action_id="act-history-fail",
        agent_id="agent-claims-bot",
        action_type="submit_claim",
        payload={
            "policy_id": "POL-ACTIVE",
            "amount": "150.00",
            "date_of_service": "2026-07-10",
            "patient_id": "PAT-123",
            "patient_gender": "Male",
            "patient_age": 35,
            "procedure_code": "99213",
            "procedure_description": "Office visit",
            "provider_id": "PROV-456",
        },
    )

    # A mock history callback that deliberately raises an exception
    async def failing_history_cb(patient_id: str, lookback_days: int) -> Any:
        raise RuntimeError("Mock database timeout")

    result = await process_action(
        action=action,
        get_policy_cb=mock_backend.get_policy,
        adapter=claims_adapter,
        current_date=TEST_CURRENT_DATE,
        get_history_cb=failing_history_cb,
    )

    assert result["status"] == "escalated"
    assert result["verdict"] == "HISTORY_UNAVAILABLE"
    assert "History lookup failed" in result["reason"]

    # Verify ledger state contains the HISTORY_UNAVAILABLE record
    pool = await get_pool()
    async with pool.acquire() as conn:
        record = await conn.fetchrow(
            "SELECT * FROM audit_records WHERE action_id = $1", "act-history-fail"
        )
        assert record is not None
        assert record["decision"] == "HISTORY_UNAVAILABLE"

