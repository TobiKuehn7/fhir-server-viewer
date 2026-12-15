from __future__ import annotations

import httpx
import pytest
import respx

from fhirviewer.fhir import FhirClient

BASE = "https://example.test/baseR4"


def client() -> FhirClient:
    return FhirClient(BASE)


@respx.mock
def test_count_ok() -> None:
    respx.get(url__startswith=f"{BASE}/Patient").mock(
        return_value=httpx.Response(200, json={"resourceType": "Bundle", "total": 42})
    )
    with client() as fhir:
        result = fhir.count_type("Patient")
    assert result.status == "ok"
    assert result.count == 42
    assert result.http_status == 200


@respx.mock
def test_count_without_total_is_partial() -> None:
    respx.get(url__startswith=f"{BASE}/Patient").mock(
        return_value=httpx.Response(200, json={"resourceType": "Bundle"})
    )
    with client() as fhir:
        result = fhir.count_type("Patient")
    assert result.status == "partial"
    assert result.count is None


@respx.mock
def test_count_unsupported() -> None:
    respx.get(url__startswith=f"{BASE}/Patient").mock(
        return_value=httpx.Response(400, json={"resourceType": "OperationOutcome"})
    )
    with client() as fhir:
        result = fhir.count_type("Patient")
    assert result.status == "unsupported"
    assert result.http_status == 400


@respx.mock
def test_count_auth_error() -> None:
    respx.get(url__startswith=f"{BASE}/Patient").mock(
        return_value=httpx.Response(401)
    )
    with client() as fhir:
        result = fhir.count_type("Patient")
    assert result.status == "error"
    assert "auth" in (result.error or "")


@respx.mock
def test_count_timeout() -> None:
    respx.get(url__startswith=f"{BASE}/Patient").mock(
        side_effect=httpx.TimeoutException("slow")
    )
    with client() as fhir:
        result = fhir.count_type("Patient")
    assert result.status == "timeout"


@respx.mock
def test_probe_ok() -> None:
    respx.get(f"{BASE}/metadata").mock(
        return_value=httpx.Response(200, json={"resourceType": "CapabilityStatement"})
    )
    with client() as fhir:
        probe = fhir.probe()
    assert probe.ok is True
    assert probe.http_status == 200
    assert probe.latency_ms >= 0


@respx.mock
def test_probe_failure() -> None:
    respx.get(f"{BASE}/metadata").mock(return_value=httpx.Response(503))
    with client() as fhir:
        probe = fhir.probe()
    assert probe.ok is False
    assert probe.http_status == 503


@respx.mock
def test_fetch_metadata_rejects_non_capability() -> None:
    respx.get(f"{BASE}/metadata").mock(
        return_value=httpx.Response(200, json={"resourceType": "Patient"})
    )
    with client() as fhir:
        with pytest.raises(Exception):
            fhir.fetch_metadata()


@respx.mock
def test_count_all_collects_results() -> None:
    respx.get(url__startswith=f"{BASE}/Patient").mock(
        return_value=httpx.Response(200, json={"resourceType": "Bundle", "total": 1})
    )
    respx.get(url__startswith=f"{BASE}/Observation").mock(
        return_value=httpx.Response(200, json={"resourceType": "Bundle", "total": 2})
    )
    with client() as fhir:
        results = fhir.count_all(["Patient", "Observation"], concurrency=2)
    assert results["Patient"].count == 1
    assert results["Observation"].count == 2
