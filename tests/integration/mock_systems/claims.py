"""Mock claims processing system for integration testing.

Build this before touching a real one.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any


@dataclass
class MockPolicy:
    policy_id: str
    start_date: date
    end_date: date
    limit: Decimal


class MockClaimsSystem:
    """Simulates a claims processing system of record with a mock policy database."""

    def __init__(self) -> None:
        self.policies: dict[str, MockPolicy] = {
            "POL-ACTIVE": MockPolicy(
                policy_id="POL-ACTIVE",
                start_date=date(2026, 1, 1),
                end_date=date(2026, 12, 31),
                limit=Decimal("10000.00"),
            ),
            "POL-EXPIRED": MockPolicy(
                policy_id="POL-EXPIRED",
                start_date=date(2025, 1, 1),
                end_date=date(2025, 12, 31),
                limit=Decimal("5000.00"),
            ),
        }
        self.processed_claims: list[dict[str, Any]] = []

    async def get_policy(self, policy_id: str) -> MockPolicy | None:
        """Fetch policy details from the in-memory database."""
        return self.policies.get(policy_id)

    async def process_claim(self, claim: dict[str, Any]) -> dict[str, Any]:
        """Process a claim and return a success response.

        Args:
            claim: The claim payload to process.

        Returns:
            A success response dictionary.
        """
        self.processed_claims.append(claim)
        return {
            "status": "success",
            "claim_id": claim.get("claim_id", "unknown"),
            "amount_paid": str(claim.get("amount")),
        }
