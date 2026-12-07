"""A small, dependency-free client for the SIE HTTP API.

Endpoints used (JSON wire format, Bearer auth):
  POST /v1/score/{model}      rerank items against a query
  POST /v1/extract/{model}    entities, classifications, Decide answers, OCR, documents, speech
  POST /v1/generate/{model}   text generation (used for the guard model)

Every call is timed and logged in `calls`, so the report can show exactly
which SIE models did the work for each message.
"""
from __future__ import annotations

import base64
import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import Settings


class SIEError(RuntimeError):
    pass


@dataclass
class Call:
    endpoint: str
    model: str
    ms: int
    ok: bool
    error: str | None = None


@dataclass
class SIEClient:
    settings: Settings
    timeout_s: float = 120.0
    calls: list[Call] = field(default_factory=list)

    @property
    def live(self) -> bool:
        return self.settings.live

    # ---- transport -------------------------------------------------------
    def _post(self, endpoint: str, model: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not self.live:
            raise SIEError("SIE is not configured (set SIE_API_KEY or drop --offline)")
        model_path = model.replace("/", "__") if endpoint == "generate" else model
        url = f"{self.settings.base_url}/v1/{endpoint}/{model_path}"
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={
                "Authorization": f"Bearer {self.settings.api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "vasooli/0.1",
            },
        )
        start = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            self._log(endpoint, model, start, False, f"HTTP {exc.code}: {detail}")
            raise SIEError(f"{endpoint}/{model}: HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            self._log(endpoint, model, start, False, str(exc))
            raise SIEError(f"{endpoint}/{model}: {exc}") from exc
        self._log(endpoint, model, start, True)
        return body

    def _log(self, endpoint: str, model: str, start: float, ok: bool, error: str | None = None) -> None:
        self.calls.append(Call(endpoint, model, int((time.monotonic() - start) * 1000), ok, error))

    # ---- primitives ------------------------------------------------------
    def score(self, model: str, query: str, items: list[tuple[str, str]]) -> list[dict[str, Any]]:
        """Rerank (id, text) items against a query. Returns [{item_id, score, rank}] best first."""
        body = self._post("score", model, {
            "query": {"text": query},
            "items": [{"id": item_id, "text": text} for item_id, text in items],
        })
        return sorted(body.get("scores", []), key=lambda s: s.get("rank", 0))

    def extract(self, model: str, item: dict[str, Any], *, labels: list[str] | None = None,
                output_schema: dict[str, Any] | None = None,
                options: dict[str, Any] | None = None) -> dict[str, Any]:
        """Run one item through an extract model and return its result item."""
        params: dict[str, Any] = {}
        if labels is not None:
            params["labels"] = labels
        if output_schema is not None:
            params["output_schema"] = output_schema
        if options:
            params["options"] = options
        body = self._post("extract", model, {"items": [item], "params": params})
        items = body.get("items") or []
        if not items:
            raise SIEError(f"extract/{model}: empty response")
        if items[0].get("error"):
            raise SIEError(f"extract/{model}: {items[0]['error']}")
        return items[0]

    def generate(self, model: str, prompt: str, max_new_tokens: int = 64) -> str:
        body = self._post("generate", model, {
            "prompt": prompt, "max_new_tokens": max_new_tokens, "temperature": 0.0,
        })
        return body.get("text", "")

    # ---- helpers for media items -----------------------------------------
    @staticmethod
    def image_item(path: Path) -> dict[str, Any]:
        fmt = path.suffix.lower().lstrip(".").replace("jpg", "jpeg")
        return {"images": [{"data": base64.b64encode(path.read_bytes()).decode("ascii"), "format": fmt}]}

    @staticmethod
    def document_item(path: Path) -> dict[str, Any]:
        return {"document": {"data": base64.b64encode(path.read_bytes()).decode("ascii"),
                             "format": path.suffix.lower().lstrip(".")}}

    @staticmethod
    def audio_item(path: Path) -> dict[str, Any]:
        return {"audio": {"data": base64.b64encode(path.read_bytes()).decode("ascii"),
                          "format": path.suffix.lower().lstrip("."), "sample_rate": None}}

    @staticmethod
    def text_of(result: dict[str, Any]) -> str:
        """Pull recognised text out of an OCR / document / speech result, whatever its shape."""
        data = result.get("data") or {}
        if isinstance(data, dict):
            for key in ("markdown", "text", "transcript", "transcription"):
                if isinstance(data.get(key), str) and data[key].strip():
                    return data[key]
        entities = result.get("entities") or []
        if entities and isinstance(entities[0].get("text"), str):
            return "\n".join(e.get("text", "") for e in entities)
        raise SIEError("no text in extract result")
