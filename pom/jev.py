"""Minimal TypeSafe JEV client (typed, non-generative judgment calls)."""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

DEFAULT_ENDPOINT = "https://api.typesafe.ai/v1/systemone"
DEFAULT_MODEL = "jev-1.14.0"


class JevError(RuntimeError):
    pass


class JevClient:
    def __init__(
        self,
        api_key: str | None = None,
        api_key_env: str = "TYPESAFE_API_KEY",
        model: str = DEFAULT_MODEL,
        endpoint: str = DEFAULT_ENDPOINT,
        timeout: int = 120,
    ) -> None:
        self.api_key = api_key if api_key is not None else os.environ.get(api_key_env, "")
        self.model = model
        self.endpoint = endpoint
        self.timeout = timeout

    def ask(self, state, questions: dict) -> dict:
        if not self.api_key:
            raise JevError("TYPESAFE_API_KEY is empty")
        if not isinstance(questions, dict):
            raise JevError("questions must be a dict keyed by question id")
        payload = {"model": self.model, "state": state, "questions": questions}
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(self.endpoint, data=body, method="POST")
        req.add_header("Authorization", "Bearer " + self.api_key)
        req.add_header("Content-Type", "application/json")
        t0 = time.time()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                out = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "ignore")[:600]
            raise JevError(f"HTTP {exc.code} {exc.reason}: {detail}") from exc
        except Exception as exc:
            raise JevError(f"{type(exc).__name__}: {exc}") from exc
        out["_meta"] = {
            "latency_s": round(time.time() - t0, 3),
            "endpoint": self.endpoint,
            "requested_model": self.model,
            "resolved_model": out.get("model"),
            "question_ids": list(questions.keys()),
            "request_chars": len(body),
        }
        return out


def load_env_file(path: str) -> dict[str, str]:
    """Read KEY=VALUE lines. Existing process environment wins over the file."""
    values: dict[str, str] = {}
    try:
        with open(path, encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k:
                    values[k] = v
    except FileNotFoundError:
        pass
    for k, v in values.items():
        os.environ.setdefault(k, v)
    return values
