from __future__ import annotations

from urllib.parse import urlparse

import streamlit as st

from fhirviewer.crypto import CryptoError, decrypt_json, encrypt_json
from fhirviewer.db import SessionLocal, commit_with_retry
from fhirviewer.models import RefreshRequest, Server
from fhirviewer.server_config import (
    AUTH_MODES,
    DEFAULT_COUNTS_INTERVAL_S,
    DEFAULT_METADATA_INTERVAL_S,
    DEFAULT_STATUS_INTERVAL_S,
    INTERVAL_BOUNDS_MINUTES,
)
from fhirviewer.timeutil import utcnow

from ..nav import goto


_DEFAULTS = {
    "status_interval_s": DEFAULT_STATUS_INTERVAL_S,
    "counts_interval_s": DEFAULT_COUNTS_INTERVAL_S,
    "metadata_interval_s": DEFAULT_METADATA_INTERVAL_S,
}


def _interval_minutes(field_name: str, stored: dict | None) -> int:
    minutes = (stored or {}).get(field_name, _DEFAULTS[field_name]) // 60
    low, _ = INTERVAL_BOUNDS_MINUTES[field_name]
    return max(low, minutes)


def _load(server_id: int | None) -> dict | None:
    if server_id is None:
        return None
    with SessionLocal() as session:
        server = session.get(Server, server_id)
        if server is None:
            return None
        secret: dict = {"mode": server.auth_mode}
        secret_error = None
        if server.auth_encrypted:
            try:
                secret = decrypt_json(server.auth_encrypted)
            except CryptoError as exc:
                secret_error = str(exc)
        return {
            "id": server.id,
            "name": server.name,
            "base_url": server.base_url,
            "tags": list(server.tags or []),
            "enabled": server.enabled,
            "status_interval_s": server.status_interval_s,
            "counts_interval_s": server.counts_interval_s,
            "metadata_interval_s": server.metadata_interval_s,
            "auth_mode": server.auth_mode,
            "secret": secret,
            "secret_error": secret_error,
        }


def _parse_headers(text: str) -> dict[str, str]:
    headers: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or ":" not in line:
            continue
        name, _, value = line.partition(":")
        if name.strip():
            headers[name.strip()] = value.strip()
    return headers


def render(server_id: int | None = None) -> None:
    data = _load(server_id)
    if server_id is not None and data is None:
        st.error("Server not found.")
        return

    editing = data is not None
    st.title("Edit server" if editing else "Add server")
    if editing and data and data["secret_error"]:
        st.warning(
            "Stored credentials cannot be decrypted with the current FHIRVIEWER_SECRET_KEY. "
            "Re-enter them before saving."
        )

    mode_index = AUTH_MODES.index(data["auth_mode"]) if editing and data else 0
    auth_mode = st.selectbox(
        "Authentication",
        AUTH_MODES,
        index=mode_index,
        key=f"auth_mode_{server_id or 'new'}",
        help="Static credentials only in v1. Client credentials come later.",
    )

    secret = (data or {}).get("secret") or {}
    previous_headers = "\n".join(
        f"{key}: {value}" for key, value in (secret.get("headers") or {}).items()
    )

    with st.form("server_form"):
        name = st.text_input("Name", value=(data or {}).get("name", ""))
        base_url = st.text_input(
            "FHIR base URL",
            value=(data or {}).get("base_url", ""),
            placeholder="https://hapi.fhir.org/baseR4",
        )
        tags_text = st.text_input(
            "Tags",
            value=", ".join((data or {}).get("tags") or []),
            help="Comma separated, e.g. prod, eu, customer-a",
        )
        enabled = st.checkbox("Enabled", value=(data or {}).get("enabled", True))
        intervals = st.columns(3)
        status_bounds = INTERVAL_BOUNDS_MINUTES["status_interval_s"]
        status_minutes = intervals[0].number_input(
            "Status interval (min)",
            min_value=status_bounds[0],
            max_value=status_bounds[1],
            value=_interval_minutes("status_interval_s", data),
        )
        counts_bounds = INTERVAL_BOUNDS_MINUTES["counts_interval_s"]
        counts_minutes = intervals[1].number_input(
            "Counts interval (min)",
            min_value=counts_bounds[0],
            max_value=counts_bounds[1],
            value=_interval_minutes("counts_interval_s", data),
        )
        metadata_bounds = INTERVAL_BOUNDS_MINUTES["metadata_interval_s"]
        metadata_minutes = intervals[2].number_input(
            "Metadata interval (min)",
            min_value=metadata_bounds[0],
            max_value=metadata_bounds[1],
            value=_interval_minutes("metadata_interval_s", data),
        )

        username = password = token = headers_text = ""
        if auth_mode == "basic":
            username = st.text_input(
                "Username",
                value=secret.get("username", "") if secret.get("mode") == "basic" else "",
            )
            password = st.text_input(
                "Password",
                type="password",
                help="Leave blank to keep the stored password.",
            )
        elif auth_mode == "bearer":
            token = st.text_input(
                "Bearer token",
                type="password",
                help="Leave blank to keep the stored token.",
            )
        elif auth_mode == "headers":
            headers_text = st.text_area(
                "Headers",
                value=previous_headers,
                help="One `Name: value` per line. Leave empty to keep stored headers.",
            )

        submitted = st.form_submit_button("Save", type="primary")

    if not submitted:
        if st.button("Cancel", key=f"cancel_{server_id or 'new'}"):
            if editing and data:
                goto(server=data["id"])
            else:
                goto()
        return

    name = name.strip()
    base_url = base_url.strip()
    if not name:
        st.error("Name is required.")
        return
    parsed = urlparse(base_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        st.error("The FHIR base URL must be an absolute http(s) URL.")
        return

    payload: dict
    if auth_mode == "none":
        payload = {"mode": "none"}
    elif auth_mode == "basic":
        if username:
            stored_password = (
                secret.get("password")
                if secret.get("mode") == "basic" and secret.get("username") == username
                else ""
            )
            chosen_password = password or stored_password
            if not chosen_password:
                st.error("A password is required for basic authentication.")
                return
            payload = {"mode": "basic", "username": username, "password": chosen_password}
        elif secret.get("mode") == "basic" and secret.get("username"):
            payload = dict(secret)
        else:
            st.error("A username is required for basic authentication.")
            return
    elif auth_mode == "bearer":
        chosen_token = token or (secret.get("token") if secret.get("mode") == "bearer" else "")
        if not chosen_token:
            st.error("A bearer token is required.")
            return
        payload = {"mode": "bearer", "token": chosen_token}
    else:
        headers = _parse_headers(headers_text)
        if not headers and secret.get("mode") == "headers":
            headers = dict(secret.get("headers") or {})
        if not headers:
            st.error("At least one `Name: value` header is required.")
            return
        payload = {"mode": "headers", "headers": headers}

    try:
        encrypted = encrypt_json(payload)
    except CryptoError as exc:
        st.error(str(exc))
        return

    tags = [tag.strip() for tag in tags_text.split(",") if tag.strip()]
    with SessionLocal() as session:
        if editing and data:
            server = session.get(Server, data["id"])
            if server is None:
                st.error("Server no longer exists.")
                return
        else:
            server = Server(created_by="local")
            session.add(server)
        server.name = name
        server.base_url = base_url.rstrip("/")
        server.tags = tags
        server.enabled = enabled
        server.auth_mode = auth_mode
        server.auth_encrypted = None if auth_mode == "none" else encrypted
        server.status_interval_s = int(status_minutes) * 60
        server.counts_interval_s = int(counts_minutes) * 60
        server.metadata_interval_s = int(metadata_minutes) * 60
        session.flush()
        session.add(
            RefreshRequest(
                server_id=server.id,
                kind="full",
                status="pending",
                requested_by="ui",
                requested_at=utcnow(),
            )
        )
        commit_with_retry(session)
        new_id = server.id

    st.session_state["flash"] = "Saved. The worker will poll this server shortly."
    goto(server=new_id)
