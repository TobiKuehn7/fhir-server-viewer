from __future__ import annotations

import streamlit as st

from fhirviewer.ui import auth
from fhirviewer.ui.nav import goto, goto_view
from fhirviewer.ui.views import detail, edit, import_servers, overview

st.set_page_config(
    page_title="FHIR Server Viewer",
    page_icon="🩺",
    layout="wide",
    initial_sidebar_state="expanded",
)

auth.require_login()

st.sidebar.title("FHIR Server Viewer")
st.sidebar.caption("Metadata, capabilities and resource counts")
auth.render_account_controls()

if st.sidebar.button("Import servers", key="nav_import"):
    goto_view("import")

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
elif "import" in params:
    if st.sidebar.button("← Overview", key="nav_back"):
        goto()
    import_servers.render()
else:
    if st.sidebar.button("+ Add server", key="nav_add"):
        goto(add=1)
    overview.render()

st.sidebar.divider()
st.sidebar.caption(
    "Worker-backed monitoring. FHIR requests run server-side, never in the browser."
)
