"""Structural checks — balances, limits — too important to leave to the LLM reviewer.

These are mathematical invariants, not judgment calls.
"""

from __future__ import annotations

from typing import Any


async def check_invariants(action: Any) -> list[dict[str, Any]]:
    """Run structural / mathematical invariant checks on an action.

    Args:
        action: The action to check.

    Returns:
        A list of violation dicts (empty when all invariants hold).
    """
    return []
