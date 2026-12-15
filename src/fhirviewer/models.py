from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from .server_config import (
    DEFAULT_COUNTS_INTERVAL_S,
    DEFAULT_METADATA_INTERVAL_S,
    DEFAULT_STATUS_INTERVAL_S,
)
from .timeutil import utcnow


class Base(DeclarativeBase):
    pass


class Server(Base):
    __tablename__ = "servers"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    base_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    tags: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    auth_mode: Mapped[str] = mapped_column(String(20), nullable=False, default="none")
    auth_encrypted: Mapped[str | None] = mapped_column(Text)
    status_interval_s: Mapped[int] = mapped_column(
        Integer, nullable=False, default=DEFAULT_STATUS_INTERVAL_S
    )
    counts_interval_s: Mapped[int] = mapped_column(
        Integer, nullable=False, default=DEFAULT_COUNTS_INTERVAL_S
    )
    metadata_interval_s: Mapped[int] = mapped_column(
        Integer, nullable=False, default=DEFAULT_METADATA_INTERVAL_S
    )
    created_by: Mapped[str] = mapped_column(String(200), nullable=False, default="local")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class RefreshRequest(Base):
    __tablename__ = "refresh_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    server_id: Mapped[int] = mapped_column(
        ForeignKey("servers.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    requested_by: Mapped[str] = mapped_column(String(200), nullable=False, default="local")
    requested_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    error: Mapped[str | None] = mapped_column(Text)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON)

    __table_args__ = (Index("ix_refresh_requests_status", "status", "requested_at"),)


class PollRun(Base):
    __tablename__ = "poll_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    server_id: Mapped[int] = mapped_column(
        ForeignKey("servers.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    trigger: Mapped[str] = mapped_column(String(20), nullable=False, default="schedule")
    started_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    ok: Mapped[bool | None] = mapped_column(Boolean)
    http_status: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(Text)
    detail: Mapped[dict[str, Any] | None] = mapped_column(JSON)

    __table_args__ = (Index("ix_poll_runs_server_kind", "server_id", "kind", "started_at"),)


class Snapshot(Base):
    __tablename__ = "snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    server_id: Mapped[int] = mapped_column(
        ForeignKey("servers.id", ondelete="CASCADE"), nullable=False
    )
    poll_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("poll_runs.id", ondelete="SET NULL")
    )
    taken_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    fhir_version: Mapped[str | None] = mapped_column(String(40))
    software_name: Mapped[str | None] = mapped_column(String(200))
    software_version: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[str | None] = mapped_column(String(40))
    capability_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    etag: Mapped[str | None] = mapped_column(String(200))
    resource_type_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    __table_args__ = (Index("ix_snapshots_server_taken", "server_id", "taken_at"),)


class CapabilityBlob(Base):
    __tablename__ = "capability_blobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    server_id: Mapped[int] = mapped_column(
        ForeignKey("servers.id", ondelete="CASCADE"), nullable=False
    )
    hash: Mapped[str] = mapped_column(String(64), nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)

    __table_args__ = (UniqueConstraint("server_id", "hash", name="uq_capability_blob"),)


class CapabilityEvent(Base):
    __tablename__ = "capability_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    server_id: Mapped[int] = mapped_column(
        ForeignKey("servers.id", ondelete="CASCADE"), nullable=False
    )
    detected_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    old_hash: Mapped[str | None] = mapped_column(String(64))
    new_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    diff: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)

    __table_args__ = (Index("ix_capability_events_server", "server_id", "detected_at"),)


class CountSweep(Base):
    __tablename__ = "count_sweeps"

    id: Mapped[int] = mapped_column(primary_key=True)
    server_id: Mapped[int] = mapped_column(
        ForeignKey("servers.id", ondelete="CASCADE"), nullable=False
    )
    poll_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("poll_runs.id", ondelete="SET NULL")
    )
    snapshot_id: Mapped[int | None] = mapped_column(
        ForeignKey("snapshots.id", ondelete="SET NULL")
    )
    taken_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)

    __table_args__ = (Index("ix_count_sweeps_server_taken", "server_id", "taken_at"),)


class ResourceCount(Base):
    __tablename__ = "resource_counts"

    id: Mapped[int] = mapped_column(primary_key=True)
    sweep_id: Mapped[int] = mapped_column(
        ForeignKey("count_sweeps.id", ondelete="CASCADE"), nullable=False
    )
    type: Mapped[str] = mapped_column(String(80), nullable=False)
    count: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(30), nullable=False)

    __table_args__ = (Index("ix_resource_counts_sweep", "sweep_id", "type"),)


class ResourceCountHourly(Base):
    __tablename__ = "resource_counts_hourly"

    id: Mapped[int] = mapped_column(primary_key=True)
    server_id: Mapped[int] = mapped_column(
        ForeignKey("servers.id", ondelete="CASCADE"), nullable=False
    )
    type: Mapped[str] = mapped_column(String(80), nullable=False)
    bucket_start: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    count_last: Mapped[int] = mapped_column(Integer, nullable=False)
    count_min: Mapped[int] = mapped_column(Integer, nullable=False)
    count_max: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        UniqueConstraint("server_id", "type", "bucket_start", name="uq_hourly_bucket"),
        Index("ix_hourly_bucket", "bucket_start"),
    )


class ResourceCountDaily(Base):
    __tablename__ = "resource_counts_daily"

    id: Mapped[int] = mapped_column(primary_key=True)
    server_id: Mapped[int] = mapped_column(
        ForeignKey("servers.id", ondelete="CASCADE"), nullable=False
    )
    type: Mapped[str] = mapped_column(String(80), nullable=False)
    bucket_start: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    count_last: Mapped[int] = mapped_column(Integer, nullable=False)
    count_min: Mapped[int] = mapped_column(Integer, nullable=False)
    count_max: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        UniqueConstraint("server_id", "type", "bucket_start", name="uq_daily_bucket"),
        Index("ix_daily_bucket", "bucket_start"),
    )
