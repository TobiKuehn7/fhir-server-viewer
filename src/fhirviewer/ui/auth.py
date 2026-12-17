from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import streamlit as st

REQUIRED_AUTH_KEYS = (
    "redirect_uri",
    "cookie_secret",
    "client_id",
    "client_secret",
    "server_metadata_url",
)

SETUP_HELP = (
    "Keycloak login is not configured. Create .streamlit/secrets.toml with an [auth] "
    "section containing redirect_uri, cookie_secret, client_id, client_secret, and "
    "server_metadata_url. See .streamlit/secrets.toml.example and README.md."
)


def auth_config_problem(auth: Mapping[str, Any] | None) -> str | None:
    """Return a setup message when the Keycloak auth section is incomplete."""
    if not isinstance(auth, Mapping):
        return SETUP_HELP
    missing = [
        name
        for name in REQUIRED_AUTH_KEYS
        if not str(auth.get(name) or "").strip()
    ]
    if missing:
        return f"{SETUP_HELP} Missing: {', '.join(missing)}."
    return None


def user_label(user: Mapping[str, Any]) -> str:
    """Pick the most useful display value from the OIDC claims."""
    for claim in ("name", "preferred_username", "email", "sub"):
        try:
            value = user.get(claim)
        except Exception:  # pragma: no cover - defensive for provider proxies
            continue
        if value:
            return str(value)
    return "Signed in"


def _auth_section() -> Mapping[str, Any] | None:
    try:
        auth = st.secrets.get("auth")
    except Exception:
        return None
    return auth if isinstance(auth, Mapping) else None


def require_login() -> None:
    """Fail closed until Keycloak is configured and the user is signed in."""
    problem = auth_config_problem(_auth_section())
    if problem:
        st.title("FHIR Server Viewer")
        st.error(problem)
        st.stop()

    if not st.user.is_logged_in:
        st.title("FHIR Server Viewer")
        st.caption("Metadata, capabilities and resource counts")
        st.info("Sign in with Keycloak to continue.")
        st.button("Log in with Keycloak", type="primary", on_click=st.login)
        st.stop()


def render_account_controls() -> None:
    st.sidebar.caption(f"Signed in as {user_label(st.user)}")
    st.sidebar.button("Log out", on_click=st.logout)
