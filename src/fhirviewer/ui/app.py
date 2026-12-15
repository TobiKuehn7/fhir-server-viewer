from __future__ import annotations

import streamlit as st

from fhirviewer.ui.nav import goto
from fhirviewer.ui.views import detail, edit, overview

st.set_page_config(
    page_title="FHIR Server Viewer",
    page_icon="🩺",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.sidebar.title("FHIR Server Viewer")
st.sidebar.caption("Metadata, capabilities and resource counts")

params = st.query_params


def _int_param(name: str) -> int | None:
    try:
        return int(params[name])
    except (KeyError, TypeError, ValueError):
        return None


if "server" in params:
    if st.sidebar.button("← Overview", key="nav_back"):
        goto()
    server_id = _int_param("server")
    if server_id is None:
        st.error("Invalid server id.")
    else:
        flash = st.session_state.pop("flash", None)
        if flash:
            st.success(flash)
        detail.render(server_id)
elif "edit" in params:
    if st.sidebar.button("← Overview", key="nav_back"):
        goto()
    edit.render(_int_param("edit"))
elif "add" in params:
    if st.sidebar.button("← Overview", key="nav_back"):
        goto()
    edit.render(None)
else:
    if st.sidebar.button("+ Add server", key="nav_add"):
        goto(add=1)
    overview.render()

st.sidebar.divider()
st.sidebar.caption(
    "Worker-backed monitoring. FHIR requests run server-side, never in the browser."
)
