from __future__ import annotations

import pandas as pd
import streamlit as st
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from fhirviewer.db import SessionLocal
from fhirviewer.models import Server

from .. import queries
from ..format import fmt_age, status_label
from ..nav import goto, goto_view


def _filtered(views: list[queries.ServerOverview], text: str, statuses: list[str], tags: list[str]):
    text = (text or "").strip().lower()
    result = []
    for view in views:
        server = view.server
        if text:
            haystack = " ".join(
                [server.name, server.base_url, *list(server.tags or [])]
            ).lower()
            if text not in haystack:
                continue
        if statuses and view.status not in statuses:
            continue
        if tags and not set(server.tags or []) & set(tags):
            continue
        result.append(view)
    return result


@st.fragment(run_every="15s")
def _body() -> None:
    with SessionLocal() as session:
        servers = list(session.scalars(select(Server).order_by(Server.name, Server.id)))
        views = [queries.server_overview(session, server) for server in servers]

    metrics = st.columns(4)
    metrics[0].metric("Servers", len(views))
    metrics[1].metric("Up", sum(1 for view in views if view.status == "up"))
    metrics[2].metric("Down", sum(1 for view in views if view.status == "down"))
    metrics[3].metric("Pending", sum(1 for view in views if view.status == "pending"))

    if not views:
        st.info(
            "No servers yet. Use **Add server** or **Import servers** in the sidebar to add your first FHIR server."
        )
        if st.button("Import servers", key="overview_import"):
            goto_view("import")
        return

    filters = st.columns([2, 1, 1])
    text = filters[0].text_input(
        "Search", placeholder="name, URL or tag", key="overview_search"
    )
    chosen_status = filters[1].multiselect(
        "Status",
        ["up", "down", "pending", "disabled"],
        default=[],
        key="overview_status",
    )
    chosen_tags = filters[2].multiselect(
        "Tags", queries.all_tags(servers), default=[], key="overview_tags"
    )

    selected = _filtered(views, text, chosen_status, chosen_tags)
    if not selected:
        st.warning("No servers match the current filters.")
        return

    rows = []
    for view in selected:
        server = view.server
        rows.append(
            {
                "Name": server.name,
                "Status": status_label(view.status),
                "Tags": ", ".join(server.tags or []),
                "FHIR": view.fhir_version or "—",
                "Software": view.software or "—",
                "Types": view.resource_types,
                "Total": view.total_count,
                "Last poll": fmt_age(view.last_poll.started_at if view.last_poll else None),
                "Last error": (view.last_error.error or "")[:120] if view.last_error else "",
                "_id": server.id,
            }
        )
    frame = pd.DataFrame(rows)
    display = frame.drop(columns=["_id"])
    event = st.dataframe(
        display,
        hide_index=True,
        width="stretch",
        on_select="rerun",
        selection_mode="single-row",
        column_config={
            "Name": st.column_config.TextColumn(width="medium"),
            "Status": st.column_config.TextColumn(width="small"),
            "Types": st.column_config.NumberColumn(width="small"),
            "Total": st.column_config.NumberColumn(format="%d", width="small"),
            "Last error": st.column_config.TextColumn(width="large"),
        },
        key="overview_table",
    )
    if event.selection.rows:
        index = event.selection.rows[0]
        goto(server=int(frame.iloc[index]["_id"]))
    st.caption("Select a row to open the server. The table refreshes every 15 seconds.")


def render() -> None:
    st.title("FHIR servers")
    st.caption("Live status, capabilities and resource counts.")
    try:
        _body()
    except OperationalError as exc:
        st.error("The database is not initialized yet. Run `docker compose up` once.")
        st.exception(exc)
