from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from fhirviewer.fhir import normalize_capability
from fhirviewer.models import (
    CapabilityBlob,
    CapabilityEvent,
    CountSweep,
    PollRun,
    ResourceCount,
    ResourceCountDaily,
    ResourceCountHourly,
    Server,
    Snapshot,
)
from fhirviewer.timeutil import utcnow

_NORMALIZED_CACHE: dict[tuple[int, str], dict[str, Any]] = {}


def latest_run(
    session: Session,
    server_id: int,
    kind: str | None = None,
    ok_only: bool = False,
) -> PollRun | None:
    query = select(PollRun).where(PollRun.server_id == server_id)
    if kind is not None:
        query = query.where(PollRun.kind == kind)
    if ok_only:
        query = query.where(PollRun.ok.is_(True))
    return session.scalars(
        query.order_by(PollRun.started_at.desc(), PollRun.id.desc()).limit(1)
    ).first()


def latest_snapshot(session: Session, server_id: int) -> Snapshot | None:
    return session.scalars(
        select(Snapshot)
        .where(Snapshot.server_id == server_id)
        .order_by(Snapshot.taken_at.desc(), Snapshot.id.desc())
        .limit(1)
    ).first()


def latest_sweep(session: Session, server_id: int) -> CountSweep | None:
    return session.scalars(
        select(CountSweep)
        .where(CountSweep.server_id == server_id)
        .order_by(CountSweep.taken_at.desc(), CountSweep.id.desc())
        .limit(1)
    ).first()


def previous_sweep(session: Session, server_id: int) -> CountSweep | None:
    return session.scalars(
        select(CountSweep)
        .where(CountSweep.server_id == server_id)
        .order_by(CountSweep.taken_at.desc(), CountSweep.id.desc())
        .offset(1)
        .limit(1)
    ).first()


def delta_baseline_sweep(
    session: Session, server_id: int, hours: int = 24
) -> CountSweep | None:
    cutoff = utcnow() - timedelta(hours=hours)
    return session.scalars(
        select(CountSweep)
        .where(CountSweep.server_id == server_id, CountSweep.taken_at <= cutoff)
        .order_by(CountSweep.taken_at.desc(), CountSweep.id.desc())
        .limit(1)
    ).first()


def count_rows(session: Session, sweep_id: int) -> list[ResourceCount]:
    return list(
        session.scalars(
            select(ResourceCount)
            .where(ResourceCount.sweep_id == sweep_id)
            .order_by(ResourceCount.type)
        )
    )


def count_map(session: Session, sweep_id: int | None) -> dict[str, int | None]:
    if sweep_id is None:
        return {}
    return {row.type: row.count for row in count_rows(session, sweep_id)}


def _blob(session: Session, server_id: int, chash: str) -> CapabilityBlob | None:
    return session.scalars(
        select(CapabilityBlob)
        .where(CapabilityBlob.server_id == server_id, CapabilityBlob.hash == chash)
        .limit(1)
    ).first()


def normalized_capability(
    session: Session, server_id: int, chash: str
) -> dict[str, Any] | None:
    key = (server_id, chash)
    cached = _NORMALIZED_CACHE.get(key)
    if cached is not None:
        return cached
    blob = _blob(session, server_id, chash)
    if blob is None:
        return None
    import gzip
    import json

    document = json.loads(gzip.decompress(blob.data))
    normalized = normalize_capability(document)
    _NORMALIZED_CACHE[key] = normalized
    while len(_NORMALIZED_CACHE) > 16:
        _NORMALIZED_CACHE.pop(next(iter(_NORMALIZED_CACHE)))
    return normalized


def raw_capability(session: Session, server_id: int, chash: str) -> bytes | None:
    blob = _blob(session, server_id, chash)
    if blob is None:
        return None
    import gzip
    import json

    document = json.loads(gzip.decompress(blob.data))
    return json.dumps(document, indent=2).encode("utf-8")


def events(session: Session, server_id: int, limit: int = 50) -> list[CapabilityEvent]:
    return list(
        session.scalars(
            select(CapabilityEvent)
            .where(CapabilityEvent.server_id == server_id)
            .order_by(CapabilityEvent.detected_at.desc(), CapabilityEvent.id.desc())
            .limit(limit)
        )
    )


def recent_polls(session: Session, server_id: int, limit: int = 50) -> list[PollRun]:
    return list(
        session.scalars(
            select(PollRun)
            .where(PollRun.server_id == server_id)
            .order_by(PollRun.started_at.desc(), PollRun.id.desc())
            .limit(limit)
        )
    )


def type_trend(
    session: Session, server_id: int, rtype: str, window: str
) -> list[tuple[datetime, int]]:
    if window == "24h":
        cutoff = utcnow() - timedelta(days=1)
        rows = session.execute(
            select(CountSweep.taken_at, ResourceCount.count)
            .join(CountSweep, ResourceCount.sweep_id == CountSweep.id)
            .where(
                CountSweep.server_id == server_id,
                ResourceCount.type == rtype,
                ResourceCount.count.is_not(None),
                CountSweep.taken_at >= cutoff,
            )
            .order_by(CountSweep.taken_at)
        ).all()
        return [(taken_at, count) for taken_at, count in rows]
    if window == "7d":
        cutoff = utcnow() - timedelta(days=7)
        rows = session.execute(
            select(CountSweep.taken_at, ResourceCount.count)
            .join(CountSweep, ResourceCount.sweep_id == CountSweep.id)
            .where(
                CountSweep.server_id == server_id,
                ResourceCount.type == rtype,
                ResourceCount.count.is_not(None),
                CountSweep.taken_at >= cutoff,
            )
            .order_by(CountSweep.taken_at)
        ).all()
        return [(taken_at, count) for taken_at, count in rows]
    if window == "90d":
        rows = session.execute(
            select(ResourceCountHourly.bucket_start, ResourceCountHourly.count_last)
            .where(
                ResourceCountHourly.server_id == server_id,
                ResourceCountHourly.type == rtype,
            )
            .order_by(ResourceCountHourly.bucket_start)
        ).all()
        return [(bucket, count) for bucket, count in rows]
    rows = session.execute(
        select(ResourceCountDaily.bucket_start, ResourceCountDaily.count_last)
        .where(
            ResourceCountDaily.server_id == server_id,
            ResourceCountDaily.type == rtype,
        )
        .order_by(ResourceCountDaily.bucket_start)
    ).all()
    return [(bucket, count) for bucket, count in rows]


def server_types(session: Session, sweep_id: int | None) -> list[str]:
    if sweep_id is None:
        return []
    return [row.type for row in count_rows(session, sweep_id)]


class ServerOverview:
    def __init__(self, server: Server) -> None:
        self.server = server
        self.status = "pending"
        self.last_status: PollRun | None = None
        self.last_ok: PollRun | None = None
        self.last_poll: PollRun | None = None
        self.last_error: PollRun | None = None
        self.sweep: CountSweep | None = None
        self.total_count: int | None = None
        self.resource_types = 0
        self.failed_types = 0
        self.fhir_version: str | None = None
        self.software: str | None = None
        self.latest_snapshot: Snapshot | None = None


def server_overview(session: Session, server: Server) -> ServerOverview:
    view = ServerOverview(server)
    view.last_status = latest_run(session, server.id, "status")
    view.last_ok = latest_run(session, server.id, ok_only=True)
    view.last_poll = latest_run(session, server.id)
    failed = session.scalars(
        select(PollRun)
        .where(PollRun.server_id == server.id, PollRun.ok.is_(False))
        .order_by(PollRun.started_at.desc(), PollRun.id.desc())
        .limit(1)
    ).first()
    view.last_error = failed
    view.sweep = latest_sweep(session, server.id)
    view.latest_snapshot = latest_snapshot(session, server.id)
    if view.latest_snapshot is not None:
        view.fhir_version = view.latest_snapshot.fhir_version
        software = view.latest_snapshot.software_name or ""
        version = view.latest_snapshot.software_version or ""
        view.software = " ".join(part for part in (software, version) if part) or None
    if view.sweep is not None:
        rows = count_rows(session, view.sweep.id)
        view.resource_types = len(rows)
        counts = [row.count for row in rows if row.count is not None]
        view.total_count = sum(counts) if counts else None
        view.failed_types = sum(1 for row in rows if row.status not in ("ok", "partial"))
    if not server.enabled:
        view.status = "disabled"
    elif view.last_status is None:
        view.status = "pending"
    elif view.last_status.ok:
        view.status = "up"
    else:
        view.status = "down"
    return view


def all_tags(servers: list[Server]) -> list[str]:
    tags: set[str] = set()
    for server in servers:
        tags.update(server.tags or [])
    return sorted(tags)
