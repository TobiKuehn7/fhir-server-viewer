from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any


@dataclass
class DiffResult:
    summary: str
    changes: list[dict[str, Any]] = field(default_factory=list)


def _server_rest(document: dict[str, Any]) -> dict[str, Any]:
    rest_entries = document.get("rest") or []
    for entry in rest_entries:
        if (entry.get("mode") or "server") == "server":
            return entry
    return rest_entries[0] if rest_entries else {}


def normalize_capability(document: dict[str, Any]) -> dict[str, Any]:
    """Semantic subset of a CapabilityStatement, ignoring volatile fields."""
    rest = _server_rest(document)
    resources: dict[str, dict[str, list[str]]] = {}
    for resource in rest.get("resource") or []:
        rtype = resource.get("type")
        if not rtype:
            continue
        interactions = sorted(
            {i.get("code") for i in resource.get("interaction") or [] if i.get("code")}
        )
        search_params = sorted(
            {s.get("name") for s in resource.get("searchParam") or [] if s.get("name")}
        )
        resources[rtype] = {
            "interactions": interactions,
            "searchParams": search_params,
        }
    software = document.get("software") or {}
    return {
        "fhirVersion": document.get("fhirVersion"),
        "status": document.get("status"),
        "software": {
            "name": software.get("name"),
            "version": software.get("version"),
        },
        "format": sorted({fmt for fmt in document.get("format") or [] if fmt}),
        "resources": resources,
    }


def capability_hash(normalized: dict[str, Any]) -> str:
    canonical = json.dumps(normalized, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def searchable_types(normalized: dict[str, Any]) -> list[str]:
    resources = normalized.get("resources") or {}
    return sorted(
        rtype
        for rtype, info in resources.items()
        if "search-type" in (info.get("interactions") or [])
    )


def _names(values: list[str], limit: int = 3) -> str:
    shown = ", ".join(values[:limit])
    if len(values) > limit:
        shown += f" (+{len(values) - limit} more)"
    return shown


def diff_capabilities(
    old: dict[str, Any] | None, new: dict[str, Any]
) -> DiffResult:
    if old is None:
        return DiffResult("Initial capability snapshot", [])

    changes: list[dict[str, Any]] = []
    summary: list[str] = []

    for field_name in ("fhirVersion", "status"):
        if old.get(field_name) != new.get(field_name):
            changes.append(
                {
                    "area": "core",
                    "kind": "changed",
                    "path": field_name,
                    "old": old.get(field_name),
                    "new": new.get(field_name),
                }
            )
            summary.append(f"{field_name} {old.get(field_name)} -> {new.get(field_name)}")

    old_software = old.get("software") or {}
    new_software = new.get("software") or {}
    for field_name in ("name", "version"):
        if old_software.get(field_name) != new_software.get(field_name):
            changes.append(
                {
                    "area": "software",
                    "kind": "changed",
                    "path": f"software.{field_name}",
                    "old": old_software.get(field_name),
                    "new": new_software.get(field_name),
                }
            )
            summary.append(
                f"software {field_name} {old_software.get(field_name)} -> {new_software.get(field_name)}"
            )

    old_formats = set(old.get("format") or [])
    new_formats = set(new.get("format") or [])
    for value in sorted(new_formats - old_formats):
        changes.append({"area": "format", "kind": "added", "path": "format", "new": value})
    for value in sorted(old_formats - new_formats):
        changes.append({"area": "format", "kind": "removed", "path": "format", "old": value})
    if old_formats != new_formats:
        summary.append(f"formats +{len(new_formats - old_formats)} / -{len(old_formats - new_formats)}")

    old_resources = old.get("resources") or {}
    new_resources = new.get("resources") or {}
    added = sorted(set(new_resources) - set(old_resources))
    removed = sorted(set(old_resources) - set(new_resources))
    for rtype in added:
        changes.append({"area": "resource", "kind": "added", "path": rtype})
    for rtype in removed:
        changes.append({"area": "resource", "kind": "removed", "path": rtype})
    if added:
        summary.append(f"+{len(added)} resource types ({_names(added)})")
    if removed:
        summary.append(f"-{len(removed)} resource types ({_names(removed)})")

    added_interactions = 0
    removed_interactions = 0
    for rtype in sorted(set(old_resources) & set(new_resources)):
        old_info = old_resources[rtype] or {}
        new_info = new_resources[rtype] or {}
        old_interactions = set(old_info.get("interactions") or [])
        new_interactions = set(new_info.get("interactions") or [])
        for value in sorted(new_interactions - old_interactions):
            changes.append(
                {
                    "area": "interaction",
                    "kind": "added",
                    "path": f"{rtype}.interaction",
                    "new": value,
                }
            )
            added_interactions += 1
        for value in sorted(old_interactions - new_interactions):
            changes.append(
                {
                    "area": "interaction",
                    "kind": "removed",
                    "path": f"{rtype}.interaction",
                    "old": value,
                }
            )
            removed_interactions += 1

        old_params = set(old_info.get("searchParams") or [])
        new_params = set(new_info.get("searchParams") or [])
        if old_params != new_params:
            changes.append(
                {
                    "area": "search_params",
                    "kind": "changed",
                    "path": rtype,
                    "added": sorted(new_params - old_params),
                    "removed": sorted(old_params - new_params),
                }
            )

    if added_interactions:
        summary.append(f"+{added_interactions} interactions")
    if removed_interactions:
        summary.append(f"-{removed_interactions} interactions")

    search_param_changes = [c for c in changes if c["area"] == "search_params"]
    if search_param_changes:
        added_params = sum(len(c.get("added") or []) for c in search_param_changes)
        removed_params = sum(len(c.get("removed") or []) for c in search_param_changes)
        summary.append(
            f"search params +{added_params} / -{removed_params} across "
            f"{len(search_param_changes)} types"
        )

    return DiffResult("; ".join(summary) if summary else "No semantic change", changes)


def capability_facts(normalized: dict[str, Any]) -> dict[str, Any]:
    resources = normalized.get("resources") or {}
    return {
        "fhirVersion": normalized.get("fhirVersion"),
        "status": normalized.get("status"),
        "software": (normalized.get("software") or {}).get("name"),
        "softwareVersion": (normalized.get("software") or {}).get("version"),
        "formats": normalized.get("format") or [],
        "resourceTypes": len(resources),
        "searchableTypes": len(searchable_types(normalized)),
    }
