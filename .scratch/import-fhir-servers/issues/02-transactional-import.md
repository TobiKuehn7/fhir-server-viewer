# Transactional batch import

Status: resolved
Spec: ../spec.md

## Goal

Persist the valid rows of an **Import preview** as **Servers** in one
transaction, with encrypted credentials and queued **Refresh requests**.

## Acceptance

- One commit for the whole batch; any failure leaves no imported servers.
- Credentials use the existing `encrypt_json` path; `none` stores no payload.
- Duplicates found at persist time are skipped, never overwritten.
- Each enabled imported server gets one pending `full` **Refresh request**.
- Disabled imported servers are not refreshed until enabled.

## Result

Implemented as `import_servers()` in `src/fhirviewer/importer.py`; covered by
`tests/test_import.py`.
