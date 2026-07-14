"""Global pytest fixtures for event loop configuration."""

from __future__ import annotations

import pytest


@pytest.fixture
def anyio_backend() -> str:
    """Force anyio to use asyncio backend for all async tests."""
    return "asyncio"
