from __future__ import annotations

import gzip
import json
import logging
from contextlib import contextmanager
from typing import Any, Iterator

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..crypto import decrypt_json
from ..db import SessionLocal
from ..fhir import (
    AuthConfig,
    FhirClient,
    capability_hash,
    diff_capabilities,
    normalize_capability,
    searchable_types,
)
from ..models import (
    CapabilityBlob,
    CapabilityEvent,
    CountSweep,
    PollRun,
    RefreshRequest,
    ResourceCount,
    Server,
    Snapshot,
)
from ..rollups import upsert_rollups
from ..settings import get_settings
from ..timeutil import utcnow

log = logging.getLogger(__name__)


@contextmanager
def _client(server: Server) -> Iterator[FhirClient]:
    payload = decrypt_json(server.auth_encrypted) if server.auth_encrypted else {"mode": "none"}
    client = FhirClient(server.base_url, AuthConfig.from_payload(payload))
    try:
        yield client
    finally:
        client.close()


def _start_run(session: Session, server_id: int, kind: str, trigger: str) -> PollRun:
    run = PollRun(server_id=server_id, kind=kind, trigger=trigger, started_at=utcnow())
    session.add(run)
    session.commit()
    return run


def _finish_run(session: Session, run: PollRun) -> None:
    run.finished_at = utcnow()
    session.commit()


def run_status(session: Session, server_id: int, trigger: str = "schedule") -> PollRun:
    run = _start_run(session, server_id, "status", trigger)
    try:
        server = session.get(Server, server_id)
        if server is None:
            raise RuntimeError("server no longer exists")
        with _client(server) as client:
            probe = client.probe()
        run.ok = probe.ok
        run.http_status = probe.http_status
        run.latency_ms = probe.latency_ms
        run.error = probe.error
        run.detail = {"fallback": probe.fallback}
    except Exception as exc:  # noqa: BLE001 - a failed job must be recorded, not raised
        log.exception("status job failed for server %s", server_id)
        run.ok = False
        run.error = str(exc)[:500]
    finally:
        _finish_run(session, run)
    return run


def _blob_for(session: Session, server_id: int, chash: str) -> CapabilityBlob | None:
    return session.scalars(
        select(CapabilityBlob)
        .where(CapabilityBlob.server_id == server_id, CapabilityBlob.hash == chash)
        .limit(1)
    ).first()


def _normalized_from_blob(blob: CapabilityBlob) -> dict[str, Any]:
    document = json.loads(gzip.decompress(blob.data))
    return normalize_capability(document)


def run_metadata(session: Session, server_id: int, trigger: str = "schedule") -> PollRun:
    run = _start_run(session, server_id, "metadata", trigger)
    try:
        server = session.get(Server, server_id)
        if server is None:
            raise RuntimeError("server no longer exists")
        latest = session.scalars(
            select(Snapshot)
            .where(Snapshot.server_id == server_id)
            .order_by(Snapshot.taken_at.desc(), Snapshot.id.desc())
            .limit(1)
        ).first()
        etag = latest.etag if latest is not None else None
        with _client(server) as client:
            result = client.fetch_metadata(etag=etag)

        run.http_status = result.http_status
        run.latency_ms = result.latency_ms
        if result.not_modified:
            run.ok = True
            run.detail = {"not_modified": True}
            return run

        document = result.document or {}
        normalized = normalize_capability(document)
        chash = capability_hash(normalized)
        blob = _blob_for(session, server_id, chash)
        if blob is None:
            blob = CapabilityBlob(
                server_id=server_id,
                hash=chash,
                fetched_at=utcnow(),
                data=gzip.compress(json.dumps(document).encode("utf-8")),
            )
            session.add(blob)
            session.flush()

        changed = latest is not None and latest.capability_hash != chash
        if changed and latest is not None:
            previous_blob = _blob_for(session, server_id, latest.capability_hash)
            old_normalized = (
                _normalized_from_blob(previous_blob) if previous_blob is not None else None
            )
            diff = diff_capabilities(old_normalized, normalized)
            if diff.changes:
                session.add(
                    CapabilityEvent(
                        server_id=server_id,
                        detected_at=utcnow(),
                        old_hash=latest.capability_hash,
                        new_hash=chash,
                        summary=diff.summary,
                        diff=diff.changes,
                    )
                )

        software = normalized.get("software") or {}
        session.add(
            Snapshot(
                server_id=server_id,
                poll_run_id=run.id,
                taken_at=utcnow(),
                fhir_version=normalized.get("fhirVersion"),
                software_name=software.get("name"),
                software_version=software.get("version"),
                status=normalized.get("status"),
                capability_hash=chash,
                etag=result.etag,
                resource_type_count=len(normalized.get("resources") or {}),
            )
        )
        run.ok = True
        run.detail = {
            "capability_hash": chash,
            "resource_types": len(normalized.get("resources") or {}),
            "changed": bool(changed),
            "first_snapshot": latest is None,
        }
    except Exception as exc:  # noqa: BLE001
        log.exception("metadata job failed for server %s", server_id)
        run.ok = False
        run.error = str(exc)[:500]
    finally:
        _finish_run(session, run)
    return run


def run_counts(session: Session, server_id: int, trigger: str = "schedule") -> PollRun:
    run = _start_run(session, server_id, "counts", trigger)
    try:
        server = session.get(Server, server_id)
        if server is None:
            raise RuntimeError("server no longer exists")

        snapshot = session.scalars(
            select(Snapshot)
            .where(Snapshot.server_id == server_id)
            .order_by(Snapshot.taken_at.desc(), Snapshot.id.desc())
            .limit(1)
        ).first()
        if snapshot is None:
            run_metadata(session, server_id, trigger)
            snapshot = session.scalars(
                select(Snapshot)
                .where(Snapshot.server_id == server_id)
                .order_by(Snapshot.taken_at.desc(), Snapshot.id.desc())
                .limit(1)
            ).first()
        if snapshot is None:
            raise RuntimeError("no CapabilityStatement available; metadata refresh failed")

        blob = _blob_for(session, server_id, snapshot.capability_hash)
        if blob is None:
            raise RuntimeError("capability document missing for latest snapshot")
        normalized = _normalized_from_blob(blob)
        types = searchable_types(normalized)
        if not types:
            raise RuntimeError("CapabilityStatement lists no searchable resource types")

        settings = get_settings()
        with _client(server) as client:
            results = client.count_all(types, concurrency=settings.concurrency)

        sweep = CountSweep(
            server_id=server_id,
            poll_run_id=run.id,
            snapshot_id=snapshot.id,
            taken_at=utcnow(),
        )
        session.add(sweep)
        session.flush()

        rows = [
            ResourceCount(
                sweep_id=sweep.id,
                type=rtype,
                count=result.count,
                status=result.status,
            )
            for rtype, result in results.items()
        ]
        session.add_all(rows)
        upsert_rollups(session, server_id, sweep.taken_at, {r.type: r.count for r in rows})

        stats: dict[str, int] = {}
        for result in results.values():
            stats[result.status] = stats.get(result.status, 0) + 1
        failed = sum(stats.get(key, 0) for key in ("error", "timeout", "unsupported", "partial"))
        run.detail = {"types": len(types), **stats, "failed": failed, "sweep_id": sweep.id}
        run.ok = stats.get("ok", 0) > 0
        if not run.ok:
            run.error = f"all {len(types)} resource counts failed"
        elif failed:
            run.error = f"{failed} of {len(types)} types could not be counted exactly"
    except Exception as exc:  # noqa: BLE001
        log.exception("counts job failed for server %s", server_id)
        run.ok = False
        run.error = str(exc)[:500]
    finally:
        _finish_run(session, run)
    return run


def run_test(session: Session, server_id: int, trigger: str = "manual") -> PollRun:
    run = _start_run(session, server_id, "test", trigger)
    try:
        server = session.get(Server, server_id)
        if server is None:
            raise RuntimeError("server no longer exists")
        with _client(server) as client:
            probe = client.probe()
            run.http_status = probe.http_status
            run.latency_ms = probe.latency_ms
            if not probe.ok:
                raise RuntimeError(probe.error or "connection failed")
            metadata = client.fetch_metadata()
            if metadata.not_modified:
                run.ok = True
                run.detail = {"not_modified": True}
                return run
            document = metadata.document or {}
            normalized = normalize_capability(document)
            software = normalized.get("software") or {}
            run.ok = True
            run.detail = {
                "fhirVersion": normalized.get("fhirVersion"),
                "software": software.get("name"),
                "softwareVersion": software.get("version"),
                "status": normalized.get("status"),
                "resourceTypes": len(normalized.get("resources") or {}),
                "latencyMs": probe.latency_ms,
            }
    except Exception as exc:  # noqa: BLE001
        run.ok = False
        run.error = str(exc)[:500]
    finally:
        _finish_run(session, run)
    return run


def run_full(session: Session, server_id: int, trigger: str = "manual") -> dict[str, Any]:
    metadata = run_metadata(session, server_id, trigger)
    counts = run_counts(session, server_id, trigger)
    status = run_status(session, server_id, trigger)
    return {
        "metadata_ok": metadata.ok,
        "counts_ok": counts.ok,
        "status_ok": status.ok,
        "counts_run_id": counts.id,
    }


def execute_request(req_id: int) -> None:
    with SessionLocal() as session:
        request = session.get(RefreshRequest, req_id)
        if request is None:
            return
        server_id = request.server_id
        kind = request.kind
        try:
            if kind == "status":
                result: dict[str, Any] = {"run_id": run_status(session, server_id, "manual").id}
            elif kind == "metadata":
                result = {"run_id": run_metadata(session, server_id, "manual").id}
            elif kind == "counts":
                result = {"run_id": run_counts(session, server_id, "manual").id}
            elif kind == "test":
                run = run_test(session, server_id, "manual")
                result = dict(run.detail or {})
                if not run.ok:
                    raise RuntimeError(run.error or "connection test failed")
            elif kind == "full":
                result = run_full(session, server_id, "manual")
            else:
                raise RuntimeError(f"unknown request kind {kind!r}")
            request.status = "done"
            request.result = result
        except Exception as exc:  # noqa: BLE001
            log.exception("request %s failed", req_id)
            request.status = "error"
            request.error = str(exc)[:500]
        finally:
            request.finished_at = utcnow()
            session.commit()
