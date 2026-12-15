from __future__ import annotations

import base64
import json
import random
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any

import httpx

from ..settings import get_settings

RETRYABLE_STATUS = {429, 500, 502, 503, 504}
UNSUPPORTED_STATUS = {400, 404, 405, 406, 422}


class FhirError(RuntimeError):
    pass


@dataclass(frozen=True)
class AuthConfig:
    mode: str = "none"
    username: str | None = None
    password: str | None = None
    token: str | None = None
    headers: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_payload(cls, payload: dict[str, Any] | None) -> "AuthConfig":
        payload = payload or {"mode": "none"}
        return cls(
            mode=str(payload.get("mode") or "none").lower(),
            username=payload.get("username"),
            password=payload.get("password"),
            token=payload.get("token"),
            headers={str(k): str(v) for k, v in (payload.get("headers") or {}).items()},
        )

    def http_headers(self) -> dict[str, str]:
        if self.mode == "basic" and self.username is not None:
            raw = f"{self.username}:{self.password or ''}".encode("utf-8")
            return {"Authorization": "Basic " + base64.b64encode(raw).decode("ascii")}
        if self.mode == "bearer" and self.token:
            return {"Authorization": f"Bearer {self.token}"}
        if self.mode == "headers":
            return {k: v for k, v in self.headers.items() if k and v}
        return {}


@dataclass
class ProbeResult:
    ok: bool
    http_status: int | None
    latency_ms: int
    error: str | None
    fallback: bool = False


@dataclass
class MetadataResult:
    not_modified: bool
    http_status: int
    document: dict[str, Any] | None
    etag: str | None
    latency_ms: int


@dataclass
class CountResult:
    count: int | None
    status: str
    http_status: int | None = None
    error: str | None = None
    latency_ms: int | None = None


class FhirClient:
    def __init__(
        self,
        base_url: str,
        auth: AuthConfig | None = None,
        timeout: float | None = None,
    ) -> None:
        settings = get_settings()
        self.base_url = base_url.rstrip("/")
        self.auth = auth or AuthConfig()
        self.timeout = timeout or settings.request_timeout
        headers = {
            "Accept": "application/fhir+json",
            "User-Agent": settings.user_agent,
            **self.auth.http_headers(),
        }
        self._client = httpx.Client(
            headers=headers,
            timeout=httpx.Timeout(connect=5.0, read=self.timeout, write=10.0, pool=5.0),
            follow_redirects=True,
        )

    def __enter__(self) -> "FhirClient":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def url(self, path: str = "") -> str:
        path = path.lstrip("/")
        return f"{self.base_url}/{path}" if path else self.base_url

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
        stream: bool = False,
    ) -> httpx.Response:
        attempt = 0
        while True:
            request = self._client.build_request(
                method,
                self.url(path),
                params=params,
                headers=headers,
                timeout=timeout,
            )
            response = self._client.send(request, stream=stream)
            if response.status_code in RETRYABLE_STATUS and attempt < 2:
                retry_after = response.headers.get("Retry-After", "")
                if retry_after.isdigit():
                    delay = float(min(int(retry_after), 10))
                else:
                    delay = (2**attempt) + random.uniform(0, 0.5)
                response.close()
                time.sleep(delay)
                attempt += 1
                continue
            return response

    def probe(self) -> ProbeResult:
        settings = get_settings()
        start = time.perf_counter()
        fallback = False
        response: httpx.Response | None = None
        try:
            response = self._request(
                "GET",
                "metadata",
                params={"_elements": "id"},
                timeout=settings.status_timeout,
            )
            if response.status_code in UNSUPPORTED_STATUS:
                fallback = True
                response.close()
                response = self._request(
                    "GET",
                    "metadata",
                    timeout=settings.status_timeout,
                    stream=True,
                )
            latency = int((time.perf_counter() - start) * 1000)
            ok = 200 <= response.status_code < 300
            return ProbeResult(
                ok=ok,
                http_status=response.status_code,
                latency_ms=latency,
                error=None if ok else f"HTTP {response.status_code}",
                fallback=fallback,
            )
        except httpx.TimeoutException:
            return ProbeResult(
                ok=False,
                http_status=None,
                latency_ms=int((time.perf_counter() - start) * 1000),
                error="timeout",
                fallback=fallback,
            )
        except httpx.HTTPError as exc:
            return ProbeResult(
                ok=False,
                http_status=None,
                latency_ms=int((time.perf_counter() - start) * 1000),
                error=str(exc)[:300],
                fallback=fallback,
            )
        finally:
            if response is not None:
                response.close()

    def fetch_metadata(self, etag: str | None = None) -> MetadataResult:
        settings = get_settings()
        start = time.perf_counter()
        headers = {"If-None-Match": etag} if etag else None
        response: httpx.Response | None = None
        try:
            response = self._request(
                "GET",
                "metadata",
                headers=headers,
                timeout=settings.request_timeout,
            )
            latency = int((time.perf_counter() - start) * 1000)
            if response.status_code == 304:
                return MetadataResult(True, 304, None, response.headers.get("ETag"), latency)
            if response.status_code >= 400:
                raise FhirError(f"HTTP {response.status_code} fetching CapabilityStatement")
            try:
                document = response.json()
            except json.JSONDecodeError as exc:
                raise FhirError("CapabilityStatement is not valid JSON") from exc
            if not isinstance(document, dict) or document.get("resourceType") != "CapabilityStatement":
                raise FhirError("response is not a CapabilityStatement")
            return MetadataResult(
                False,
                response.status_code,
                document,
                response.headers.get("ETag"),
                latency,
            )
        except httpx.TimeoutException as exc:
            raise FhirError("timeout fetching CapabilityStatement") from exc
        except httpx.HTTPError as exc:
            raise FhirError(str(exc)[:300]) from exc
        finally:
            if response is not None:
                response.close()

    def count_type(self, resource_type: str) -> CountResult:
        time.sleep(random.uniform(0, 0.15))
        start = time.perf_counter()
        response: httpx.Response | None = None
        try:
            response = self._request(
                "GET",
                resource_type,
                params={"_summary": "count"},
                timeout=self.timeout,
            )
            latency = int((time.perf_counter() - start) * 1000)
            code = response.status_code
            if 200 <= code < 300:
                try:
                    document = response.json()
                except json.JSONDecodeError:
                    return CountResult(None, "error", code, "invalid JSON", latency)
                if not isinstance(document, dict) or document.get("resourceType") != "Bundle":
                    return CountResult(None, "partial", code, "response is not a Bundle", latency)
                total = document.get("total")
                if isinstance(total, int) and not isinstance(total, bool):
                    return CountResult(total, "ok", code, None, latency)
                return CountResult(None, "partial", code, "Bundle has no total", latency)
            if code in UNSUPPORTED_STATUS:
                return CountResult(None, "unsupported", code, f"HTTP {code}", latency)
            if code in (401, 403):
                return CountResult(None, "error", code, f"HTTP {code} (auth)", latency)
            return CountResult(None, "error", code, f"HTTP {code}", latency)
        except httpx.TimeoutException:
            return CountResult(None, "timeout", None, "timeout")
        except httpx.HTTPError as exc:
            return CountResult(None, "error", None, str(exc)[:300])
        finally:
            if response is not None:
                response.close()

    def count_all(
        self, resource_types: list[str], concurrency: int | None = None
    ) -> dict[str, CountResult]:
        concurrency = max(1, concurrency or get_settings().concurrency)
        results: dict[str, CountResult] = {}
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            futures = {pool.submit(self.count_type, rtype): rtype for rtype in resource_types}
            for future in as_completed(futures):
                rtype = futures[future]
                try:
                    results[rtype] = future.result()
                except Exception as exc:  # defensive: a worker must never abort the sweep
                    results[rtype] = CountResult(None, "error", None, str(exc)[:300])
        return results
