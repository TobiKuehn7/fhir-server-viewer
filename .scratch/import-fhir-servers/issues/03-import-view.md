# Import servers view

Status: resolved
Spec: ../spec.md

## Goal

Add the `?import=1` Streamlit view for importing one **Import file**, previewing
it, confirming, and reading the result.

## Acceptance

- Upload control accepts `.json` and `.csv`; nothing is written before confirm.
- Preview shows valid, invalid, and duplicate rows with per-row details.
- Preview never renders usernames, passwords, tokens, or header values.
- File-level errors are shown instead of a traceback.
- Confirming imports only valid rows and shows imported/skipped/invalid counts.
- The view stays open after confirming, with **Back to overview** and
  **Import another file** actions.
- CSV and JSON templates are downloadable.

## Result

Implemented in `src/fhirviewer/ui/views/import_servers.py`.
