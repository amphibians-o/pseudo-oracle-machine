"""CLI for the pseudo-oracle machine.

Examples:
    python -m pom.solve "Is 97 a prime number?"
    python -m pom.solve "Is 97 a prime number?" --json

    # route + translate unmatched phrasings (needs TYPESAFE_API_KEY and a generator key)
    python -m pom.solve "What is the remainder when 7^13 is divided by 19?" \
      --router jev --translate-base-url <openai-compatible>/v1 \
      --translate-model <model> --translate-key-env <KEY_ENV>

Exit code: 0 when an answer is delivered (VERIFIED_CODE), 1 when the machine abstains.
"""
from __future__ import annotations

import argparse
import json
import sys

from .generator import ChatClient
from .jev import JevClient
from .machine import PseudoOracleMachine, explain_result
from .router import Router


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Ask the pseudo-oracle machine one task.")
    ap.add_argument("task", help="task text, e.g. 'Compute 7^13 mod 19.'")
    ap.add_argument("--router", choices=("none", "jev"), default="none",
                    help="use the JEV class router for texts the deterministic parser does not match")
    ap.add_argument("--min-confidence", type=float, default=0.5,
                    help="abstain when the JEV router confidence is below this value")
    ap.add_argument("--translate-base-url", default=None,
                    help="OpenAI-compatible base URL for the translation fallback (C0)")
    ap.add_argument("--translate-model", default=None, help="generator model for translation")
    ap.add_argument("--translate-key-env", default="POM_GEN_API_KEY",
                    help="env var holding the generator API key")
    ap.add_argument("--gen-extra-body", default="{}",
                    help="JSON merged into generator request bodies (optional)")
    ap.add_argument("--json", action="store_true", help="print the result as JSON")
    args = ap.parse_args(argv)

    router = Router(JevClient()) if args.router == "jev" else None
    translator = None
    if args.translate_model:
        if not args.translate_base_url:
            ap.error("--translate-model needs --translate-base-url")
        translator = ChatClient(
            base_url=args.translate_base_url,
            model=args.translate_model,
            api_key_env=args.translate_key_env,
            extra_body=json.loads(args.gen_extra_body or "{}"),
        )

    machine = PseudoOracleMachine(router, translator, min_confidence=args.min_confidence)
    res = machine.solve(args.task)

    if args.json:
        print(json.dumps({
            "delivered": res.delivered,
            "answer": res.answer,
            "verified_by": res.verified_by,
            "reason": res.reason,
            "route": res.route,
            "router_class": res.router_class,
            "router_confidence": res.router_confidence,
            "detail": res.detail,
        }, ensure_ascii=False, indent=1))
    else:
        print(explain_result(res))
    return 0 if res.delivered else 1


if __name__ == "__main__":
    sys.exit(main())
