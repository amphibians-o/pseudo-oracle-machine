"""Computational class alignment (CCA) vocabulary and machine reason codes."""
from __future__ import annotations

from enum import Enum


class TaskClass(str, Enum):
    """Classes from the design's Computational Class Alignment table."""

    C0 = "C0"  # exact: a bounded deterministic procedure decides it
    C1 = "C1"  # semantic judgment over supplied facts / closed options
    C2 = "C2"  # external fact (retrieval + quoted source)
    C3 = "C3"  # open, undecidable, or not decidable by any available oracle


CLASS_DESCRIPTIONS_JA = {
    "C0": "問題文の数値だけで固定プログラムが答えを計算・判定できる（正確な計算）",
    "C1": "与えられた事実・選択肢の意味を判断して選ぶ（外部参照も新規計算も要らない）",
    "C2": "問題文に無い外部の事実・出典の参照が必要",
    "C3": "未解決問題・証明不能・決定不能など、現在のどの手続きでも答えを確定できない",
}


class ReasonCode(str, Enum):
    VERIFIED_CODE = "VERIFIED_CODE"
    VERIFIED_JUDGMENT = "VERIFIED_JUDGMENT"
    ABSTAIN_OPEN = "ABSTAIN_OPEN"                    # C3: open / undecidable
    ABSTAIN_OUT_OF_DOMAIN = "ABSTAIN_OUT_OF_DOMAIN"  # C0 but outside declared bounds (C3b)
    ABSTAIN_UNSUPPORTED_OP = "ABSTAIN_UNSUPPORTED_OP"
    ABSTAIN_TRANSLATION_INVALID = "ABSTAIN_TRANSLATION_INVALID"
    ABSTAIN_NO_HANDLER = "ABSTAIN_NO_HANDLER"        # C1/C2 path not wired in this build
    ABSTAIN_LOW_CONFIDENCE = "ABSTAIN_LOW_CONFIDENCE"
    ABSTAIN_CONTROL_FAILED = "ABSTAIN_CONTROL_FAILED"
    ABSTAIN_ROUTER_ERROR = "ABSTAIN_ROUTER_ERROR"


ESCALATION_ACTION = {
    ReasonCode.ABSTAIN_OPEN: "human: treat as open/undecidable; do not assert an answer; attach the boundary reason",
    ReasonCode.ABSTAIN_OUT_OF_DOMAIN: "human: needs a procedure or a larger declared domain; do not guess",
    ReasonCode.ABSTAIN_UNSUPPORTED_OP: "human: no procedure registered for this operation",
    ReasonCode.ABSTAIN_TRANSLATION_INVALID: "human: generator translation failed the deterministic check; ask a human to write the call",
    ReasonCode.ABSTAIN_NO_HANDLER: "human: use a C1 judge / retrieval handler (not part of this build)",
    ReasonCode.ABSTAIN_LOW_CONFIDENCE: "human: judge was uncertain; review the options",
    ReasonCode.ABSTAIN_CONTROL_FAILED: "human: judge failed a known-answer control; discard the run and recalibrate",
    ReasonCode.ABSTAIN_ROUTER_ERROR: "human: judge call failed or no router configured; configure/retry once or escalate",
}


def is_abstain(code: ReasonCode) -> bool:
    return code.name.startswith("ABSTAIN_")
