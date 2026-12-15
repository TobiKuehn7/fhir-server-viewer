# Navigation and documentation

Status: resolved
Spec: ../spec.md

## Goal

Make the import view reachable and document the **Import file** contract.

## Acceptance

- The sidebar links to the import view.
- The empty overview state links to the import view.
- README explains both file formats, required columns, auth modes, duplicate
  handling, and whole-minute intervals.

## Result

Implemented in `src/fhirviewer/ui/app.py`,
`src/fhirviewer/ui/views/overview.py`, and `README.md`.
