"""Generator-to-call translation and its deterministic validation.

The generator only converts a paraphrase into one structured call. Before the
call is executed, code checks: (1) JSON shape and op whitelist, (2) every
integer argument appears in the task text, (3) the op's keyword family is
present and its forbidden patterns are absent. A failed check is an abstain,
never a guess.
"""
from __future__ import annotations

import json
import re
from typing import Any

from .registry import Call, OPS, keyword_match, numbers_in_text, validate_shape

_SYSTEM = (
    "You convert a natural-language math task into exactly one structured call. "
    "You never solve the task and never compute the answer. Reply with only one "
    "JSON object, with no prose and no code fence.\n"
    "Allowed ops:\n"
)

_OP_LINES = "\n".join(f"- {name}: args {list(meta['args'])}; {meta['desc']}" for name, meta in OPS.items())

_USER_FMT = (
    "Task: {task}\n\n"
    "Reply with exactly one of:\n"
    '{{"op": "<op>", "args": {{"<arg>": <integer>, ...}}}}\n'
    '{{"op": "unsupported"}}\n'
    "Use only integers that appear in the task. Do not compute the answer."
)


def build_messages(task: str) -> list[dict[str, str]]:
    return [
        {"role": "system", "content": _SYSTEM + _OP_LINES},
        {"role": "user", "content": _USER_FMT.format(task=task.strip())},
    ]


def extract_json_object(text: str) -> dict[str, Any] | None:
    """Return the last valid JSON object in the reply that contains 'op'."""
    dec = json.JSONDecoder()
    found: dict[str, Any] | None = None
    for i, ch in enumerate(text):
        if ch != "{":
            continue
        try:
            obj, _ = dec.raw_decode(text[i:])
        except Exception:
            continue
        if isinstance(obj, dict) and "op" in obj:
            found = obj
    return found


def validate_translation(obj: dict[str, Any] | None, task: str) -> tuple[Call | None, dict[str, Any]]:
    if obj is None:
        return None, {"error": "no JSON object with an op"}
    op = obj.get("op")
    if op == "unsupported":
        return None, {"error": "translator returned unsupported"}
    args = obj.get("args")
    ok, detail = validate_shape(op, args)
    if not ok:
        return None, {"error": "shape", "detail": detail}
    ok_num, missing = numbers_in_text(args, task)
    if not ok_num:
        return None, {"error": "numbers not in task", "missing": missing}
    ok_kw, kw_detail = keyword_match(op, task)
    if not ok_kw:
        return None, {"error": "keyword check", "detail": kw_detail}
    return Call(op=op, args={k: int(v) for k, v in args.items()}), {"ok": True}


def translate(task: str, generator, max_tokens: int = 500) -> tuple[Call | None, dict[str, Any]]:
    """Ask the generator for a call and validate it. Returns (call, info)."""
    if generator is None:
        return None, {"error": "no translator configured"}
    try:
        reply = generator.chat(build_messages(task), max_tokens=max_tokens, temperature=0.0)
    except Exception as exc:
        return None, {"error": f"generator call failed: {type(exc).__name__}: {exc}"}
    obj = extract_json_object(reply.get("text", ""))
    call, info = validate_translation(obj, task)
    info = {
        **info,
        "raw_reply": (reply.get("text") or "")[:800],
        "usage": reply.get("usage") or {},
        "latency_s": reply.get("latency_s"),
        "parsed": obj,
    }
    return call, info
