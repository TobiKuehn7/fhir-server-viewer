# FHIR Server Viewer

Self-hosted viewer for IT teams: connect FHIR servers, watch their health, read their
CapabilityStatement, track per-resource-type counts over time, and get a readable log when
a server's capabilities change.

Everything runs in Docker. There is no local Python setup.

## Quick start

```sh
cp .env.example .env
# put a long random value into FHIRVIEWER_SECRET_KEY
docker compose up -d --build
```

Then open <http://localhost:8501>, click **Add server**, and connect e.g.
`https://hapi.fhir.org/baseR4`.

Changing `FHIRVIEWER_SECRET_KEY` makes already stored server credentials unreadable; you
have to re-enter them.

## Importing servers

Use **Import servers** in the sidebar to import one JSON or CSV file, preview the rows, and
create multiple servers at once. Downloadable templates are available in the import view.
Nothing is written until you confirm, and existing base URLs are skipped rather than
overwritten.

JSON uses a `servers` array:

```json
{"servers": [
  {
    "name": "HAPI",
    "base_url": "https://hapi.fhir.org/baseR4",
    "tags": ["public"],
    "auth": {"mode": "basic", "username": "user", "password": "secret"}
  }
]}
```

CSV uses these columns:

`name,base_url,tags,enabled,status_interval_s,counts_interval_s,metadata_interval_s,auth_mode,username,password,token,headers`

- Only `name` and `base_url` are required; blank optional values use the same defaults as the
  Add server form. Intervals are in seconds and must be whole minutes.
- `tags` uses `;` between values. `headers` is a JSON object.
- Supported `auth_mode` values: `none`, `basic`, `bearer`, `headers`.
- Invalid rows are reported in the preview and skipped; valid rows are imported in one batch.
- Imported servers use the same credential encryption as manually added servers. Enabled
  servers get an immediate full refresh; disabled servers wait until they are enabled.

## What it does

- **Status polls** every 2 minutes by default, using a ~300 byte
  `GET /metadata?_elements=id` probe (falls back to a plain metadata request when a server
  rejects `_elements`).
- **Capability refreshes** hourly: stores the gzipped CapabilityStatement only when its
  semantic hash changes, and logs a field-level diff event.
- **Count sweeps** every 10 minutes: `GET /{type}?_summary=count` for every searchable
  resource type in the CapabilityStatement, with a concurrency cap, timeouts, jitter and
  backoff on 429/5xx. Per-type status is `ok`, `partial`, `unsupported`, `timeout` or
  `error`, so unsupported counts are visible instead of silently zero.
- **Trends** from raw counts (7 days), hourly rollups (90 days) and daily rollups (kept).
- Auth modes: none, Basic, Bearer, custom headers. Client credentials and app login
  (Keycloak via `st.login`) are planned, not built.

## Architecture

```
Streamlit UI  ──writes config / reads dashboards──►  SQLite (WAL)  ◄──writes polls──  Worker
```

- Two containers share one SQLite volume. Migrations run in a one-shot `migrate` service.
- The UI never calls FHIR. Buttons insert a `refresh_requests` row; the worker executes it
  within a couple of seconds. This keeps credentials, CORS and polling server-side.
- The worker is a singleton scheduler. It reloads the server list every tick, so UI edits
  apply without a restart.
- `poll_runs` records every job; `snapshots` hold metadata; `count_sweeps` +
  `resource_counts` hold counts; `capability_events` hold diffs.

## Configuration

Environment variables (see `.env.example`):

| Variable | Default | Meaning |
| --- | --- | --- |
| `FHIRVIEWER_SECRET_KEY` | required | Key material for encrypting stored credentials |
| `FHIRVIEWER_DB` | `/data/fhirviewer.db` in Docker | SQLite path |
| `FHIRVIEWER_TZ` | `UTC` | Display timezone |
| `FHIRVIEWER_CONCURRENCY` | `4` | Parallel count requests per server |
| `FHIRVIEWER_REQUEST_TIMEOUT` | `20` | Seconds for metadata/count reads |
| `FHIRVIEWER_STATUS_TIMEOUT` | `10` | Seconds for status probes |
| `FHIRVIEWER_WORKER_TICK` | `2` | Scheduler tick seconds |
| `FHIRVIEWER_WORKERS` | `8` | Worker thread pool size |
| `FHIRVIEWER_RAW_RETENTION_DAYS` | `7` | Raw count retention |
| `FHIRVIEWER_HOURLY_RETENTION_DAYS` | `90` | Hourly rollup retention |

Per-server intervals are editable in the UI.

## Development

```sh
make build    # build the image
make test     # pytest inside the image
make up       # start ui + worker + migrate
make logs
make down
```

## Limitations in v1

- No app login yet; bind it to localhost/LAN or put a reverse proxy in front.
- No cross-server comparison view and no alerting.
- No client-credentials / SMART backend services.
- Counts are exact only when the server returns `Bundle.total` for `_summary=count`.
