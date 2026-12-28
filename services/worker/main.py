"""Standalone durable PostgreSQL job worker with leases, heartbeat, fencing, and graceful shutdown.

Usage:
    uv run python -m services.worker.main
"""

from __future__ import annotations

import logging
import os
import signal
import threading
import time
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from dotenv import load_dotenv

load_dotenv()

from packages.core.contracts import Actor, Role  # noqa: E402
from packages.core.events import MarketEvent  # noqa: E402
from packages.core.portfolio import Portfolio  # noqa: E402
from packages.core.service import InvestigationService  # noqa: E402

_log = logging.getLogger("veridict.worker")


class DurableWorker:
    """Claims queued jobs via FOR UPDATE SKIP LOCKED, renews leases, and executes idempotently."""

    def __init__(
        self,
        *,
        service: InvestigationService | None = None,
        worker_id: str | None = None,
        lease_seconds: int = 60,
        heartbeat_interval_seconds: float = 15.0,
        poll_interval_seconds: float = 1.0,
    ) -> None:
        self.service = service or InvestigationService.from_postgres()
        self.worker_id = worker_id or f"worker-{os.getpid()}-{str(uuid4())[:8]}"
        self.lease_seconds = max(5, lease_seconds)
        self.heartbeat_interval = max(1.0, min(heartbeat_interval_seconds, self.lease_seconds / 2.0))
        self.poll_interval = max(0.05, poll_interval_seconds)
        self._stop = threading.Event()

    def request_stop(self) -> None:
        self._stop.set()

    def _start_heartbeat(self, job_id: str, tenant_id: str, fencing_token: int) -> tuple[threading.Event, threading.Thread]:
        done = threading.Event()

        def _beat() -> None:
            while not done.wait(self.heartbeat_interval):
                ok = self.service.store.heartbeat_job_fenced(
                    job_id=job_id,
                    tenant_id=tenant_id,
                    fencing_token=fencing_token,
                    lease_seconds=self.lease_seconds,
                )
                if not ok:
                    _log.warning("Heartbeat lost lease for job %s fence=%s", job_id, fencing_token)
                    return

        t = threading.Thread(target=_beat, daemon=True, name=f"hb-{job_id[:8]}")
        t.start()
        return done, t

    def process_one(self) -> bool:
        """Claim and execute at most one queued job. Returns True if a job was processed."""
        store = self.service.store
        if store is None:
            raise RuntimeError("DurableWorker requires a PostgreSQL-backed store")

        job = store.claim_next_job(
            worker_id=self.worker_id,
            lease_seconds=self.lease_seconds,
            now=datetime.now(timezone.utc),
        )
        if job is None:
            return False

        job_id = job["job_id"]
        tenant_id = job["tenant_id"]
        fence = int(job["fencing_token"])
        hb_done, hb_thread = self._start_heartbeat(job_id, tenant_id, fence)
        try:
            payload: dict[str, Any] = job.get("request_json") or {}
            actor = Actor(
                actor_id=str(job["owner_id"]),
                actor_type="user",
                role=Role(str(payload.get("actor_role") or Role.ANALYST.value)),
                tenant_id=tenant_id,
            )
            event = MarketEvent.model_validate(payload["event"])
            portfolio = Portfolio.model_validate(payload["portfolio"])
            record = self.service.run_and_store_investigation(
                actor,
                event,
                portfolio,
                idempotency_key=f"job-exec:{job_id}",
                policy_version=payload.get("policy_version"),
                allow_fixture_prices=bool(payload.get("allow_fixture_prices", False)),
            )
            completed = store.complete_job_fenced(
                job_id=job_id,
                tenant_id=tenant_id,
                fencing_token=fence,
                result_investigation_id=record["investigation_id"],
                detail=f"completed by {self.worker_id}",
            )
            if not completed:
                _log.warning("Stale worker completion rejected for job %s fence=%s", job_id, fence)
            return True
        except Exception as exc:  # noqa: BLE001 -- worker boundary converts failures to durable retry/dead-letter
            retryable = isinstance(exc, (OSError, TimeoutError, ConnectionError, RuntimeError))
            new_state = store.fail_job_fenced(
                job_id=job_id,
                tenant_id=tenant_id,
                fencing_token=fence,
                error_code=type(exc).__name__,
                retryable=retryable,
            )
            _log.warning("Job %s failed (%s) -> %s", job_id, type(exc).__name__, new_state)
            return True
        finally:
            hb_done.set()
            hb_thread.join(timeout=2.0)

    def run_forever(self) -> None:
        _log.info("Starting VERIDICT durable worker %s (lease=%ss)", self.worker_id, self.lease_seconds)
        store = self.service.store
        last_reclaim = 0.0
        while not self._stop.is_set():
            now_mono = time.monotonic()
            if store is not None and now_mono - last_reclaim >= 10.0:
                reclaimed = store.reclaim_stale_jobs_db()
                if reclaimed:
                    _log.info("Reclaimed %d stale job(s): %s", len(reclaimed), reclaimed)
                last_reclaim = now_mono
            worked = self.process_one()
            if not worked:
                self._stop.wait(self.poll_interval)
        _log.info("VERIDICT worker %s stopped cleanly", self.worker_id)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    worker = DurableWorker(
        lease_seconds=int(os.getenv("VERIDICT_JOB_LEASE_SECONDS", "60")),
        poll_interval_seconds=float(os.getenv("VERIDICT_WORKER_POLL_SECONDS", "1.0")),
    )

    def _handle_signal(signum: int, _frame: Any) -> None:
        _log.info("Received signal %s; draining current job before exit", signum)
        worker.request_stop()

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)
    worker.run_forever()


if __name__ == "__main__":
    main()
