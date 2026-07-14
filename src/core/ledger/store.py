"""Append-only writes with hash-chaining for tamper-evidence.

No update or delete methods exist.
If a record is wrong, append a correction; never mutate history.
"""

# COMPLIANCE(gap-1): Reviewer free-text output (reasoning, evidence fields in
# reviewer_verdict) is not scrubbed for PII and may contain incidental
# identifying details written by the model. This is a known compliance gap
# deferred to a later phase, not resolved by dropping patient_name from
# ClaimPayload. An unproven scrubber creates false confidence, which is worse
# than an honestly flagged gap.

# COMPLIANCE(gap-2): patient_id, policy_id, location, provider_id, and
# date_of_service remain stored in the clear in the append-only ledger. These
# fields are jointly quasi-identifying even with patient_name removed — a
# motivated party with access to the insurer's system of record can trivially
# re-identify individuals. Production deployment requires column-level
# encryption at rest or tokenization of these fields.
# TODO(compliance-gap-2): Out of scope for Phases 3-5. Needs its own follow-up
# work item before any real customer data touches the ledger.

from __future__ import annotations

import asyncio
import json
import os

import asyncpg  # type: ignore[import-untyped]

from src.core.ledger.models import AuditJSONEncoder, AuditRecord, GatewayDecision

# Database URL detection (defaults to docker-compose settings if not in env)
DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql://trust_layer:trust_layer_pass@localhost:5432/trust_layer_db",
)

# Postgres advisory lock key constant (hash of "agent_trust_layer:ledger_append")
LEDGER_APPEND_ADVISORY_LOCK_KEY = 4220308298710348731

# Single-process write lock for application level concurrency safety
_write_lock = asyncio.Lock()

_pool: asyncpg.Pool | None = None


async def get_pool() -> asyncpg.Pool:
    """Get or create the database connection pool, ensuring table initialization."""
    global _pool
    if _pool is None:
        _pool = await asyncpg.create_pool(DATABASE_URL)
        # Ensure schema table exists
        async with _pool.acquire() as conn:
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_records (
                    id SERIAL PRIMARY KEY,
                    record_id VARCHAR(50) UNIQUE NOT NULL,
                    action_id VARCHAR(50) NOT NULL,
                    timestamp TIMESTAMPTZ NOT NULL,
                    original_payload JSONB NOT NULL,
                    rules_fired JSONB NOT NULL,
                    reviewer_verdict JSONB,
                    confidence_score DOUBLE PRECISION NOT NULL,
                    decision VARCHAR(50) NOT NULL,
                    previous_hash VARCHAR(64) NOT NULL,
                    record_hash VARCHAR(64) NOT NULL
                );
                """
            )
    return _pool


async def close_pool() -> None:
    """Close the database pool."""
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


async def truncate_ledger() -> None:
    """Truncate the audit ledger. Used for test isolation."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("TRUNCATE TABLE audit_records RESTART IDENTITY CASCADE;")


async def append_record(
    record: AuditRecord,
    conn: asyncpg.Connection | None = None,
    bypass_app_lock: bool = False,
) -> str:
    """Append an audit record to the ledger in a concurrency-safe manner.

    Args:
        record: The audit record to persist.
        conn: An optional existing asyncpg.Connection.
        bypass_app_lock: If True, bypasses application-level asyncio.Lock
                        to isolate testing of DB-level locks.

    Returns:
        The hash of the newly appended record.
    """
    if conn is not None:
        return await _append_with_conn(record, conn)

    if bypass_app_lock:
        pool = await get_pool()
        async with pool.acquire() as db_conn:
            return await _append_with_conn(record, db_conn)
    else:
        async with _write_lock:
            pool = await get_pool()
            async with pool.acquire() as db_conn:
                return await _append_with_conn(record, db_conn)


async def _append_with_conn(record: AuditRecord, conn: asyncpg.Connection) -> str:
    async with conn.transaction():
        # Acquire transaction-level advisory lock
        await conn.execute(
            "SELECT pg_advisory_xact_lock($1)", LEDGER_APPEND_ADVISORY_LOCK_KEY
        )

        # Retrieve the latest record's record_hash
        row = await conn.fetchrow(
            "SELECT record_hash FROM audit_records ORDER BY id DESC LIMIT 1"
        )
        if row is None:
            record.previous_hash = "0" * 64
        else:
            record.previous_hash = row["record_hash"]

        # Calculate this record's hash signature
        record.record_hash = record.calculate_hash()

        # Insert record into database
        await conn.execute(
            """
            INSERT INTO audit_records (
                record_id, action_id, timestamp, original_payload, rules_fired,
                reviewer_verdict, confidence_score, decision, previous_hash, record_hash
            ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
            """,
            record.record_id,
            record.action_id,
            record.timestamp,
            json.dumps(record.original_payload, cls=AuditJSONEncoder),
            json.dumps(record.rules_fired, cls=AuditJSONEncoder),
            json.dumps(record.reviewer_verdict, cls=AuditJSONEncoder)
            if record.reviewer_verdict is not None
            else None,
            record.confidence_score,
            record.decision.value,
            record.previous_hash,
            record.record_hash,
        )

        return record.record_hash


async def verify_chain() -> bool:
    """Verify the integrity of the entire hash chain.

    Returns:
        True if no tampering is detected, False otherwise.
    """
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch("SELECT * FROM audit_records ORDER BY id ASC")
        if not rows:
            return True

        prev_hash = "0" * 64
        for row in rows:
            original_payload = json.loads(row["original_payload"])
            rules_fired = json.loads(row["rules_fired"])
            reviewer_verdict = (
                json.loads(row["reviewer_verdict"])
                if row["reviewer_verdict"] is not None
                else None
            )

            record = AuditRecord(
                record_id=row["record_id"],
                action_id=row["action_id"],
                timestamp=row["timestamp"],
                original_payload=original_payload,
                decision=GatewayDecision(row["decision"]),
                rules_fired=rules_fired,
                reviewer_verdict=reviewer_verdict,
                confidence_score=row["confidence_score"],
                previous_hash=row["previous_hash"],
                record_hash=row["record_hash"],
            )

            # Check previous_hash link
            if record.previous_hash != prev_hash:
                return False

            # Recalculate hash and check
            recalculated = record.calculate_hash()
            if record.record_hash != recalculated:
                return False

            prev_hash = record.record_hash

    return True
