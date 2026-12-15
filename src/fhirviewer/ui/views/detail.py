from __future__ import annotations

import time

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from sqlalchemy import delete

from fhirviewer.db import SessionLocal, commit_with_retry
from fhirviewer.fhir.capability import capability_facts
from fhirviewer.models import RefreshRequest, Server
from fhirviewer.timeutil import utcnow

from .. import queries
from ..format import fmt_age, fmt_dt, fmt_latency, status_label
from ..nav import goto


def _queue(server_id: int, kind: str) -> int:
    request = RefreshRequest(
        server_id=server_id,
        kind=kind,
        status="pending",
        requested_by="ui",
        requested_at=utcnow(),
    )
    with SessionLocal() as session:
        session.add(request)
        commit_with_retry(session)
        return request.id


def _queue_and_wait(server_id: int, kind: str, timeout: float = 45.0) -> tuple[str, dict | None, str | None]:
    request_id = _queue(server_id, kind)
    deadline = time.time() + timeout
    status, result, error = "running", None, None
    while time.time() < deadline:
        time.sleep(1.0)
        with SessionLocal() as session:
            request = session.get(RefreshRequest, request_id)
            if request is None:
                return "error", None, "request disappeared"
            status, result, error = request.status, request.result, request.error
        if status in ("done", "error"):
            break
    return status, result, error


def _test_connection(server_id: int) -> None:
    with st.spinner("Testing connection through the worker…"):
        status, result, error = _queue_and_wait(server_id, "test")
    result = result or {}
    if status == "done":
        st.success(
            "Connection OK — FHIR "
            f"{result.get('fhirVersion') or '?'} · {result.get('software') or 'unknown software'} "
            f"{result.get('softwareVersion') or ''} · {result.get('resourceTypes') or 0} resource types"
        )
    elif status == "error":
        st.error(error or "Connection test failed")
    else:
        st.warning("The test is still running. Check the poll history in a moment.")


def _delete(server_id: int) -> None:
    with SessionLocal() as session:
        session.execute(delete(Server).where(Server.id == server_id))
        commit_with_retry(session)
    goto()


@st.fragment(run_every="15s")
def _live_auto(server_id: int) -> None:
    _live(server_id)


def _live_manual(server_id: int) -> None:
    _live(server_id)


def _live(server_id: int) -> None:
    with SessionLocal() as session:
        server = session.get(Server, server_id)
        if server is None:
            st.error("This server no longer exists.")
            return
        view = queries.server_overview(session, server)
        snapshot = view.latest_snapshot
        normalized = (
            queries.normalized_capability(session, server_id, snapshot.capability_hash)
            if snapshot is not None
            else None
        )
        raw = (
            queries.raw_capability(session, server_id, snapshot.capability_hash)
            if snapshot is not None
            else None
        )
        rows = queries.count_rows(session, view.sweep.id) if view.sweep else []
        previous = queries.previous_sweep(session, server_id)
        previous_counts = queries.count_map(session, previous.id) if previous else {}
        baseline = queries.delta_baseline_sweep(session, server_id)
        baseline_counts = queries.count_map(session, baseline.id) if baseline else {}
        event_rows = queries.events(session, server_id, limit=25)
        poll_rows = queries.recent_polls(session, server_id, limit=25)
        types = [row.type for row in rows]

    st.subheader("Status")
    status_cols = st.columns(5)
    status_cols[0].metric("Status", status_label(view.status))
    status_cols[1].metric("FHIR version", snapshot.fhir_version if snapshot else "—")
    status_cols[2].metric("Software", view.software or "—")
    status_cols[3].metric(
        "Last status poll",
        fmt_age(view.last_status.started_at) if view.last_status else "never",
    )
    status_cols[4].metric(
        "Latency", fmt_latency(view.last_status.latency_ms) if view.last_status else "—"
    )
    if view.last_error is not None:
        st.warning(
            f"Last error at {fmt_dt(view.last_error.started_at)}: {view.last_error.error}"
        )

    st.subheader("Capability")
    if normalized is None:
        st.info("No CapabilityStatement has been collected yet.")
    else:
        facts = capability_facts(normalized)
        capability_cols = st.columns(4)
        capability_cols[0].metric("Resource types", facts["resourceTypes"])
        capability_cols[1].metric("Searchable", facts["searchableTypes"])
        capability_cols[2].metric("Formats", len(facts["formats"]))
        capability_cols[3].metric("Capability status", facts["status"] or "—")
        with st.expander("Resource types"):
            capability_frame = pd.DataFrame(
                [
                    {
                        "Type": rtype,
                        "Interactions": ", ".join(info.get("interactions") or []),
                        "Search params": len(info.get("searchParams") or []),
                        "Searchable": "search-type" in (info.get("interactions") or []),
                    }
                    for rtype, info in sorted((normalized.get("resources") or {}).items())
                ]
            )
            st.dataframe(
                capability_frame,
                hide_index=True,
                width="stretch",
                height=360,
                key=f"capability_types_{server_id}",
            )
        if raw:
            st.download_button(
                "Download CapabilityStatement",
                data=raw,
                file_name=f"{server.name}-capability.json".replace(" ", "_"),
                mime="application/fhir+json",
                key=f"download_capability_{server_id}",
            )

    st.subheader("Resource counts")
    if not rows:
        st.info("No count sweep has completed yet.")
    else:
        count_rows = []
        for row in rows:
            previous_count = previous_counts.get(row.type)
            baseline_count = baseline_counts.get(row.type)
            count_rows.append(
                {
                    "Type": row.type,
                    "Count": row.count,
                    "Δ prev": (
                        row.count - previous_count
                        if row.count is not None and previous_count is not None
                        else None
                    ),
                    "Δ 24h": (
                        row.count - baseline_count
                        if row.count is not None and baseline_count is not None
                        else None
                    ),
                    "Status": row.status,
                }
            )
        frame = pd.DataFrame(count_rows)
        filter_cols = st.columns([2, 1])
        search = filter_cols[0].text_input("Filter types", key=f"count_search_{server_id}")
        statuses = filter_cols[1].multiselect(
            "Status",
            sorted(frame["Status"].unique()),
            default=sorted(frame["Status"].unique()),
            key=f"count_status_{server_id}",
        )
        shown = frame
        if search:
            shown = shown[shown["Type"].str.contains(search, case=False, na=False)]
        if statuses:
            shown = shown[shown["Status"].isin(statuses)]
        st.dataframe(
            shown,
            hide_index=True,
            width="stretch",
            height=380,
            column_config={
                "Count": st.column_config.NumberColumn(format="%d", width="small"),
                "Δ prev": st.column_config.NumberColumn(format="%+d", width="small"),
                "Δ 24h": st.column_config.NumberColumn(format="%+d", width="small"),
                "Status": st.column_config.TextColumn(width="small"),
            },
            key=f"counts_{server_id}",
        )
        total = f"{view.total_count:,}" if view.total_count is not None else "—"
        st.caption(
            f"{len(rows)} types · {total} resources as a raw sum "
            "(double-counts references) · "
            f"{view.failed_types} types not counted exactly"
        )

        st.subheader("Trends")
        trend_cols = st.columns([2, 2, 1])
        default_type = "Patient" if "Patient" in types else types[0]
        selected_type = trend_cols[0].selectbox(
            "Resource type",
            types,
            index=types.index(default_type),
            key=f"trend_type_{server_id}",
        )
        window = trend_cols[1].radio(
            "Window",
            ["24h", "7d", "90d", "all"],
            index=1,
            horizontal=True,
            key=f"trend_window_{server_id}",
        )
        log_scale = trend_cols[2].checkbox(
            "Log scale", value=False, key=f"trend_log_{server_id}"
        )
        with SessionLocal() as session:
            points = queries.type_trend(session, server_id, selected_type, window)
        if points:
            figure = go.Figure(
                go.Scatter(
                    x=[point[0] for point in points],
                    y=[point[1] for point in points],
                    mode="lines+markers",
                    name=selected_type,
                    line={"width": 2},
                    marker={"size": 4},
                )
            )
            figure.update_layout(
                height=360,
                margin={"l": 10, "r": 10, "t": 10, "b": 10},
                yaxis_title="count",
                yaxis_type="log" if log_scale else "linear",
                showlegend=False,
            )
            st.plotly_chart(
                figure,
                width="stretch",
                key=f"trend_chart_{server_id}",
            )
        else:
            st.info("No history for this window yet.")

    st.subheader("Capability changes")
    if not event_rows:
        st.caption("No semantic capability changes recorded yet.")
    else:
        for event in event_rows:
            st.markdown(f"**{fmt_dt(event.detected_at)}** — {event.summary}")
            with st.expander("Diff"):
                st.json(event.diff)

    st.subheader("Recent polls")
    if poll_rows:
        poll_frame = pd.DataFrame(
            [
                {
                    "Kind": run.kind,
                    "Trigger": run.trigger,
                    "Started": fmt_dt(run.started_at),
                    "Finished": fmt_dt(run.finished_at),
                    "OK": "✅" if run.ok else ("—" if run.ok is None else "❌"),
                    "HTTP": run.http_status,
                    "Latency": run.latency_ms,
                    "Error": (run.error or "")[:100],
                }
                for run in poll_rows
            ]
        )
        st.dataframe(
            poll_frame,
            hide_index=True,
            width="stretch",
            height=320,
            key=f"polls_{server_id}",
        )


def render(server_id: int) -> None:
    with SessionLocal() as session:
        server = session.get(Server, server_id)
        if server is None:
            st.error("Server not found.")
            return
        name = server.name
        base_url = server.base_url
        tags = list(server.tags or [])
        enabled = server.enabled

    st.title(name)
    caption = base_url
    if tags:
        caption += " · " + ", ".join(tags)
    if not enabled:
        caption += " · disabled"
    st.caption(caption)

    actions = st.columns([1, 1, 1, 3])
    if actions[0].button("Refresh now", type="primary", key=f"refresh_{server_id}"):
        _queue(server_id, "full")
        st.toast("Refresh queued. The worker will pick it up within a couple of seconds.")
        st.rerun()
    if actions[1].button("Test connection", key=f"test_{server_id}"):
        _test_connection(server_id)
    if actions[2].button("Edit", key=f"edit_{server_id}"):
        goto(edit=server_id)
    with actions[3].popover("Danger zone"):
        confirm = st.checkbox(
            "Delete this server and all of its history", key=f"delete_confirm_{server_id}"
        )
        if st.button("Delete server", disabled=not confirm, key=f"delete_{server_id}"):
            _delete(server_id)

    auto = st.toggle("Auto-refresh", value=True, key=f"auto_{server_id}")
    if auto:
        _live_auto(server_id)
    else:
        _live_manual(server_id)
