"""Schema for what gets recorded per decision.

Every field here is a potential audit artifact.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any


class GatewayDecision(StrEnum):
    """Strictly defined closed vocabulary for all gateway resolutions."""

    AUTO_APPROVED = "AUTO_APPROVED"
    POLICY_VIOLATION = "POLICY_VIOLATION"
    INVALID_PAYLOAD = "INVALID_PAYLOAD"
    INVALID_ACTION_TYPE = "INVALID_ACTION_TYPE"
    HISTORY_UNAVAILABLE = "HISTORY_UNAVAILABLE"
    INCOMPLETE_PAYLOAD = "INCOMPLETE_PAYLOAD"


class AuditJSONEncoder(json.JSONEncoder):
    """Custom JSON encoder to handle Decimals, dates, and datetimes cleanly."""

    def default(self, obj: Any) -> Any:
        if isinstance(obj, Decimal):
            return str(obj)
        if isinstance(obj, (datetime, date)):
            return obj.isoformat()
        if isinstance(obj, GatewayDecision):
            return obj.value
        return super().default(obj)


@dataclass
class AuditRecord:
    """Immutable record of a single trust-layer decision."""

    record_id: str
    action_id: str
    timestamp: datetime
    original_payload: dict[str, Any]
    decision: GatewayDecision
    rules_fired: list[dict[str, Any]] = field(default_factory=list)
    reviewer_verdict: dict[str, Any] | None = None
    confidence_score: float = 0.0
    previous_hash: str = ""
    record_hash: str = ""

    def calculate_hash(self) -> str:
        """Calculate the deterministic SHA-256 hash of this record's contents."""
        payload = {
            "record_id": self.record_id,
            "action_id": self.action_id,
            "timestamp": self.timestamp,
            "original_payload": self.original_payload,
            "rules_fired": self.rules_fired,
            "reviewer_verdict": self.reviewer_verdict,
            "confidence_score": self.confidence_score,
            "decision": self.decision,
            "previous_hash": self.previous_hash,
        }
        serialized = json.dumps(payload, sort_keys=True, cls=AuditJSONEncoder)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()
