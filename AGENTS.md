# AGENTS.md

Self-hosted Streamlit UI + background worker monitoring FHIR servers, sharing one SQLite volume. Runtime is Docker-only; there is no local Python/venv workflow (README: "There is no local Python setup").

## Commands

- `cp .env.example .env` is required before any `docker compose`/`make` command — `compose.yaml` declares `env_file: [".env"]` explicitly, even for tests.
- Run tests inside the image: `make test` (`docker compose run --rm --no-deps worker pytest`).
- Single test: `docker compose run --rm --no-deps worker pytest tests/test_counts.py -k NAME`.
- `make test` does **not** rebuild the image. The Dockerfile copies `src/` and `tests/` at build time, so run `make build` after code/test edits or you will test stale code.
- `make up` builds and starts `migrate` → `worker` + `ui`; `make migrate` runs `alembic upgrade head`; UI at http://localhost:8501.
- No lint/typecheck/format config exists; `pytest` is the only check (config in `pyproject.toml`).

## Architecture / entrypoints

- UI entrypoint: `src/fhirviewer/ui/app.py` (Streamlit, launched via `python -m streamlit run src/fhirviewer/ui/app.py` in compose). Worker entrypoint: `python -m fhirviewer.worker` → `worker/scheduler.py:main`.
- The UI never calls FHIR servers. Actions insert a `RefreshRequest` row; the worker polls pending requests every `FHIRVIEWER_WORKER_TICK` (default 2s) and runs them in a thread pool (`worker/jobs.py`). Scheduling and per-server locking live in `worker/scheduler.py`.
- Jobs record every run in `poll_runs`; status probes use `GET /metadata?_elements=id` with fallback; metadata snapshots are gzipped JSON in `capability_blobs` keyed by semantic hash from `fhir/capability.py:normalize_capability`/`capability_hash` (volatile fields ignored); counts come from `_summary=count` and roll up hourly/daily in `rollups.py`.
- Settings (`settings.py`) are read from env once per process via `@lru_cache`; changes require container restart.
- DB is SQLite in WAL mode with 15s busy timeout and `PRAGMA foreign_keys=ON` (`db.py`); multi-process contention is expected between UI, worker, and migrate. Use `commit_with_retry` for write commits susceptible to lock contention.

## Migrations & data

- Alembic uses `migrations/env.py`, which ignores `sqlalchemy.url` in `alembic.ini` and resolves the DB via `fhirviewer.db.get_engine()` / `FHIRVIEWER_DB`.
- Existing migration `0001_initial.py` is just `Base.metadata.create_all`; tests build schema with `Base.metadata.create_all` (`tests/conftest.py`), so tests do not validate migration changes. Add a new Alembic revision for schema changes and run `make migrate`.
- `FHIRVIEWER_SECRET_KEY` encrypts stored auth payloads (`crypto.py`); changing it makes existing server credentials undecryptable.

## Tests

- `tests/conftest.py` sets `FHIRVIEWER_SECRET_KEY=test-secret`, provides an in-memory SQLite `session` fixture (StaticPool), and HTTP is mocked with `respx`. Use that fixture rather than touching real DB/files.
- `tests/fixtures/hapi_capability.json` is the sample CapabilityStatement fixture.

## Agent skills

### Issue tracker

Issues and specs live as local markdown files under `.scratch/`. See `docs/agents/issue-tracker.md`.

### Triage labels

Default five-role vocabulary (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context layout (`GLOSSARY.md` + `docs/adr/` at repo root). See `docs/agents/domain.md`.
