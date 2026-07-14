"""Adapter for ERP systems."""

from __future__ import annotations

from typing import Any

from src.core.interception.adapters.base import BaseAdapter


class ERPAdapter(BaseAdapter):
    """Adapter for integrating with ERP systems."""

    async def _execute_action(self, action: Any) -> dict[str, Any]:
        """Execute an action against the ERP system.

        Args:
            action: The action to execute.

        Returns:
            A dict containing the execution result.

        Raises:
            NotImplementedError: Always — this is a stub.
        """
        raise NotImplementedError

    async def validate_connection(self) -> bool:
        """Validate connectivity to the ERP system.

        Returns:
            True if the connection is valid.

        Raises:
            NotImplementedError: Always — this is a stub.
        """
        raise NotImplementedError
