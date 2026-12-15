from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from .models import (
    CountSweep,
    ResourceCount,
    ResourceCountDaily,
    ResourceCountHourly,
)


def _upsert_bucket(session: Session, model, server_id: int, rtype: str, bucket: datetime, count: int) -> None:
    stmt = sqlite_insert(model).values(
        server_id=server_id,
        type=rtype,
        bucket_start=bucket,
        count_last=count,
        count_min=count,
        count_max=count,
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=["server_id", "type", "bucket_start"],
        set_={
            "count_last": stmt.excluded.count_last,
            "count_min": func.min(model.count_min, stmt.excluded.count_min),
            "count_max": func.max(model.count_max, stmt.excluded.count_max),
        },
    )
    session.execute(stmt)


def upsert_rollups(
    session: Session,
    server_id: int,
    taken_at: datetime,
    counts: dict[str, int | None],
) -> None:
    hour = taken_at.replace(minute=0, second=0, microsecond=0)
    day = hour.replace(hour=0)
    for rtype, count in counts.items():
        if count is None:
            continue
        _upsert_bucket(session, ResourceCountHourly, server_id, rtype, hour, count)
        _upsert_bucket(session, ResourceCountDaily, server_id, rtype, day, count)


def prune(
    session: Session,
    now: datetime,
    raw_retention_days: int = 7,
    hourly_retention_days: int = 90,
) -> None:
    raw_cutoff = now - timedelta(days=raw_retention_days)
    hourly_cutoff = now - timedelta(days=hourly_retention_days)

    sweep_ids = select(CountSweep.id).where(CountSweep.taken_at < raw_cutoff)
    session.execute(delete(ResourceCount).where(ResourceCount.sweep_id.in_(sweep_ids)))
    session.execute(delete(CountSweep).where(CountSweep.taken_at < raw_cutoff))
    session.execute(
        delete(ResourceCountHourly).where(ResourceCountHourly.bucket_start < hourly_cutoff)
    )
