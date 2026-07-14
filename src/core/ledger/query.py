"""Read API built for human auditors, not just engineers.

Supports filtering and explaining decisions in plain language.
"""

from __future__ import annotations

import json
from typing import Any

from src.core.ledger.store import get_pool


async def get_record(record_id: str) -> dict[str, Any] | None:
    """Retrieve a single audit record by its ID.

    Args:
        record_id: The unique identifier of the record.

    Returns:
        The record as a dict, or None if not found.
    """
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT * FROM audit_records WHERE record_id = $1", record_id
        )
        if row is None:
            return None
        return _row_to_dict(row)


async def get_records_for_action(action_id: str) -> list[dict[str, Any]]:
    """Retrieve all audit records associated with a given action.

    Args:
        action_id: The action to look up.

    Returns:
        A list of record dicts (empty if none found).
    """
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT * FROM audit_records WHERE action_id = $1 ORDER BY id ASC",
            action_id,
        )
        return [_row_to_dict(row) for row in rows]


def _row_to_dict(row: Any) -> dict[str, Any]:
    """Helper to convert a database row to a dict representation."""
    return {
        "record_id": row["record_id"],
        "action_id": row["action_id"],
        "timestamp": row["timestamp"].isoformat(),
        "original_payload": json.loads(row["original_payload"]),
        "rules_fired": json.loads(row["rules_fired"]),
        "reviewer_verdict": json.loads(row["reviewer_verdict"])
        if row["reviewer_verdict"] is not None
        else None,
        "confidence_score": row["confidence_score"],
        "decision": row["decision"],
        "previous_hash": row["previous_hash"],
        "record_hash": row["record_hash"],
    }
