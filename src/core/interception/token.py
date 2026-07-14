"""Security token for verifying gateway authority at runtime."""

from __future__ import annotations

import sys


class GatewayToken:
    """A security capability token that can only be instantiated by the gateway module."""

    def __new__(cls) -> GatewayToken:
        # Traverse the stack to inspect the caller's module (1 level up from __new__)
        frame = sys._getframe(1)
        caller_name = frame.f_globals.get("__name__", "")
        # Enforce that caller must be the gateway module (absolute or relative imports)
        is_gateway = (
            caller_name == "core.interception.gateway"
            or caller_name.endswith(".core.interception.gateway")
        )
        if not is_gateway:
            raise PermissionError(
                f"GatewayToken construction denied for module '{caller_name}'. "
                "Only core.interception.gateway may construct this token."
            )
        return super().__new__(cls)
