from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    db_path: str
    secret_key: str
    tz: str
    concurrency: int
    request_timeout: float
    status_timeout: float
    worker_tick: float
    max_workers: int
    user_agent: str
    raw_retention_days: int
    hourly_retention_days: int


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings(
        db_path=os.environ.get("FHIRVIEWER_DB", "data/fhirviewer.db"),
        secret_key=os.environ.get("FHIRVIEWER_SECRET_KEY", ""),
        tz=os.environ.get("FHIRVIEWER_TZ", "UTC"),
        concurrency=max(1, _int("FHIRVIEWER_CONCURRENCY", 4)),
        request_timeout=_float("FHIRVIEWER_REQUEST_TIMEOUT", 20.0),
        status_timeout=_float("FHIRVIEWER_STATUS_TIMEOUT", 10.0),
        worker_tick=_float("FHIRVIEWER_WORKER_TICK", 2.0),
        max_workers=max(2, _int("FHIRVIEWER_WORKERS", 8)),
        user_agent=os.environ.get("FHIRVIEWER_USER_AGENT", "fhir-server-viewer/0.1"),
        raw_retention_days=_int("FHIRVIEWER_RAW_RETENTION_DAYS", 7),
        hourly_retention_days=_int("FHIRVIEWER_HOURLY_RETENTION_DAYS", 90),
    )
