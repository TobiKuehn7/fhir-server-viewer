from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select

from fhirviewer.models import (
    CountSweep,
    ResourceCount,
    ResourceCountDaily,
    ResourceCountHourly,
    Server,
)
from fhirviewer.rollups import prune, upsert_rollups


def make_server(session, name: str = "test") -> Server:
    server = Server(name=name, base_url="https://example.test/baseR4")
    session.add(server)
    session.commit()
    return server


def test_rollups_keep_last_min_and_max(session) -> None:
    server = make_server(session)
    taken = datetime(2026, 1, 1, 10, 15)
    upsert_rollups(session, server.id, taken, {"Patient": 10, "Observation": None})
    upsert_rollups(session, server.id, taken + timedelta(minutes=10), {"Patient": 7})
    session.commit()

    hourly = session.scalars(select(ResourceCountHourly)).all()
    assert len(hourly) == 1
    row = hourly[0]
    assert row.type == "Patient"
    assert row.count_last == 7
    assert row.count_min == 7
    assert row.count_max == 10
    assert row.bucket_start == datetime(2026, 1, 1, 10, 0)

    daily = session.scalars(select(ResourceCountDaily)).all()
    assert len(daily) == 1
    assert daily[0].bucket_start == datetime(2026, 1, 1, 0, 0)


def test_prune_removes_raw_and_old_hourly_but_keeps_daily(session) -> None:
    server = make_server(session)
    now = datetime(2026, 3, 1, 12, 0)

    old_sweep = CountSweep(server_id=server.id, taken_at=now - timedelta(days=30))
    session.add(old_sweep)
    session.flush()
    session.add(
        ResourceCount(sweep_id=old_sweep.id, type="Patient", count=3, status="ok")
    )
    fresh_sweep = CountSweep(server_id=server.id, taken_at=now - timedelta(days=1))
    session.add(fresh_sweep)
    session.flush()
    session.add(
        ResourceCount(sweep_id=fresh_sweep.id, type="Patient", count=4, status="ok")
    )

    session.add(
        ResourceCountHourly(
            server_id=server.id,
            type="Patient",
            bucket_start=now - timedelta(days=120),
            count_last=1,
            count_min=1,
            count_max=1,
        )
    )
    session.add(
        ResourceCountDaily(
            server_id=server.id,
            type="Patient",
            bucket_start=now - timedelta(days=120),
            count_last=1,
            count_min=1,
            count_max=1,
        )
    )
    session.commit()

    prune(session, now, raw_retention_days=7, hourly_retention_days=90)
    session.commit()

    sweeps = session.scalars(select(CountSweep)).all()
    assert [sweep.id for sweep in sweeps] == [fresh_sweep.id]
    counts = session.scalars(select(ResourceCount)).all()
    assert len(counts) == 1
    assert counts[0].sweep_id == fresh_sweep.id
    assert session.scalars(select(ResourceCountHourly)).all() == []
    assert len(session.scalars(select(ResourceCountDaily)).all()) == 1
