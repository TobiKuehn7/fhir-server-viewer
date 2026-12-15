from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from sqlalchemy import func, select

from ..db import SessionLocal
from ..models import PollRun, RefreshRequest, Server, Snapshot
from ..rollups import prune
from ..settings import get_settings
from ..timeutil import utcnow
from . import jobs

log = logging.getLogger(__name__)

_locks: dict[int, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock_for(server_id: int) -> threading.Lock:
    with _locks_guard:
        lock = _locks.get(server_id)
        if lock is None:
            lock = threading.Lock()
            _locks[server_id] = lock
        return lock


def _run_scheduled(server_id: int, kind: str) -> None:
    with SessionLocal() as session:
        server = session.get(Server, server_id)
        if server is None or not server.enabled:
            return
        if kind == "status":
            jobs.run_status(session, server_id)
        elif kind == "metadata":
            jobs.run_metadata(session, server_id)
        elif kind == "counts":
            jobs.run_counts(session, server_id)


def _submit_scheduled(pool: ThreadPoolExecutor, server_id: int, kind: str) -> None:
    lock = _lock_for(server_id)
    if not lock.acquire(blocking=False):
        return

    def _task() -> None:
        try:
            _run_scheduled(server_id, kind)
        except Exception:  # noqa: BLE001
            log.exception("scheduled %s job crashed for server %s", kind, server_id)
        finally:
            lock.release()

    pool.submit(_task)


def _reset_request(req_id: int) -> None:
    with SessionLocal() as session:
        request = session.get(RefreshRequest, req_id)
        if request is not None and request.status == "running":
            request.status = "pending"
            request.started_at = None
            session.commit()


def _run_request(req_id: int) -> None:
    with SessionLocal() as session:
        request = session.get(RefreshRequest, req_id)
        if request is None:
            return
        server_id = request.server_id
    lock = _lock_for(server_id)
    if not lock.acquire(blocking=False):
        _reset_request(req_id)
        return
    try:
        jobs.execute_request(req_id)
    except Exception:  # noqa: BLE001
        log.exception("request %s crashed", req_id)
        _reset_request(req_id)
    finally:
        lock.release()


def _process_requests(session, pool: ThreadPoolExecutor) -> None:
    pending = session.scalars(
        select(RefreshRequest)
        .where(RefreshRequest.status == "pending")
        .order_by(RefreshRequest.requested_at)
        .limit(20)
    ).all()
    if not pending:
        return
    ids: list[int] = []
    for request in pending:
        request.status = "running"
        request.started_at = utcnow()
        ids.append(request.id)
    session.commit()
    for req_id in ids:
        pool.submit(_run_request, req_id)


def _schedule_due(session, pool: ThreadPoolExecutor, now) -> None:
    servers = session.scalars(select(Server).where(Server.enabled.is_(True))).all()
    if not servers:
        return
    last_rows = session.execute(
        select(PollRun.server_id, PollRun.kind, func.max(PollRun.started_at)).group_by(
            PollRun.server_id, PollRun.kind
        )
    ).all()
    last_runs = {(server_id, kind): started for server_id, kind, started in last_rows}
    with_snapshot = {
        row[0] for row in session.execute(select(Snapshot.server_id).distinct()).all()
    }

    for server in servers:
        due: list[tuple[str, int]] = [
            ("status", server.status_interval_s),
            ("metadata", server.metadata_interval_s),
        ]
        if server.id in with_snapshot:
            due.append(("counts", server.counts_interval_s))
        for kind, interval in due:
            last = last_runs.get((server.id, kind))
            if last is None or (now - last).total_seconds() >= interval:
                _submit_scheduled(pool, server.id, kind)


def main() -> None:
    settings = get_settings()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    log.info("worker starting db=%s tick=%ss", settings.db_path, settings.worker_tick)

    pool = ThreadPoolExecutor(max_workers=settings.max_workers, thread_name_prefix="fhir-job")
    last_prune = None
    try:
        while True:
            started = time.monotonic()
            try:
                with SessionLocal() as session:
                    now = utcnow()
                    _process_requests(session, pool)
                    _schedule_due(session, pool, now)
                    if last_prune is None or now - last_prune > timedelta(hours=24):
                        prune(
                            session,
                            now,
                            settings.raw_retention_days,
                            settings.hourly_retention_days,
                        )
                        session.commit()
                        last_prune = now
                        log.info("retention prune complete")
            except Exception:  # noqa: BLE001
                log.exception("worker loop iteration failed")
            elapsed = time.monotonic() - started
            time.sleep(max(0.0, settings.worker_tick - elapsed))
    except KeyboardInterrupt:
        log.info("worker stopping")
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
