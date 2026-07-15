"""Ledger integrity tests including tamper-detection, concurrency, and serialization."""

import json
from collections.abc import AsyncGenerator
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

import anyio
import asyncpg  # type: ignore[import-untyped]
import pytest

from src.core.ledger.models import AuditRecord, GatewayDecision
from src.core.ledger.store import (
    DATABASE_URL,
    append_record,
    get_pool,
    truncate_ledger,
    verify_chain,
    close_pool,
)


async def is_postgres_available() -> bool:
    """Helper to check if real Postgres is running."""

    try:
        conn = await asyncpg.connect(DATABASE_URL, timeout=1.0)
        await conn.close()
        return True
    except (TimeoutError, OSError):
        # Skip only if Docker/DB is actually offline (Connection refused / timed out)
        return False


@pytest.fixture(autouse=True)
async def clean_ledger() -> AsyncGenerator[None, None]:
    """Fixture to ensure a clean database state for each test run."""
    if not await is_postgres_available():
        pytest.skip("Postgres is not running. Start Docker Desktop and run docker-compose up.")
    await truncate_ledger()
    yield
    await close_pool()


@pytest.mark.anyio
async def test_ledger_chain_integrity() -> None:
    """Test that a series of valid appends forms a verifiable hash chain."""
    record1 = AuditRecord(
        record_id=str(uuid.uuid4()),
        action_id="act-1",
        timestamp=datetime.now(UTC),
        original_payload={"policy_id": "POL-1", "amount": 100},
        decision=GatewayDecision.AUTO_APPROVED,
        rules_fired=[{"rule_id": "R1", "passed": True, "reason": "ok"}],
    )
    record2 = AuditRecord(
        record_id=str(uuid.uuid4()),
        action_id="act-2",
        timestamp=datetime.now(UTC),
        original_payload={"policy_id": "POL-1", "amount": 150},
        decision=GatewayDecision.AUTO_APPROVED,
        rules_fired=[{"rule_id": "R1", "passed": True, "reason": "ok"}],
    )

    h1 = await append_record(record1)
    h2 = await append_record(record2)

    assert record1.previous_hash == "0" * 64
    assert record2.previous_hash == h1
    assert h2 == record2.record_hash

    # Verify chain integrity
    assert await verify_chain() is True


@pytest.mark.anyio
async def test_ledger_raw_sql_tampering() -> None:
    """Test that tampering with data via raw SQL is detected by verify_chain."""
    record1 = AuditRecord(
        record_id=str(uuid.uuid4()),
        action_id="act-1",
        timestamp=datetime.now(UTC),
        original_payload={"amount": 10},
        decision=GatewayDecision.AUTO_APPROVED,
    )
    record2 = AuditRecord(
        record_id=str(uuid.uuid4()),
        action_id="act-2",
        timestamp=datetime.now(UTC),
        original_payload={"amount": 20},
        decision=GatewayDecision.POLICY_VIOLATION,
    )
    record3 = AuditRecord(
        record_id=str(uuid.uuid4()),
        action_id="act-3",
        timestamp=datetime.now(UTC),
        original_payload={"amount": 30},
        decision=GatewayDecision.AUTO_APPROVED,
    )

    await append_record(record1)
    await append_record(record2)
    await append_record(record3)

    # Verify everything starts off clean
    assert await verify_chain() is True

    # Tamper with the second record via raw SQL query bypassing store APIs
    pool = await get_pool()
    async with pool.acquire() as conn:
        # Change decision of record2 from POLICY_VIOLATION to AUTO_APPROVED
        await conn.execute(
            """
            UPDATE audit_records
            SET decision = $1
            WHERE record_id = $2
            """,
            GatewayDecision.AUTO_APPROVED.value,
            record2.record_id,
        )

    # Chain verification must now fail
    assert await verify_chain() is False


@pytest.mark.anyio
async def test_ledger_concurrency_pg_lock() -> None:
    """Test that concurrent appends with independent DB connections form a linear chain.

    Bypasses application-level asyncio.Lock to isolate Postgres advisory locks.
    """
    records = [
        AuditRecord(
            record_id=str(uuid.uuid4()),
            action_id=f"act-concurrent-{i}",
            timestamp=datetime.now(UTC),
            original_payload={"i": i},
            decision=GatewayDecision.AUTO_APPROVED,
        )
        for i in range(10)
    ]

    pool = await get_pool()

    async def worker(record: AuditRecord) -> None:
        # Obtain an independent connection from the pool
        async with pool.acquire() as conn:
            # bypass_app_lock=True ensures we test the Postgres pg_advisory_xact_lock
            await append_record(record, conn=conn, bypass_app_lock=True)

    # Spawn 10 concurrent appends
    async with anyio.create_task_group() as tg:
        for r in records:
            tg.start_soon(worker, r)

    # Retrieve all saved records ordered by database sequence id
    async with pool.acquire() as conn:
        rows = await conn.fetch("SELECT * FROM audit_records ORDER BY id ASC")

    # Assert exactly 10 records are stored
    assert len(rows) == 10

    # Assert that all records are in a single linear chain
    prev_hash = "0" * 64
    previous_hashes = []
    record_hashes = []

    for row in rows:
        previous_hashes.append(row["previous_hash"])
        record_hashes.append(row["record_hash"])

        # Check linear chain linkage
        assert row["previous_hash"] == prev_hash
        prev_hash = row["record_hash"]

    # Verify that all previous_hashes are unique (except the first genesis one)
    non_genesis_prev = [h for h in previous_hashes if h != "0" * 64]
    assert len(non_genesis_prev) == len(set(non_genesis_prev))

    # Verify the entire chain is valid
    assert await verify_chain() is True


@pytest.mark.anyio
async def test_ledger_typed_serialization_and_stability() -> None:
    """Test hashing stability and serialization with Decimals and date objects."""
    # Record containing Decimal, date, and microsecond-precision datetime
    original_payload = {
        "policy_id": "POL-ACTIVE",
        "amount": Decimal("150.01"),
        "date_of_service": date(2026, 7, 10),
    }
    timestamp = datetime(2026, 7, 11, 12, 34, 56, 789101, tzinfo=UTC)

    record = AuditRecord(
        record_id=str(uuid.uuid4()),
        action_id="act-typed",
        timestamp=timestamp,
        original_payload=original_payload,
        decision=GatewayDecision.AUTO_APPROVED,
    )

    # Prove hashing doesn't raise TypeError
    h_init = record.calculate_hash()
    assert isinstance(h_init, str)

    # Write to database (this sets the actual previous_hash in the DB)
    h_stored = await append_record(record)

    # Retrieve from database
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT * FROM audit_records WHERE record_id = $1", record.record_id
        )

    assert row is not None

    # Reconstruct from DB row to prove stable round-trip hashing
    original_payload_retrieved = json.loads(row["original_payload"])
    reconstructed = AuditRecord(
        record_id=row["record_id"],
        action_id=row["action_id"],
        timestamp=row["timestamp"],
        original_payload={
            "policy_id": original_payload_retrieved["policy_id"],
            "amount": Decimal(original_payload_retrieved["amount"]),
            "date_of_service": date.fromisoformat(original_payload_retrieved["date_of_service"]),
        },
        decision=GatewayDecision(row["decision"]),
        previous_hash=row["previous_hash"],
    )

    # Recalculate hash of reconstructed record and assert it equals the stored signature
    h_recalculated = reconstructed.calculate_hash()
    assert h_recalculated == row["record_hash"]
    assert h_recalculated == h_stored

    # Prove round-trip hash stability by verifying chain
    assert await verify_chain() is True
