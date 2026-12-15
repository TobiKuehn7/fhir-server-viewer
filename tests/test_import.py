from __future__ import annotations

import json

import pytest
from sqlalchemy import select

from fhirviewer.crypto import decrypt_json
from fhirviewer.importer import (
    csv_template,
    import_servers,
    json_template,
    parse_import_file,
)
from fhirviewer.models import RefreshRequest, Server


def json_file(*servers: dict) -> bytes:
    return json.dumps({"servers": list(servers)}).encode("utf-8")


def csv_file(rows: list[dict[str, str]], columns: list[str] | None = None) -> bytes:
    columns = columns or [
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
    lines = [",".join(columns)]
    for row in rows:
        lines.append(",".join(row.get(column, "") for column in columns))
    return "\n".join(lines).encode("utf-8")


def test_json_minimal_server_uses_defaults() -> None:
    preview = parse_import_file(
        "servers.json",
        json_file({"name": "HAPI", "base_url": "https://hapi.test/baseR4/"}),
    )

    assert preview.file_error is None
    assert preview.invalid == []
    assert preview.duplicates == []
    assert len(preview.valid) == 1
    row = preview.valid[0]
    assert row.name == "HAPI"
    assert row.base_url == "https://hapi.test/baseR4"
    assert row.tags == []
    assert row.enabled is True
    assert row.auth_mode == "none"
    assert row.auth == {"mode": "none"}
    assert row.status_interval_s == 120
    assert row.counts_interval_s == 600
    assert row.metadata_interval_s == 3600


def test_json_prefers_explicit_fields_and_auth() -> None:
    preview = parse_import_file(
        "servers.json",
        json_file(
            {
                "name": "Secure",
                "base_url": "https://secure.test/fhir",
                "tags": ["prod", "eu", "prod"],
                "enabled": False,
                "status_interval_s": 300,
                "counts_interval_s": 900,
                "metadata_interval_s": 7200,
                "auth": {"mode": "bearer", "token": "secret-token"},
            }
        ),
    )

    assert len(preview.valid) == 1
    row = preview.valid[0]
    assert row.tags == ["prod", "eu"]
    assert row.enabled is False
    assert row.auth_mode == "bearer"
    assert row.auth == {"mode": "bearer", "token": "secret-token"}
    assert row.status_interval_s == 300
    assert row.counts_interval_s == 900
    assert row.metadata_interval_s == 7200


def test_json_requires_servers_wrapper() -> None:
    preview = parse_import_file(
        "servers.json",
        json.dumps([{"name": "HAPI", "base_url": "https://hapi.test"}]).encode(),
    )

    assert preview.file_error is not None
    assert "servers" in preview.file_error
    assert preview.valid == []


def test_json_rejects_unknown_top_level_fields() -> None:
    content = json.dumps(
        {
            "servers": [{"name": "HAPI", "base_url": "https://hapi.test"}],
            "version": 1,
        }
    ).encode()

    preview = parse_import_file("servers.json", content)

    assert preview.file_error is not None
    assert "version" in preview.file_error


def test_json_auth_must_be_an_object_with_mode() -> None:
    preview = parse_import_file(
        "servers.json",
        json_file(
            {
                "name": "HAPI",
                "base_url": "https://hapi.test",
                "auth": {"token": "unused"},
            }
        ),
    )

    assert preview.valid == []
    assert "auth.mode" in preview.invalid[0].message


def test_json_rejects_unknown_server_fields() -> None:
    preview = parse_import_file(
        "servers.json",
        json_file(
            {"name": "HAPI", "base_url": "https://hapi.test", "passwd": "typo"}
        ),
    )

    assert preview.valid == []
    assert len(preview.invalid) == 1
    assert "passwd" in preview.invalid[0].message
    assert preview.invalid[0].name == "HAPI"
    assert preview.invalid[0].base_url == "https://hapi.test"


def test_json_rejects_credentials_for_wrong_auth_mode() -> None:
    preview = parse_import_file(
        "servers.json",
        json_file(
            {
                "name": "HAPI",
                "base_url": "https://hapi.test",
                "auth": {"mode": "none", "token": "unused"},
            }
        ),
    )

    assert preview.valid == []
    assert len(preview.invalid) == 1
    assert "none" in preview.invalid[0].message


def test_json_rejects_interval_out_of_range() -> None:
    preview = parse_import_file(
        "servers.json",
        json_file(
            {
                "name": "HAPI",
                "base_url": "https://hapi.test",
                "status_interval_s": 30,
            }
        ),
    )

    assert preview.valid == []
    assert len(preview.invalid) == 1
    assert "status_interval_s" in preview.invalid[0].message


def test_json_rejects_intervals_that_edit_cannot_preserve() -> None:
    preview = parse_import_file(
        "servers.json",
        json_file(
            {
                "name": "HAPI",
                "base_url": "https://hapi.test",
                "status_interval_s": 90,
            }
        ),
    )

    assert preview.valid == []
    assert "whole number of minutes" in preview.invalid[0].message


def test_csv_minimal_server_uses_defaults() -> None:
    preview = parse_import_file(
        "servers.csv",
        csv_file([{"name": "HAPI", "base_url": "https://hapi.test/baseR4"}]),
    )

    assert preview.file_error is None
    assert len(preview.valid) == 1
    row = preview.valid[0]
    assert row.name == "HAPI"
    assert row.tags == []
    assert row.enabled is True
    assert row.auth_mode == "none"
    assert row.status_interval_s == 120


def test_csv_parses_tags_auth_and_headers() -> None:
    preview = parse_import_file(
        "servers.csv",
        csv_file(
            [
                {
                    "name": "Headers",
                    "base_url": "https://headers.test",
                    "tags": "prod;eu",
                    "enabled": "FALSE",
                    "auth_mode": "headers",
                    "headers": '{"X-API-Key":"abc"}',
                }
            ]
        ),
    )

    assert len(preview.valid) == 1
    row = preview.valid[0]
    assert row.tags == ["prod", "eu"]
    assert row.enabled is False
    assert row.auth_mode == "headers"
    assert row.auth == {"mode": "headers", "headers": {"X-API-Key": "abc"}}


def test_csv_rejects_unknown_columns() -> None:
    content = csv_file(
        [{"name": "HAPI", "base_url": "https://hapi.test"}],
        columns=["name", "base_url", "unknown"],
    )
    preview = parse_import_file("servers.csv", content)

    assert preview.file_error is not None
    assert "unknown" in preview.file_error
    assert preview.valid == []


def test_csv_rejects_missing_columns() -> None:
    content = csv_file(
        [{"name": "HAPI", "base_url": "https://hapi.test"}],
        columns=["name", "base_url"],
    )
    preview = parse_import_file("servers.csv", content)

    assert preview.file_error is not None
    assert "missing" in preview.file_error
    assert preview.valid == []


def test_csv_reports_malformed_input_as_file_error() -> None:
    content = csv_template().encode() + b'"unterminated\n'

    preview = parse_import_file("servers.csv", content)

    assert preview.file_error is not None
    assert "Invalid CSV" in preview.file_error
    assert preview.valid == []


def test_templates_are_importable() -> None:
    assert parse_import_file("template.csv", csv_template().encode()).valid
    assert parse_import_file("template.json", json_template().encode()).valid


def test_duplicates_are_skipped_against_existing_and_within_file() -> None:
    preview = parse_import_file(
        "servers.json",
        json_file(
            {"name": "Existing", "base_url": "https://existing.test/base/"},
            {"name": "New", "base_url": "https://new.test/base/"},
            {"name": "New again", "base_url": "https://new.test/base"},
        ),
        existing_base_urls={"https://existing.test/base"},
    )

    assert [row.name for row in preview.valid] == ["New"]
    assert len(preview.duplicates) == 2
    assert preview.duplicates[0].label == "Server 1"
    assert preview.duplicates[1].label == "Server 3"


def test_import_servers_persists_servers_credentials_and_refreshes(session) -> None:
    preview = parse_import_file(
        "servers.json",
        json_file(
            {
                "name": "HAPI",
                "base_url": "https://hapi.test/baseR4/",
                "tags": ["prod"],
                "auth": {"mode": "basic", "username": "u", "password": "p"},
            }
        ),
    )

    result = import_servers(session, preview.valid)

    assert result.imported_ids
    server = session.scalars(select(Server)).one()
    assert server.name == "HAPI"
    assert server.base_url == "https://hapi.test/baseR4"
    assert server.tags == ["prod"]
    assert server.auth_mode == "basic"
    assert decrypt_json(server.auth_encrypted) == {
        "mode": "basic",
        "username": "u",
        "password": "p",
    }
    request = session.scalars(select(RefreshRequest)).one()
    assert request.server_id == server.id
    assert request.kind == "full"
    assert request.status == "pending"


def test_import_servers_skips_duplicates_found_at_persist_time(session) -> None:
    existing = Server(name="Existing", base_url="https://existing.test/base")
    session.add(existing)
    session.commit()

    preview = parse_import_file(
        "servers.json",
        json_file(
            {"name": "Existing again", "base_url": "https://existing.test/base/"},
            {"name": "New", "base_url": "https://new.test"},
        ),
    )

    result = import_servers(session, preview.valid)

    assert len(result.imported_ids) == 1
    assert len(result.skipped) == 1
    assert result.skipped[0].message.startswith("Duplicate base URL")
    assert len(session.scalars(select(Server)).all()) == 2


def test_disabled_server_is_not_refreshed_until_enabled(session) -> None:
    preview = parse_import_file(
        "servers.json",
        json_file(
            {
                "name": "Paused",
                "base_url": "https://paused.test",
                "enabled": False,
            }
        ),
    )

    import_servers(session, preview.valid)

    assert session.scalars(select(RefreshRequest)).all() == []


def test_import_rolls_back_the_whole_batch_when_commit_fails(
    session, monkeypatch
) -> None:
    preview = parse_import_file(
        "servers.json",
        json_file(
            {"name": "One", "base_url": "https://one.test"},
            {"name": "Two", "base_url": "https://two.test"},
        ),
    )

    def fail_commit() -> None:
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(session, "commit", fail_commit)

    with pytest.raises(RuntimeError, match="database unavailable"):
        import_servers(session, preview.valid)

    session.rollback()
    assert session.scalars(select(Server)).all() == []
