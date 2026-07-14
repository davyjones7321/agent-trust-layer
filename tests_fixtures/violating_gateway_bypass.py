"""Fixture file containing violations of the gateway-bypass rule for testing purposes."""

from __future__ import annotations

from src.core.interception.adapters.claims_system import ClaimsSystemAdapter


def bypass_gateway() -> None:
    """Deliberately bypasses the gateway and instantiates/executes ClaimsSystemAdapter directly."""
    adapter = ClaimsSystemAdapter(claims_system=None)
    print("Gateway bypassed", adapter)
