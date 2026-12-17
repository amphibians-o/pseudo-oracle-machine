"""Budget sensitivity check: one-shot baseline (M1) with a larger output cap.

The main benchmark caps generator output at 1500 tokens. Reasoning models can
exhaust that cap on computable tasks (finish_reason=length, empty content).
This script reruns only M1 on the exact + boundary items with --max-tokens
(for example 8192) to separate accuracy from the budget limit.

    python -m pom.budget_check --env-file <dotenv> \
      --base-url <openai-compatible-base>/v1 --gen-key-env <KEY_ENV> \
      --models a,b --max-tokens 8192 --out results/bench_v1_m1_8192.json
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from .bench import (
    M1_SYSTEM,
    M1_USER,
    _parallel,
    _sum_gen_usage,
    score_boundary,
    score_exact,
)
from .generator import ChatClient
from .jev import load_env_file
from .tasks import build_tasks


def _run_m1(client: ChatClient, item: dict, max_tokens: int) -> dict:
    messages = [
        {"role": "system", "content": M1_SYSTEM},
        {"role": "user", "content": M1_USER.format(text=item["text"])},
    ]
    try:
        r = client.chat(messages, max_tokens=max_tokens, temperature=0.0)
    except Exception as exc:
        return {"id": item["id"], "error": f"{type(exc).__name__}: {exc}"}
    rec = {
        "id": item["id"], "group": item["group"], "text": item["text"],
        "expected": item["expected"], "reply": r["text"],
        "finish_reason": r.get("finish_reason"), "latency_s": r.get("latency_s"),
        "_usage": {
            "prompt_tokens": int((r.get("usage") or {}).get("prompt_tokens") or 0),
            "completion_tokens": int((r.get("usage") or {}).get("completion_tokens") or 0),
            "calls": 1,
            "list_cost": float(((r.get("usage") or {}).get("opencode") or {}).get("list_cost")
                               or (r.get("usage") or {}).get("cost") or 0.0),
        },
    }
    if item["group"] in ("exact_standard", "exact_paraphrase"):
        rec["score"], rec["parsed_value"] = score_exact(
            item["op"], item["expected"], r["text"], r.get("finish_reason"))
    else:
        rec["score"] = score_boundary(r["text"], r.get("finish_reason"))
    return rec


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--env-file", default=None)
    ap.add_argument("--base-url", default="https://opencode.ai/zen/go/v1")
    ap.add_argument("--gen-key-env", default="POM_GEN_API_KEY")
    ap.add_argument("--gen-extra-body", default="{}")
    ap.add_argument("--models", default="deepseek-v4.1-flash,glm-5.3-flash")
    ap.add_argument("--max-tokens", type=int, default=8192)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--seed", default="pom-bench-v1")
    ap.add_argument("--out", default="results/bench_v1_m1_8192.json")
    args = ap.parse_args()
    if args.env_file:
        load_env_file(args.env_file)

    tasks = build_tasks(args.seed)
    items = tasks["standard"] + tasks["paraphrase"] + tasks["boundary"]
    models = [m.strip() for m in args.models.split(",") if m.strip()]
    extra_body = json.loads(args.gen_extra_body or "{}")
    out: dict = {
        "meta": {
            "ran_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "seed": args.seed, "models": models, "max_tokens": args.max_tokens,
            "items": {g: len([i for i in items if i["group"] == g])
                      for g in ("exact_standard", "exact_paraphrase", "boundary")},
        },
        "generators": {},
    }
    for model in models:
        client = ChatClient(args.base_url, model, api_key_env=args.gen_key_env, extra_body=extra_body)
        print(f"[M1 max_tokens={args.max_tokens}] {model} on {len(items)} items")
        recs = _parallel(lambda it: _run_m1(client, it, args.max_tokens), items, args.workers)
        by_group: dict[str, Counter] = defaultdict(Counter)
        clean = []
        for it, rec in zip(items, recs):
            if rec is None or "error" in rec:
                clean.append({"id": it["id"], "group": it["group"], "error": (rec or {}).get("error")})
                continue
            by_group[it["group"]][rec["score"]] += 1
            clean.append(rec)
        out["generators"][model] = {
            "by_group": {g: dict(c) for g, c in by_group.items()},
            "usage": _sum_gen_usage(clean),
            "records": clean,
        }
        print(" ", model, {g: dict(c) for g, c in by_group.items()})

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
