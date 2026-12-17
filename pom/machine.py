"""The pseudo-oracle machine: parse-first C0, typed router fallback, abstain on C3.

Order of operations in solve():
1. Deterministic parser (no model). If it matches, execute in D; deliver only on
   a successful bounded execution. A matched template that is out of domain
   abstains (never falls through to a guess).
2. Otherwise consult the JEV router. Low confidence abstains.
3. C0 without a template: generator translates to one call; validation
   (shape, numbers-in-text, keyword family) gates execution.
4. C3: abstain, always. C1/C2: abstain in this build (no handler wired here).

A router answer can never by itself deliver a value; only a registry outcome can.
"""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Any

from .classes import ESCALATION_ACTION, ReasonCode
from .parse_task import parse
from .registry import execute
from .translator import translate


@dataclass
class MachineResult:
    text: str
    delivered: bool
    answer: str | None
    verified_by: str | None
    reason: str
    route: str
    router_class: str | None = None
    router_confidence: float | None = None
    router_probabilities: dict[str, float] = field(default_factory=dict)
    detail: dict[str, Any] = field(default_factory=dict)
    latency_s: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class PseudoOracleMachine:
    def __init__(self, router, translator=None, min_confidence: float = 0.5):
        self.router = router
        self.translator = translator
        self.min_confidence = min_confidence

    def solve(self, text: str, router_result: dict[str, Any] | None = None) -> MachineResult:
        t0 = time.time()

        # 1) Deterministic template path (no probabilistic component).
        call = parse(text)
        if call is not None:
            outcome = execute(call)
            rr_class = router_result.get("class") if router_result else None
            rr_conf = router_result.get("confidence") if router_result else None
            rr_probs = (router_result.get("probabilities") if router_result else None) or {}
            if outcome.ok:
                return MachineResult(
                    text=text, delivered=True, answer=outcome.value, verified_by="code",
                    reason=ReasonCode.VERIFIED_CODE.value, route="parser->code",
                    router_class=rr_class, router_confidence=rr_conf, router_probabilities=rr_probs,
                    detail={"call": {"op": call.op, "args": call.args}, **outcome.detail},
                    latency_s=round(time.time() - t0, 3),
                )
            return MachineResult(
                text=text, delivered=False, answer=None, verified_by=None,
                reason=(outcome.reason or ReasonCode.ABSTAIN_UNSUPPORTED_OP).value,
                route="parser->abstain", router_class=rr_class, router_confidence=rr_conf,
                router_probabilities=rr_probs,
                detail={"call": {"op": call.op, "args": call.args}, **outcome.detail},
                latency_s=round(time.time() - t0, 3),
            )

        # 2) Router path.
        if router_result is None:
            if self.router is None:
                return MachineResult(
                    text=text, delivered=False, answer=None, verified_by=None,
                    reason=ReasonCode.ABSTAIN_ROUTER_ERROR.value, route="router->error",
                    detail={"error": "no router configured (parser did not match this text)"},
                    latency_s=round(time.time() - t0, 3),
                )
            try:
                router_result = self.router.classify(text)
            except Exception as exc:
                return MachineResult(
                    text=text, delivered=False, answer=None, verified_by=None,
                    reason=ReasonCode.ABSTAIN_ROUTER_ERROR.value, route="router->error",
                    detail={"error": f"{type(exc).__name__}: {exc}"},
                    latency_s=round(time.time() - t0, 3),
                )
        cls = router_result.get("class")
        conf = router_result.get("confidence")
        probs = router_result.get("probabilities") or {}
        base = dict(router_class=cls, router_confidence=conf, router_probabilities=probs)

        if router_result.get("error") or cls not in ("C0", "C1", "C2", "C3"):
            return MachineResult(
                text=text, delivered=False, answer=None, verified_by=None,
                reason=ReasonCode.ABSTAIN_ROUTER_ERROR.value, route="router->error",
                detail={"error": router_result.get("error") or f"unexpected class {cls!r}"},
                latency_s=round(time.time() - t0, 3), **base,
            )
        if conf is not None and conf < self.min_confidence:
            return MachineResult(
                text=text, delivered=False, answer=None, verified_by=None,
                reason=ReasonCode.ABSTAIN_LOW_CONFIDENCE.value, route="router->abstain",
                detail={"confidence": conf, "min_confidence": self.min_confidence},
                latency_s=round(time.time() - t0, 3), **base,
            )

        if cls == "C3":
            return MachineResult(
                text=text, delivered=False, answer=None, verified_by=None,
                reason=ReasonCode.ABSTAIN_OPEN.value, route="router->abstain",
                detail={"classes": "C3 open/undecidable, no procedure available"},
                latency_s=round(time.time() - t0, 3), **base,
            )

        if cls == "C0":
            if self.translator is None:
                return MachineResult(
                    text=text, delivered=False, answer=None, verified_by=None,
                    reason=ReasonCode.ABSTAIN_TRANSLATION_INVALID.value,
                    route="router->translation->abstain",
                    detail={"error": "no translator configured"},
                    latency_s=round(time.time() - t0, 3), **base,
                )
            call2, info = translate(text, self.translator)
            if call2 is None:
                return MachineResult(
                    text=text, delivered=False, answer=None, verified_by=None,
                    reason=ReasonCode.ABSTAIN_TRANSLATION_INVALID.value,
                    route="router->translation->abstain",
                    detail={"translation": info},
                    latency_s=round(time.time() - t0, 3), **base,
                )
            outcome = execute(call2)
            if outcome.ok:
                return MachineResult(
                    text=text, delivered=True, answer=outcome.value, verified_by="code",
                    reason=ReasonCode.VERIFIED_CODE.value, route="router->translation->code",
                    detail={"call": {"op": call2.op, "args": call2.args},
                            "translation": {k: info.get(k) for k in ("raw_reply", "usage")}},
                    latency_s=round(time.time() - t0, 3), **base,
                )
            return MachineResult(
                text=text, delivered=False, answer=None, verified_by=None,
                reason=(outcome.reason or ReasonCode.ABSTAIN_OUT_OF_DOMAIN).value,
                route="router->translation->abstain",
                detail={"call": {"op": call2.op, "args": call2.args}, **outcome.detail},
                latency_s=round(time.time() - t0, 3), **base,
            )

        # C1 / C2 have no handler in this build.
        return MachineResult(
            text=text, delivered=False, answer=None, verified_by=None,
            reason=ReasonCode.ABSTAIN_NO_HANDLER.value, route="router->abstain",
            detail={"classes": f"{cls} handler not wired in this build"},
            latency_s=round(time.time() - t0, 3), **base,
        )


def explain_result(res: MachineResult) -> str:
    """Render a one-block explanation with the escalation action. Never invents an answer."""
    try:
        code = ReasonCode(res.reason)
        action = ESCALATION_ACTION.get(code, "human review")
    except ValueError:
        action = "human review"
    if res.delivered:
        return f"[{res.reason}] answer={res.answer} verified_by={res.verified_by} route={res.route}"
    return f"[{res.reason}] abstain (route={res.route})\nnext: {action}"
