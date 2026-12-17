"""Minimal OpenAI-compatible chat client for the generator role.

The generator is untrusted: the machine never accepts its prose as evidence and
only parses a structured translation through pom.translator's validation.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
import uuid

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)


class GeneratorError(RuntimeError):
    pass


class ChatClient:
    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str | None = None,
        api_key_env: str = "POM_GEN_API_KEY",
        timeout: int = 90,
        extra_headers: dict[str, str] | None = None,
        extra_body: dict | None = None,
        max_retries: int = 2,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key if api_key is not None else os.environ.get(api_key_env, "")
        self.timeout = timeout
        self.max_retries = max_retries
        self.extra_headers = dict(extra_headers or {})
        self.extra_body = dict(extra_body or {})
        if "opencode.ai/zen" in self.base_url and "x-opencode-session" not in {
            k.lower() for k in self.extra_headers
        }:
            # opencode's gateway requires a session header; a fresh session id is fine.
            self.extra_headers["x-opencode-session"] = str(uuid.uuid4())

    def chat(self, messages: list[dict[str, str]], max_tokens: int = 300, temperature: float = 0.0) -> dict:
        if not self.api_key:
            raise GeneratorError("generator API key is empty")
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        payload.update(self.extra_body)
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        url = self.base_url + "/chat/completions"
        last: Exception | None = None
        for attempt in range(self.max_retries + 1):
            req = urllib.request.Request(url, data=body, method="POST")
            req.add_header("Authorization", "Bearer " + self.api_key)
            req.add_header("Content-Type", "application/json")
            req.add_header("User-Agent", USER_AGENT)
            req.add_header("Accept", "application/json")
            for k, v in self.extra_headers.items():
                req.add_header(k, v)
            t0 = time.time()
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                text = ""
                finish_reason = None
                choices = data.get("choices") or []
                if choices:
                    msg = choices[0].get("message") or {}
                    text = msg.get("content") or ""
                    finish_reason = choices[0].get("finish_reason")
                return {
                    "text": text,
                    "finish_reason": finish_reason,
                    "usage": data.get("usage") or {},
                    "latency_s": round(time.time() - t0, 3),
                    "error": None,
                }
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", "ignore")[:400]
                last = GeneratorError(f"HTTP {exc.code}: {detail}")
                if exc.code not in (408, 409, 425, 429, 500, 502, 503, 504):
                    break
            except Exception as exc:  # timeout, connection reset, ...
                last = GeneratorError(f"{type(exc).__name__}: {exc}")
            if attempt < self.max_retries:
                time.sleep(1.5 * (attempt + 1))
        raise last if last else GeneratorError("unknown generator error")
