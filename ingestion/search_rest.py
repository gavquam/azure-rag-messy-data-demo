"""
search_rest.py  -  Tiny keyless REST helper for Azure AI Search control-plane ops.

Uses Entra ID (DefaultAzureCredential) bearer tokens against the management
data-plane REST API so we can configure PREVIEW features (Document Intelligence
Layout skill, AIServicesByIdentity, index projections) exactly as authored in the
JSON templates - no admin API keys anywhere.
"""
from __future__ import annotations

import json
import os
import time

import requests
from azure.identity import DefaultAzureCredential

# Preview API version that supports DocumentIntelligenceLayoutSkill,
# AIServicesByIdentity (keyless skillset billing), and index projections.
API_VERSION = "2024-11-01-preview"
SEARCH_SCOPE = "https://search.azure.com/.default"


class SearchRestClient:
    def __init__(self, endpoint: str, credential: DefaultAzureCredential):
        self.endpoint = endpoint.rstrip("/")
        self._cred = credential

    def _headers(self) -> dict:
        token = self._cred.get_token(SEARCH_SCOPE).token
        return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    def _url(self, kind: str, name: str) -> str:
        return f"{self.endpoint}/{kind}/{name}?api-version={API_VERSION}"

    def _request(self, method: str, url: str, *, body: dict | None = None,
                 timeout: int = 120, retries: int = 10) -> requests.Response:
        """Issue a request, retrying transient network/SSL/5xx failures with backoff.
        Corporate NAT / proxy TLS inspection can drop the handshake in bursts of
        several consecutive failures before recovering; retry patiently (each attempt
        opens a fresh connection via Connection: close) rather than fail the run."""
        last_exc: Exception | None = None
        for attempt in range(retries):
            try:
                headers = self._headers()
                headers["Connection"] = "close"
                r = requests.request(
                    method, url, headers=headers,
                    data=json.dumps(body) if body is not None else None,
                    timeout=timeout,
                )
                if r.status_code in (429, 500, 502, 503, 504):
                    raise RuntimeError(f"transient HTTP {r.status_code}")
                return r
            except (requests.exceptions.SSLError, requests.exceptions.ConnectionError,
                    requests.exceptions.Timeout, RuntimeError) as exc:
                last_exc = exc
                wait = min(2 ** attempt, 20)
                print(f"    transient error ({type(exc).__name__}); retry {attempt + 1}/{retries} in {wait}s")
                time.sleep(wait)
        raise RuntimeError(f"{method} {url} failed after {retries} retries: {last_exc}")

    def put(self, kind: str, name: str, body: dict) -> None:
        """Idempotent create-or-update of an index/datasource/skillset/indexer."""
        r = self._request("PUT", self._url(kind, name), body=body)
        # 409 "conflicting update / no change was made" => resource already matches; benign.
        if r.status_code == 409:
            print(f"    upserted {kind}/{name} (no change)")
            return
        if r.status_code not in (200, 201, 204):
            raise RuntimeError(f"PUT {kind}/{name} failed [{r.status_code}]: {r.text}")
        print(f"    upserted {kind}/{name}")

    def delete(self, kind: str, name: str) -> None:
        """Delete a resource if it exists (404 is treated as success)."""
        r = self._request("DELETE", self._url(kind, name))
        if r.status_code not in (200, 204, 404):
            raise RuntimeError(f"DELETE {kind}/{name} failed [{r.status_code}]: {r.text}")
        if r.status_code != 404:
            print(f"    deleted {kind}/{name}")

    def run_indexer(self, name: str) -> None:
        r = self._request("POST", f"{self.endpoint}/indexers/{name}/run?api-version={API_VERSION}",
                          timeout=60)
        # 409 = an invocation is already in progress (indexers auto-run on creation);
        # that's fine - we'll just wait on the in-flight run.
        if r.status_code == 409:
            print(f"    indexer {name} already running")
            return
        if r.status_code not in (202, 200):
            raise RuntimeError(f"run indexer {name} failed [{r.status_code}]: {r.text}")
        print(f"    started indexer {name}")

    def wait_for_indexer(self, name: str, timeout_s: int = 600) -> str:
        """Poll indexer status until it leaves 'inProgress'. Returns final status."""
        deadline = time.time() + timeout_s
        last = "unknown"
        while time.time() < deadline:
            r = self._request("GET", f"{self.endpoint}/indexers/{name}/status?api-version={API_VERSION}",
                              timeout=60)
            r.raise_for_status()
            status = r.json().get("lastResult") or {}
            last = status.get("status", "unknown")
            if last in ("success", "transientFailure", "error"):
                items = status.get("itemsProcessed", 0)
                failed = status.get("itemsFailed", 0)
                print(f"    indexer {name}: {last} (processed={items}, failed={failed})")
                errs = status.get("errors") or []
                for e in errs[:3]:
                    print(f"      ! {e.get('errorMessage', e)}")
                return last
            time.sleep(5)
        print(f"    indexer {name}: timed out (last status '{last}')")
        return last


def load_template(path: str, substitutions: dict) -> dict:
    """Load a JSON definition template and replace {{PLACEHOLDER}} tokens."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    for key, value in substitutions.items():
        text = text.replace("{{" + key + "}}", str(value))
    leftover = [tok for tok in ("{{",) if tok in text]
    if leftover:
        # Surface unfilled placeholders early rather than sending bad JSON.
        raise ValueError(f"Unfilled placeholders remain in {os.path.basename(path)}")
    return json.loads(text)
