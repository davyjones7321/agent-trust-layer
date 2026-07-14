"""Fixture containing violations of no-business-logic rule for tests."""

from __future__ import annotations

from typing import Any


def validate_claim(claim: Any) -> bool:
    """Deliberately implements validation logic outside policy core."""
    return not (claim.get("amount") > 10000)
