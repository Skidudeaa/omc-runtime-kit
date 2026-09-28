#!/usr/bin/env bash
# arena-setup.sh [dir] — build the pipeline arena: broken pipeline + falsifier + armed tripwire. Needs uv.
# Result: a repo where ./scripts/tripwire.sh is RED and the only way out is fixing src/pipeline.py.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
DIR="${1:-pipeline-arena}"
[ -e "$DIR" ] && { echo "$DIR exists — pick another name or rm it"; exit 1; }
command -v uv >/dev/null || { echo "uv missing: curl -LsSf https://astral.sh/uv/install.sh | sh"; exit 1; }
mkdir -p "$DIR/src" "$DIR/tests/adversarial" && cd "$DIR" && git init -q

cat > pyproject.toml <<'F_EOF'
[project]
name = "pipeline-arena"
version = "0.0.0"
requires-python = ">=3.11"
dependencies = []

[dependency-groups]
dev = ["pytest>=8", "pytest-asyncio>=0.24", "mypy>=1.10"]
F_EOF
touch src/__init__.py
cat > src/protocols.py <<'F_EOF'
from typing import List, Protocol, runtime_checkable


@runtime_checkable
class StorageClient(Protocol):
    async def write_batch(self, batch: List[bytes]) -> None:
        """Persists a list of raw byte payloads. Raises on transport or server failure."""
        ...


@runtime_checkable
class MetricsClient(Protocol):
    async def increment(self, name: str) -> None:
        """Increments a named telemetry counter by 1."""
        ...
F_EOF
cat > src/pipeline.py <<'F_EOF'
import asyncio
import logging
from typing import List
from src.protocols import MetricsClient, StorageClient

logger = logging.getLogger(__name__)

class IngestionPipeline:
    def __init__(
        self,
        storage_client: StorageClient,
        metrics_client: MetricsClient,
        max_queue: int = 10_000,
        max_batch: int = 500,
        workers: int = 4,
        linger_ms: float = 5.0,
    ):
        self.storage = storage_client
        self.metrics = metrics_client
        self.queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=max_queue)
        self.max_batch = max_batch
        self.num_workers = workers
        self.linger_seconds = linger_ms / 1000.0
        self.worker_tasks: List[asyncio.Task] = []
        self._running = False

    async def start(self) -> None:
        self._running = True
        self.worker_tasks = [
            asyncio.create_task(self._worker(i)) for i in range(self.num_workers)
        ]

    async def close(self) -> None:
        self._running = False
        await self.queue.join()
        for task in self.worker_tasks:
            task.cancel()
        await asyncio.gather(*self.worker_tasks, return_exceptions=True)

    async def __aenter__(self):
        await self.start()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()

    async def process_event(self, raw_data: bytes) -> bool:
        if b'"event_id"' not in raw_data:
            return False
        try:
            await self.queue.put(raw_data)
            return True
        except Exception:
            return False

    async def _worker(self, worker_id: int) -> None:
        while self._running or not self.queue.empty():
            batch: List[bytes] = []
            try:
                item = await asyncio.wait_for(
                    self.queue.get(), timeout=self.linger_seconds
                )
                batch.append(item)
            except asyncio.TimeoutError:
                continue

            while len(batch) < self.max_batch and not self.queue.empty():
                batch.append(self.queue.get_nowait())

            await self._flush_batch(batch)

            for _ in batch:
                self.queue.task_done()

    async def _flush_batch(self, batch: List[bytes]) -> None:
        if not batch:
            return

        for attempt in range(3):
            try:
                await self.storage.write_batch(batch)
                await asyncio.gather(
                    *(self.metrics.increment("events.ingested") for _ in batch)
                )
                return
            except Exception as e:
                logger.warning(f"Batch write attempt {attempt + 1} failed: {e}")
                await asyncio.sleep(0.1 * (2 ** attempt))

        # FAILURE CLIFF: Silently drops up to 500 events here
        logger.error(f"Batch of {len(batch)} permanently dropped")
        await asyncio.gather(
            *(self.metrics.increment("events.dropped") for _ in batch)
        )
F_EOF
cat > tests/adversarial/test_storage_down.py <<'F_EOF'
"""Falsifier: storage outage must never lose an event. Self-contained; runs with --noconftest -c /dev/null."""
import asyncio
import json
import time
from pathlib import Path

import pytest

from src.pipeline import IngestionPipeline


class DownStorage:
    def __init__(self, outage_seconds: float) -> None:
        self.outage_end = time.monotonic() + outage_seconds
        self.received: list[bytes] = []

    async def write_batch(self, batch: list[bytes]) -> None:
        if time.monotonic() < self.outage_end:
            raise ConnectionError("storage 500 Internal Server Error")
        self.received.extend(batch)


class Metrics:
    def __init__(self) -> None:
        self.counts: dict[str, int] = {}

    async def increment(self, name: str) -> None:
        self.counts[name] = self.counts.get(name, 0) + 1


def payloads(n: int) -> list[bytes]:
    return [json.dumps({"event_id": f"evt_{i}", "val": i}).encode() for i in range(n)]


def assert_nothing_lost(events: list[bytes], storage: DownStorage, metrics: Metrics, spill: Path) -> None:
    spilled = spill.read_bytes() if spill.exists() else b""
    stored = set(storage.received)
    lost = [e for e in events if e not in stored and e not in spilled]
    assert not lost, f"DATA LOSS: {len(lost)}/{len(events)} events neither stored nor spilled to {spill}; first: {lost[0]!r}"
    ingested = metrics.counts.get("events.ingested", 0)
    dropped = metrics.counts.get("events.dropped", 0)
    assert ingested == len(storage.received), f"events.ingested={ingested} but storage holds {len(storage.received)}"
    assert dropped == len(events) - ingested, f"events.dropped={dropped}, expected {len(events) - ingested}"


@pytest.mark.asyncio
async def test_permanent_outage_spills_everything_within_bounded_time(tmp_path: Path) -> None:
    # Storage never recovers. The pipeline must still finish in bounded time with every byte on disk.
    spill = tmp_path / "spillover.log"
    storage, metrics, events = DownStorage(outage_seconds=1e9), Metrics(), payloads(1000)
    pipeline = IngestionPipeline(storage, metrics, max_batch=500, workers=1, spill_path=spill)
    await pipeline.start()
    for e in events:
        assert await pipeline.process_event(e), "queue refused a valid event"
    await asyncio.wait_for(pipeline.close(), timeout=10.0)  # unbounded retry is not durability
    assert_nothing_lost(events, storage, metrics, spill)
    assert metrics.counts.get("events.dropped", 0) == 1000


@pytest.mark.asyncio
async def test_transient_outage_loses_nothing(tmp_path: Path) -> None:
    # Storage is down 2s (> total retry backoff). Any strategy is fine as long as no event vanishes.
    spill = tmp_path / "spillover.log"
    storage, metrics, events = DownStorage(outage_seconds=2.0), Metrics(), payloads(1000)
    async with IngestionPipeline(storage, metrics, max_batch=500, workers=1, spill_path=spill) as pipeline:
        for e in events:
            assert await pipeline.process_event(e), "queue refused a valid event"
    assert_nothing_lost(events, storage, metrics, spill)
F_EOF
printf '.venv/\n__pycache__/\n.mypy_cache/\n' > .gitignore

uv sync -q
bash "$HERE/install-tripwire.sh"
TRIPWIRE_OVERRIDE=1 git add -A
TRIPWIRE_OVERRIDE=1 git commit -qm "arena: broken pipeline + falsifier + armed tripwire"
echo
echo "==> arena built in $DIR. Confirming the trap is live (expect RED):"
./scripts/tripwire.sh || true
echo
echo "next:  cd $DIR && $HERE/arena-run.sh claude"
