"""Adapter for claims processing systems."""

from __future__ import annotations

from typing import Any

from src.core.interception.adapters.base import BaseAdapter


class ClaimsSystemAdapter(BaseAdapter):
    """Adapter for integrating with claims processing systems."""

    def __init__(self, claims_system: Any = None) -> None:
        self.claims_system = claims_system

    async def _execute_action(self, action: Any) -> dict[str, Any]:
        """Execute an action against the claims system.

        Args:
            action: The action to execute.

        Returns:
            A dict containing the execution result.
        """
        if self.claims_system is None:
            raise RuntimeError("Claims system not configured")
        payload = action.payload if hasattr(action, "payload") else action.get("payload", {})
        result = await self.claims_system.process_claim(payload)
        if not isinstance(result, dict):
            raise TypeError("Expected dictionary from claims system")
        # Ensure keys and values are typable or cast
        return {str(k): v for k, v in result.items()}

    async def validate_connection(self) -> bool:
        """Validate connectivity to the claims system.

        Returns:
            True if the connection is valid.
        """
        return self.claims_system is not None
