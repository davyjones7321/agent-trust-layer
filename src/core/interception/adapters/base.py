"""Shared adapter contract.

All system-of-record integrations follow this pattern.
"""

from __future__ import annotations

import abc
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from src.core.interception.token import GatewayToken


class BaseAdapter(abc.ABC):
    """Abstract base class for all system-of-record adapters."""

    async def execute(self, action: Any, token: GatewayToken) -> dict[str, Any]:
        """Execute an action against the target system, verifying gateway authority.

        Args:
            action: The action to execute.
            token: The security capability token asserting gateway authority.

        Returns:
            A dict containing the execution result.
        """
        from src.core.interception.token import GatewayToken as ActualToken

        if type(token) is not ActualToken:
            raise PermissionError(
                "Direct execution of adapters is forbidden. Actions must pass through gateway.py."
            )
        return await self._execute_action(action)

    @abc.abstractmethod
    async def _execute_action(self, action: Any) -> dict[str, Any]:
        """Execute the action against the target system. Implemented by subclasses."""

    @abc.abstractmethod
    async def validate_connection(self) -> bool:
        """Validate that the adapter can reach its target system.

        Returns:
            True if the connection is valid, False otherwise.
        """
