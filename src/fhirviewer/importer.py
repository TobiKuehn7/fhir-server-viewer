from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from .crypto import encrypt_json
from .models import RefreshRequest, Server
from .server_config import (
    AUTH_FIELDS,
    AUTH_MODES,
    DEFAULT_COUNTS_INTERVAL_S,
    DEFAULT_METADATA_INTERVAL_S,
    DEFAULT_STATUS_INTERVAL_S,
    INTERVAL_BOUNDS_S,
)
from .timeutil import utcnow

SERVER_FIELDS = {
    "name",
    "base_url",
    "tags",
    "enabled",
    "status_interval_s",
    "counts_interval_s",
    "metadata_interval_s",
    "auth",
}

CSV_COLUMNS = [
    "name",
    "base_url",
    "tags",
    "enabled",
    "status_interval_s",
    "counts_interval_s",
    "metadata_interval_s",
    "auth_mode",
    "username",
    "password",
    "token",
    "headers",
]


class ImportValidationError(ValueError):
    pass


@dataclass(frozen=True)
class ImportIssue:
    label: str
    message: str
    name: str = ""
    base_url: str = ""


@dataclass(frozen=True)
class ImportRow:
    label: str
    name: str
    base_url: str
    tags: list[str]
    enabled: bool
    status_interval_s: int
    counts_interval_s: int
    metadata_interval_s: int
    auth_mode: str
    auth: dict[str, Any]


@dataclass
class ImportPreview:
    valid: list[ImportRow] = field(default_factory=list)
    invalid: list[ImportIssue] = field(default_factory=list)
    duplicates: list[ImportIssue] = field(default_factory=list)
    file_error: str | None = None


@dataclass
class ImportResult:
    imported_ids: list[int] = field(default_factory=list)
    skipped: list[ImportIssue] = field(default_factory=list)


def normalize_base_url(value: str) -> str:
    return value.strip().rstrip("/")


def parse_import_file(
    filename: str,
    content: bytes,
    existing_base_urls: Iterable[str] = (),
) -> ImportPreview:
    preview = ImportPreview()
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        preview.file_error = "The file must be UTF-8 encoded."
        return preview

    suffix = Path(filename).suffix.lower()
    if suffix == ".json":
        _parse_json(text, preview, existing_base_urls)
    elif suffix == ".csv":
        _parse_csv(text, preview, existing_base_urls)
    else:
        preview.file_error = "Only .json and .csv files are supported."
    return preview


def _parse_json(
    text: str, preview: ImportPreview, existing_base_urls: Iterable[str]
) -> None:
    try:
        document = json.loads(text)
    except json.JSONDecodeError as exc:
        preview.file_error = f"Invalid JSON: {exc.msg} (line {exc.lineno})."
        return

    if not isinstance(document, dict):
        preview.file_error = 'JSON must be an object with a "servers" array.'
        return

    unknown = sorted(set(document) - {"servers"})
    if unknown:
        preview.file_error = f'Unknown top-level field(s): {", ".join(unknown)}.'
        return

    servers = document.get("servers")
    if not isinstance(servers, list):
        preview.file_error = 'JSON must contain a "servers" array.'
        return
    if not servers:
        preview.file_error = "The import file contains no servers."
        return

    seen = {normalize_base_url(url) for url in existing_base_urls}
    for index, item in enumerate(servers, start=1):
        _add_item(preview, item, f"Server {index}", seen)


def _parse_csv(
    text: str, preview: ImportPreview, existing_base_urls: Iterable[str]
) -> None:
    try:
        reader = csv.DictReader(io.StringIO(text), strict=True)
        fieldnames = reader.fieldnames
    except csv.Error as exc:
        preview.file_error = f"Invalid CSV: {exc}."
        return

    if not fieldnames:
        preview.file_error = "CSV must include a header row."
        return

    headers = [(name or "").strip() for name in fieldnames]
    if len(headers) != len(set(headers)):
        preview.file_error = "CSV contains duplicate column names."
        return

    missing = sorted(set(CSV_COLUMNS) - set(headers))
    unknown = sorted(set(headers) - set(CSV_COLUMNS))
    if missing or unknown:
        parts = []
        if missing:
            parts.append(f"missing columns: {', '.join(missing)}")
        if unknown:
            parts.append(f"unknown columns: {', '.join(unknown)}")
        preview.file_error = "CSV header mismatch (" + "; ".join(parts) + ")."
        return

    seen = {normalize_base_url(url) for url in existing_base_urls}
    try:
        for raw_row in reader:
            if None in raw_row:
                preview.invalid.append(
                    ImportIssue(
                        f"Row {reader.line_num}",
                        "Too many values for the header row.",
                    )
                )
                continue
            values = {
                (key or "").strip(): (value or "") for key, value in raw_row.items()
            }
            if not any(value.strip() for value in values.values()):
                continue
            label = f"Row {reader.line_num}"
            try:
                item = _csv_item(values)
            except ImportValidationError as exc:
                preview.invalid.append(ImportIssue(label, str(exc)))
                continue
            _add_item(preview, item, label, seen)
    except csv.Error as exc:
        preview.file_error = f"Invalid CSV: {exc}."
        preview.valid.clear()
        preview.invalid.clear()
        preview.duplicates.clear()


def _csv_item(values: Mapping[str, str]) -> dict[str, Any]:
    auth_mode = values.get("auth_mode", "").strip().lower() or "none"
    auth: dict[str, Any] = {"mode": auth_mode}
    if values.get("username", "").strip():
        auth["username"] = values["username"].strip()
    if values.get("password", ""):
        auth["password"] = values["password"]
    if values.get("token", ""):
        auth["token"] = values["token"]
    headers_text = values.get("headers", "").strip()
    if headers_text:
        try:
            auth["headers"] = json.loads(headers_text)
        except json.JSONDecodeError as exc:
            raise ImportValidationError(
                "headers must be a JSON object, e.g. {\"X-API-Key\":\"abc\"}."
            ) from exc

    return {
        "name": values.get("name", ""),
        "base_url": values.get("base_url", ""),
        "tags": [tag for tag in values.get("tags", "").split(";")],
        "enabled": values.get("enabled", ""),
        "status_interval_s": _csv_interval(values, "status_interval_s"),
        "counts_interval_s": _csv_interval(values, "counts_interval_s"),
        "metadata_interval_s": _csv_interval(values, "metadata_interval_s"),
        "auth": auth,
    }


def _csv_interval(values: Mapping[str, str], field_name: str) -> int | None:
    text = values.get(field_name, "").strip()
    if not text:
        return None
    try:
        return int(text)
    except ValueError as exc:
        raise ImportValidationError(f"{field_name} must be an integer.") from exc


def _add_item(
    preview: ImportPreview, item: Any, label: str, seen: set[str]
) -> None:
    try:
        row = _validate_item(item, label)
    except ImportValidationError as exc:
        name, base_url = _identifying_fields(item)
        preview.invalid.append(
            ImportIssue(label, str(exc), name=name, base_url=base_url)
        )
        return

    normalized = normalize_base_url(row.base_url)
    if normalized in seen:
        preview.duplicates.append(
            ImportIssue(
                label,
                f"Duplicate base URL: {row.base_url}",
                name=row.name,
                base_url=row.base_url,
            )
        )
        return
    seen.add(normalized)
    preview.valid.append(row)


def _identifying_fields(item: Any) -> tuple[str, str]:
    """Non-secret fields that help identify an invalid row in the preview."""
    if not isinstance(item, Mapping):
        return "", ""
    name = item.get("name")
    base_url = item.get("base_url")
    return (
        name.strip() if isinstance(name, str) else "",
        base_url.strip() if isinstance(base_url, str) else "",
    )


def _validate_item(item: Any, label: str) -> ImportRow:
    if not isinstance(item, Mapping):
        raise ImportValidationError("Each server must be an object.")

    unknown = sorted(set(item) - SERVER_FIELDS)
    if unknown:
        raise ImportValidationError(
            f"Unknown field(s): {', '.join(unknown)}."
        )

    name = _text(item.get("name"), "name", max_length=200)
    if not name:
        raise ImportValidationError("name is required.")

    base_url = _text(item.get("base_url"), "base_url", max_length=1000)
    if not base_url:
        raise ImportValidationError("base_url is required.")
    parsed = urlparse(base_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ImportValidationError("base_url must be an absolute http(s) URL.")

    tags = _tags(item.get("tags"))
    enabled = _enabled(item.get("enabled"))
    status_interval_s = _interval(
        item.get("status_interval_s"),
        "status_interval_s",
        DEFAULT_STATUS_INTERVAL_S,
    )
    counts_interval_s = _interval(
        item.get("counts_interval_s"),
        "counts_interval_s",
        DEFAULT_COUNTS_INTERVAL_S,
    )
    metadata_interval_s = _interval(
        item.get("metadata_interval_s"),
        "metadata_interval_s",
        DEFAULT_METADATA_INTERVAL_S,
    )
    auth = _auth(item.get("auth"))

    return ImportRow(
        label=label,
        name=name,
        base_url=normalize_base_url(base_url),
        tags=tags,
        enabled=enabled,
        status_interval_s=status_interval_s,
        counts_interval_s=counts_interval_s,
        metadata_interval_s=metadata_interval_s,
        auth_mode=str(auth["mode"]),
        auth=auth,
    )


def _text(value: Any, field_name: str, max_length: int) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ImportValidationError(f"{field_name} must be a string.")
    text = value.strip()
    if len(text) > max_length:
        raise ImportValidationError(
            f"{field_name} must be at most {max_length} characters."
        )
    return text


def _tags(value: Any) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ImportValidationError("tags must be an array of strings.")
    tags: list[str] = []
    for tag in value:
        if not isinstance(tag, str):
            raise ImportValidationError("tags must be an array of strings.")
        text = tag.strip()
        if text and text not in tags:
            tags.append(text)
    return tags


def _enabled(value: Any) -> bool:
    if value is None or value == "":
        return True
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered == "true":
            return True
        if lowered == "false":
            return False
    raise ImportValidationError("enabled must be true or false.")


def _interval(value: Any, field_name: str, default: int) -> int:
    if value is None or value == "":
        return default
    if isinstance(value, bool) or not isinstance(value, int):
        raise ImportValidationError(f"{field_name} must be an integer.")
    low, high = INTERVAL_BOUNDS_S[field_name]
    if not low <= value <= high:
        raise ImportValidationError(
            f"{field_name} must be between {low} and {high} seconds."
        )
    if value % 60:
        raise ImportValidationError(
            f"{field_name} must be a whole number of minutes."
        )
    return value


def _auth(value: Any) -> dict[str, Any]:
    if value is None:
        return {"mode": "none"}
    if not isinstance(value, Mapping):
        raise ImportValidationError("auth must be an object.")

    if "mode" not in value:
        raise ImportValidationError("auth.mode is required.")
    mode = value.get("mode")
    if not isinstance(mode, str):
        raise ImportValidationError("auth.mode must be a string.")
    mode = mode.strip().lower()
    if mode not in AUTH_MODES:
        raise ImportValidationError(
            f"Unknown auth mode {mode!r}; expected one of {', '.join(AUTH_MODES)}."
        )

    extra = sorted(set(value) - AUTH_FIELDS[mode])
    if extra:
        raise ImportValidationError(
            f"auth mode {mode!r} does not accept: {', '.join(extra)}."
        )

    if mode == "none":
        return {"mode": "none"}

    if mode == "basic":
        username = _credential(value.get("username"), "auth.username")
        password = _credential(value.get("password"), "auth.password", strip=False)
        return {"mode": "basic", "username": username, "password": password}

    if mode == "bearer":
        token = _credential(value.get("token"), "auth.token", strip=False)
        return {"mode": "bearer", "token": token}

    headers = value.get("headers")
    if not isinstance(headers, Mapping) or not headers:
        raise ImportValidationError("auth.headers must be a non-empty object.")
    parsed_headers: dict[str, str] = {}
    for key, header_value in headers.items():
        if not isinstance(key, str) or not isinstance(header_value, str):
            raise ImportValidationError("auth.headers must map strings to strings.")
        name = key.strip()
        if not name or not header_value.strip():
            raise ImportValidationError("auth.headers must not contain empty values.")
        parsed_headers[name] = header_value.strip()
    return {"mode": "headers", "headers": parsed_headers}


def _credential(value: Any, field_name: str, strip: bool = True) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ImportValidationError(f"{field_name} is required.")
    return value.strip() if strip else value


def import_servers(session: Session, rows: Iterable[ImportRow]) -> ImportResult:
    existing = {
        normalize_base_url(url)
        for url in session.scalars(select(Server.base_url)).all()
    }
    result = ImportResult()

    for row in rows:
        normalized = normalize_base_url(row.base_url)
        if normalized in existing:
            result.skipped.append(
                ImportIssue(
                    row.label,
                    f"Duplicate base URL: {row.base_url}",
                    name=row.name,
                    base_url=row.base_url,
                )
            )
            continue

        server = Server(
            name=row.name,
            base_url=row.base_url,
            tags=row.tags,
            enabled=row.enabled,
            auth_mode=row.auth_mode,
            auth_encrypted=(
                encrypt_json(row.auth) if row.auth_mode != "none" else None
            ),
            status_interval_s=row.status_interval_s,
            counts_interval_s=row.counts_interval_s,
            metadata_interval_s=row.metadata_interval_s,
            created_by="local",
        )
        session.add(server)
        session.flush()
        if row.enabled:
            session.add(
                RefreshRequest(
                    server_id=server.id,
                    kind="full",
                    status="pending",
                    requested_by="ui",
                    requested_at=utcnow(),
                )
            )
        existing.add(normalized)
        result.imported_ids.append(server.id)

    try:
        # Commit once so the whole batch is atomic. commit_with_retry would roll
        # back the pending rows before retrying, reporting a false success.
        session.commit()
    except Exception:
        session.rollback()
        raise
    return result


def csv_template() -> str:
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=CSV_COLUMNS)
    writer.writeheader()
    writer.writerow(
        {
            "name": "Example HAPI",
            "base_url": "https://hapi.fhir.org/baseR4",
            "tags": "public;test",
            "enabled": "true",
            "status_interval_s": "120",
            "counts_interval_s": "600",
            "metadata_interval_s": "3600",
            "auth_mode": "none",
        }
    )
    return output.getvalue()


def json_template() -> str:
    return (
        json.dumps(
            {
                "servers": [
                    {
                        "name": "Example HAPI",
                        "base_url": "https://hapi.fhir.org/baseR4",
                        "tags": ["public", "test"],
                        "enabled": True,
                        "status_interval_s": 120,
                        "counts_interval_s": 600,
                        "metadata_interval_s": 3600,
                        "auth": {"mode": "none"},
                    }
                ]
            },
            indent=2,
        )
        + "\n"
    )
