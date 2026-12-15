# Import FHIR servers from a file

Status: ready-for-agent
Issue: #2

## Problem Statement

Adding servers one at a time through the **Add server** form is slow when an operator already has a list of FHIR servers, for example from a spreadsheet or another environment. There is no way to bulk-create servers with their tags, polling intervals, and static credentials.

## Solution

Add an **Import servers** view to the Streamlit UI. An operator imports one **Import file**, reviews a preview of valid, invalid, and duplicate rows, and confirms. Valid rows become **Servers** with the same defaults and credential encryption as manually added servers. Each enabled imported server gets a queued **Refresh request** so the worker starts monitoring it immediately.

## User Stories

1. As an operator, I want to import a JSON **Import file** containing multiple servers, so that I can onboard an environment without filling the form repeatedly.
2. As an operator, I want to import a CSV **Import file** exported from a spreadsheet, so that I can use the tool my team already uses.
3. As an operator, I want to provide only a name and base URL per server, so that sensible defaults are applied.
4. As an operator, I want to set tags during import, so that imported servers can be filtered in the overview.
5. As an operator, I want to import servers as disabled, so that I can prepare an environment before monitoring starts.
6. As an operator, I want to override status, count, and metadata intervals during import, so that imported servers match their intended polling policy.
7. As an operator, I want to import servers with no authentication, basic authentication, bearer tokens, or custom headers, so that all currently supported auth modes are usable in bulk.
8. As an operator, I want imported credentials encrypted with the application secret, so that files are not the only protection for stored credentials.
9. As an operator, I want a preview of every row before anything is written, so that I can catch mistakes before creating servers.
10. As an operator, I want invalid rows reported with row numbers and clear reasons, so that I can fix the **Import file** and import it again.
11. As an operator, I want valid rows imported even when other rows are invalid, so that one bad line does not block the whole batch.
12. As an operator, I want existing servers skipped rather than overwritten, so that an import cannot silently change credentials or settings.
13. As an operator, I want duplicate base URLs within one file handled first-wins, so that repeated entries are predictable.
14. As an operator, I want to see imported, skipped, and invalid counts after confirming, so that I know exactly what happened.
15. As an operator, I want credentials never shown in the preview or error messages, so that secrets are not exposed on screen.
16. As an operator, I want downloadable JSON and CSV templates, so that I can start from a correct file shape.
17. As an operator, I want enabled imported servers to start polling immediately, so that I do not have to trigger a refresh manually.
18. As an operator, I want to return to the overview after an import, so that I can see the new servers in context.
19. As a maintainer, I want import validation and persistence tested without Streamlit, so that the file contract can evolve safely.
20. As a maintainer, I want one transaction for the whole confirmed batch, so that a database failure does not leave a partially applied import.

## Implementation Decisions

- Add a pure import module that parses and validates files into a preview of valid rows, invalid rows, and duplicate rows. It also persists a confirmed batch.
- The UI is a dedicated `?import=1` view linked from the sidebar and the empty overview state. The preview and result stay on the import view; a button returns to the overview.
- JSON accepts exactly one top-level shape: `{"servers": [...]}`. Any other top-level shape or unknown top-level key is a file-level error.
- CSV requires a header row with exactly the supported columns; unknown or missing columns are file-level errors. Column order is flexible.
- Supported per-server fields: `name`, `base_url`, `tags`, `enabled`, `status_interval_s`, `counts_interval_s`, `metadata_interval_s`, `auth`.
- JSON `auth` is an object with `mode` and only the fields valid for that mode. CSV uses flat `auth_mode`, `username`, `password`, `token`, and `headers` columns.
- Auth modes are the existing four: `none`, `basic`, `bearer`, `headers`. Unknown modes, unknown fields, and credentials for the wrong mode are row errors.
- Defaults match the model and Add server form: `enabled=true`, status 120s, counts 600s, metadata 3600s, tags `[]`, auth `none`.
- Interval bounds match the Add server form: status 60–3600s, counts 60–86400s, metadata 300–86400s, all in whole minutes so the edit form cannot silently round them.
- Base URLs must be absolute `http`/`https` URLs. A normalized base URL is trimmed and has trailing `/` characters removed for duplicate comparison.
- Duplicate rows are skipped against existing servers and earlier rows in the same file. The first valid occurrence wins; duplicates never update existing data.
- Preview shows name, base URL, tags, enabled, auth mode, intervals, and a status of valid/invalid/duplicate. It never shows usernames, passwords, tokens, or header values.
- Confirmed imports run in one transaction. Each enabled created server gets a pending `full` **Refresh request** from the UI; disabled servers wait until they are enabled.
- Imported servers are not probed during preview. The queued worker refresh reports connectivity and authentication failures asynchronously.
- No database schema change is needed.

## Testing Decisions

- Test at the import module seam: file parsing/validation through `parse_import_file`, and persistence through the batch import function using the existing in-memory SQLite `session` fixture.
- Good tests describe observable behavior from the operator's perspective: accepted file shapes, defaults, validation errors, duplicate handling, encrypted credentials, created refresh requests, and first-wins ordering. Avoid asserting private helpers.
- Prior art: `tests/test_crypto.py` tests the encryption seam, and `tests/test_counts.py` uses plain behavior-focused assertions. No Streamlit UI tests exist.

## Out of Scope

- Updating existing servers from an import file.
- Probing servers during preview.
- Client-credentials, SMART backend services, or other auth modes not currently supported.
- Importing historical snapshots, counts, capability events, or poll runs.
- Multi-file imports or background/streaming imports.
- Database schema migrations.

## Further Notes

- The file contract is intentionally strict so typos do not silently create servers without the intended credentials.
- CSV is a flat representation; JSON is the richer format for nested auth and tags.
- The import view offers downloadable CSV and JSON templates, including a filled example.
