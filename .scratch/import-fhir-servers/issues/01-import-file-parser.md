# Import-file parser and validator

Status: resolved
Spec: ../spec.md

## Goal

Parse one JSON or CSV **Import file** into an **Import preview** of valid rows,
invalid rows, and duplicates, with defaults and strict validation.

## Acceptance

- JSON accepts only `{"servers": [...]}` and rejects unknown top-level keys.
- CSV requires exactly the documented columns; order is flexible.
- Only `name` and `base_url` are required; other fields use Add-server defaults.
- Auth supports `none`, `basic`, `bearer`, and `headers`; mode-mismatched
  credentials are rejected.
- Base URLs are normalised and compared first-wins within the file and against
  existing **Servers**.
- Intervals fall within Add-server bounds and are whole minutes.
- `csv_template()` and `json_template()` produce importable files.

## Result

Implemented in `src/fhirviewer/importer.py`; covered by `tests/test_import.py`.
