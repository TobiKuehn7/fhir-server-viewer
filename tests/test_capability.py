from __future__ import annotations

import copy
import json
from pathlib import Path

from fhirviewer.fhir.capability import (
    capability_hash,
    diff_capabilities,
    normalize_capability,
    searchable_types,
)

FIXTURE = Path(__file__).parent / "fixtures" / "hapi_capability.json"


def load_document() -> dict:
    return json.loads(FIXTURE.read_text())


def test_normalize_ignores_volatile_fields() -> None:
    document = load_document()
    changed = copy.deepcopy(document)
    changed["date"] = "2030-01-01"
    changed["meta"]["lastUpdated"] = "2030-01-01T00:00:00Z"

    first = normalize_capability(document)
    second = normalize_capability(changed)

    assert capability_hash(first) == capability_hash(second)
    assert first["fhirVersion"] == "4.0.1"
    assert "Patient" in first["resources"]
    assert "search-type" in first["resources"]["Patient"]["interactions"]


def test_searchable_types() -> None:
    normalized = normalize_capability(load_document())
    types = searchable_types(normalized)
    assert "Patient" in types
    assert "Observation" in types


def test_diff_detects_software_version_and_resource_changes() -> None:
    old = normalize_capability(load_document())
    new = copy.deepcopy(old)
    new["software"]["version"] = "99.0.0"
    new["resources"]["Device"] = {"interactions": ["read"], "searchParams": []}
    new["resources"]["Patient"]["interactions"].remove("search-type")
    new["resources"]["Observation"]["searchParams"].append("custom-param")

    result = diff_capabilities(old, new)

    assert "software version" in result.summary
    assert "+1 resource types" in result.summary
    areas = {change["area"] for change in result.changes}
    assert {"software", "resource", "interaction", "search_params"} <= areas
    device = next(c for c in result.changes if c["area"] == "resource")
    assert device["path"] == "Device"
    removed_interaction = next(
        c
        for c in result.changes
        if c["area"] == "interaction" and c["kind"] == "removed"
    )
    assert removed_interaction["old"] == "search-type"
    search_change = next(c for c in result.changes if c["area"] == "search_params")
    assert search_change["added"] == ["custom-param"]


def test_diff_is_empty_for_identical_capability() -> None:
    normalized = normalize_capability(load_document())
    result = diff_capabilities(normalized, copy.deepcopy(normalized))
    assert result.changes == []
    assert result.summary == "No semantic change"


def test_initial_diff() -> None:
    result = diff_capabilities(None, normalize_capability(load_document()))
    assert result.changes == []
    assert "Initial" in result.summary
