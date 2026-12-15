from __future__ import annotations

import pandas as pd
import streamlit as st
from sqlalchemy import select

from fhirviewer.db import SessionLocal
from fhirviewer.importer import (
    CSV_COLUMNS,
    ImportIssue,
    ImportPreview,
    csv_template,
    import_servers,
    json_template,
    parse_import_file,
)
from fhirviewer.models import Server

from ..nav import goto, goto_view


def _existing_urls() -> set[str]:
    with SessionLocal() as session:
        return set(session.scalars(select(Server.base_url)).all())


def _preview_row(**values: object) -> dict[str, object]:
    row: dict[str, object] = {
        "Row": "",
        "Status": "",
        "Name": "",
        "Base URL": "",
        "Tags": "",
        "Enabled": None,
        "Auth": "",
        "Status interval": None,
        "Counts interval": None,
        "Metadata interval": None,
        "Details": "",
    }
    row.update(values)
    return row


def _preview_rows(preview: ImportPreview) -> list[dict[str, object]]:
    rows = [
        _preview_row(
            **{
                "Row": row.label,
                "Status": "valid",
                "Name": row.name,
                "Base URL": row.base_url,
                "Tags": ", ".join(row.tags),
                "Enabled": row.enabled,
                "Auth": row.auth_mode,
                "Status interval": row.status_interval_s,
                "Counts interval": row.counts_interval_s,
                "Metadata interval": row.metadata_interval_s,
            }
        )
        for row in preview.valid
    ]
    rows.extend(_issue_row(issue, "invalid") for issue in preview.invalid)
    rows.extend(_issue_row(issue, "duplicate") for issue in preview.duplicates)
    return rows


def _issue_row(issue: ImportIssue, status: str) -> dict[str, object]:
    return _preview_row(
        **{
            "Row": issue.label,
            "Status": status,
            "Name": issue.name,
            "Base URL": issue.base_url,
            "Details": issue.message,
        }
    )



def _show_help() -> None:
    with st.expander("File format", expanded=False):
        st.markdown(
            f"""
**JSON** must be an object with a `servers` array:

```json
{{"servers": [
  {{
    "name": "HAPI",
    "base_url": "https://hapi.fhir.org/baseR4",
    "tags": ["public"],
    "enabled": true,
    "status_interval_s": 120,
    "counts_interval_s": 600,
    "metadata_interval_s": 3600,
    "auth": {{"mode": "basic", "username": "user", "password": "secret"}}
  }}
]}}
```

**CSV** requires exactly these columns:
`{",".join(CSV_COLUMNS)}`

- `tags` uses `;` between values.
- `headers` is a JSON object, e.g. `{{"X-API-Key":"abc"}}`.
- `auth_mode` is `none`, `basic`, `bearer`, or `headers`.
- Only `name` and `base_url` are required; blank optional cells use defaults.
- Status/count/metadata intervals are in seconds and use the same bounds as the Add server form.
"""
        )


def _show_result() -> None:
    summary = st.session_state.get("import_summary") or {}
    imported = int(summary.get("imported", 0))
    skipped = summary.get("skipped") or []
    invalid = int(summary.get("invalid", 0))

    if imported:
        st.success(f"Imported {imported} server(s). The worker will refresh them shortly.")
    else:
        st.warning("No servers were imported.")

    metrics = st.columns(3)
    metrics[0].metric("Imported", imported)
    metrics[1].metric("Skipped", len(skipped))
    metrics[2].metric("Invalid rows", invalid)

    if skipped:
        st.warning("Some rows were skipped because their base URL already exists.")
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Row": issue.label,
                        "Name": issue.name,
                        "Base URL": issue.base_url,
                        "Details": issue.message,
                    }
                    for issue in skipped
                ]
            ),
            hide_index=True,
            width="stretch",
        )

    if st.button("Back to overview", type="primary"):
        st.session_state.pop("import_summary", None)
        goto()
    if st.button("Import another file"):
        st.session_state.pop("import_summary", None)
        st.session_state["import_nonce"] = st.session_state.get("import_nonce", 0) + 1
        st.rerun()


def render() -> None:
    st.title("Import servers")
    st.caption("Import a JSON or CSV file to create multiple servers at once.")

    if "import_summary" in st.session_state:
        _show_result()
        return

    _show_help()

    downloads = st.columns(2)
    downloads[0].download_button(
        "Download CSV template",
        data=csv_template(),
        file_name="fhir-servers-template.csv",
        mime="text/csv",
    )
    downloads[1].download_button(
        "Download JSON template",
        data=json_template(),
        file_name="fhir-servers-template.json",
        mime="application/json",
    )

    nonce = st.session_state.get("import_nonce", 0)
    uploaded = st.file_uploader(
        "Server file",
        type=["json", "csv"],
        key=f"import_file_{nonce}",
        help="One JSON or CSV file. Nothing is written until you confirm the preview.",
    )
    if uploaded is None:
        return

    preview = parse_import_file(
        uploaded.name,
        uploaded.getvalue(),
        existing_base_urls=_existing_urls(),
    )
    if preview.file_error:
        st.error(preview.file_error)
        return

    metrics = st.columns(3)
    metrics[0].metric("Valid", len(preview.valid))
    metrics[1].metric("Invalid", len(preview.invalid))
    metrics[2].metric("Duplicates", len(preview.duplicates))

    if preview.valid or preview.invalid or preview.duplicates:
        st.dataframe(
            pd.DataFrame(_preview_rows(preview)),
            hide_index=True,
            width="stretch",
            column_config={
                "Name": st.column_config.TextColumn(width="medium"),
                "Base URL": st.column_config.TextColumn(width="large"),
                "Details": st.column_config.TextColumn(width="large"),
                "Enabled": st.column_config.CheckboxColumn(width="small"),
            },
        )

    st.caption("Nothing is written until you confirm. Existing base URLs are skipped.")

    if st.button(
        f"Import {len(preview.valid)} valid server(s)",
        type="primary",
        disabled=not preview.valid,
        key="confirm_import",
    ):
        try:
            with SessionLocal() as session:
                result = import_servers(session, preview.valid)
        except Exception as exc:  # noqa: BLE001 - surface the failure in the UI
            st.error(f"Import failed: {exc}")
            return

        st.session_state["import_summary"] = {
            "imported": len(result.imported_ids),
            "skipped": [*preview.duplicates, *result.skipped],
            "invalid": len(preview.invalid),
        }
        st.session_state["import_nonce"] = nonce + 1
        st.rerun()
