# Keycloak login

Status: ready-for-agent
Issue: #5

## Problem Statement

The Streamlit UI is currently reachable by anyone who can connect to the port. The
application should be secured by a Keycloak login before any server data or controls are
shown.

## Solution

Use Streamlit's native OpenID Connect support (`st.login`, `st.user`, `st.logout`) with a
Keycloak confidential client. The app fails closed: if the `[auth]` section is missing or
incomplete, it shows a setup error instead of the application.

## Decisions

- Authentication is enforced at the UI entrypoint, before navigation or any database reads.
- Any user who can authenticate through the configured Keycloak client gets full access.
  Roles, groups, and email allowlists are out of scope for this change.
- OIDC settings live in `.streamlit/secrets.toml`; a committed
  `.streamlit/secrets.toml.example` documents the shape.
- The `ui` container mounts the host secrets file read-only at
  `/app/.streamlit/secrets.toml`.
- Logged-out users see only a short login screen and a **Log in with Keycloak** button.
  Logged-in users see the normal app, their display name/email in the sidebar, and a
  **Log out** button.
- Existing `created_by` and `requested_by` audit fields stay unchanged for now.
- Add `authlib>=1.3.2` because Streamlit requires it for `st.login`.

## Testing

- Unit-test auth config validation and user display-name selection without Streamlit.
- Run `make build` and `make test` in the Docker image.
- Manually verify the fail-closed setup error and a real Keycloak login when a client is
  available.

## Out of Scope

- Role-based authorization or user management inside the application.
- Using the authenticated identity in audit fields.
- Authenticating the worker process.
- Automating Keycloak realm/client provisioning.
