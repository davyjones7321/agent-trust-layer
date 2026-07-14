"""Unit tests verifying that runtime GatewayToken prevents bypass attempts."""

from __future__ import annotations

import importlib

import pytest

from src.core.interception.adapters.claims_system import ClaimsSystemAdapter
from src.core.interception.gateway import AgentAction
from src.core.interception.token import GatewayToken
from tests.integration.mock_systems.claims import MockClaimsSystem


def test_cannot_instantiate_token_outside_gateway() -> None:
    """Verify that any non-gateway module attempting to instantiate GatewayToken is denied."""
    with pytest.raises(PermissionError) as exc_info:
        GatewayToken()

    assert "GatewayToken construction denied" in str(exc_info.value)
    assert "test_gateway_runtime_security" in str(exc_info.value)


def test_cannot_bypass_via_new_outside_gateway() -> None:
    """Verify that calling __new__ directly to bypass __init__ still raises PermissionError."""
    with pytest.raises(PermissionError) as exc_info:
        GatewayToken.__new__(GatewayToken)

    assert "GatewayToken construction denied" in str(exc_info.value)
    assert "test_gateway_runtime_security" in str(exc_info.value)


@pytest.mark.anyio
async def test_cannot_bypass_via_subclass_token() -> None:
    """Verify that subclassing GatewayToken and overriding init/new is rejected at runtime."""

    class ForgedToken(GatewayToken):
        """Attempts to subclass and override to forge a token."""

        def __new__(cls) -> ForgedToken:
            # Try to bypass parent __new__ by calling object.__new__
            return object.__new__(cls)

        def __init__(self) -> None:
            # No-op initialization
            pass

    # Instantiate forged token (fails static check but constructable)
    token = ForgedToken()

    mock_db = MockClaimsSystem()
    adapter = ClaimsSystemAdapter(claims_system=mock_db)

    action = AgentAction(
        action_id="act-test",
        agent_id="test",
        action_type="submit_claim",
        payload={
            "policy_id": "POL-ACTIVE",
            "amount": "100.00",
            "date_of_service": "2026-07-10",
        },
    )

    # Calling adapter execute with subclass forged token raises PermissionError
    with pytest.raises(PermissionError) as exc_info:
        await adapter.execute(action, token=token)

    assert "Direct execution of adapters is forbidden" in str(exc_info.value)
    assert len(mock_db.processed_claims) == 0


@pytest.mark.anyio
async def test_direct_adapter_call_without_token_raises() -> None:
    """Verify that calling execute directly on an adapter without a token raises error."""
    mock_db = MockClaimsSystem()
    adapter = ClaimsSystemAdapter(claims_system=mock_db)

    action = AgentAction(
        action_id="act-test",
        agent_id="test",
        action_type="submit_claim",
        payload={
            "policy_id": "POL-ACTIVE",
            "amount": "100.00",
            "date_of_service": "2026-07-10",
        },
    )

    with pytest.raises(PermissionError) as exc_info:
        await adapter.execute(action, token=None)  # type: ignore

    assert "Direct execution of adapters is forbidden" in str(exc_info.value)
    assert len(mock_db.processed_claims) == 0


@pytest.mark.anyio
async def test_dynamic_import_bypass_raises() -> None:
    """Verify that dynamically importing the adapter and executing it fails at runtime."""
    # Simulate dynamic import
    module = importlib.import_module("src.core.interception.adapters.claims_system")
    adapter_class = module.ClaimsSystemAdapter

    mock_db = MockClaimsSystem()
    adapter = adapter_class(claims_system=mock_db)

    action = AgentAction(
        action_id="act-test",
        agent_id="test",
        action_type="submit_claim",
        payload={
            "policy_id": "POL-ACTIVE",
            "amount": "100.00",
            "date_of_service": "2026-07-10",
        },
    )

    # Calling directly without token
    with pytest.raises(PermissionError) as exc_info:
        await adapter.execute(action, token=None)

    assert "Direct execution of adapters is forbidden" in str(exc_info.value)

    # Calling with a forged token (if they try to create it)
    with pytest.raises(PermissionError) as exc_info:
        token_module = importlib.import_module("src.core.interception.token")
        forged_token_class = token_module.GatewayToken
        token = forged_token_class()
        await adapter.execute(action, token=token)

    assert "GatewayToken construction denied" in str(exc_info.value)
    assert len(mock_db.processed_claims) == 0
