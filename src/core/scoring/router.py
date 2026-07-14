"""Turns a confidence score into one of three outcomes.

Auto-approve, escalate to human, or hard-block.
"""

from __future__ import annotations

import enum


class Decision(enum.Enum):
    """Possible routing outcomes for a trust evaluation."""

    AUTO_APPROVE = "auto_approve"
    ESCALATE = "escalate"
    BLOCK = "block"


def route(confidence_score: float) -> Decision:
    """Route a confidence score to a decision outcome.

    Args:
        confidence_score: A calibrated confidence in [0.0, 1.0].

    Returns:
        The routing decision.
    """
    return Decision.ESCALATE
