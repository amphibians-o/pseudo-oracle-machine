"""Comparison benchmark: standalone generators vs the pseudo-oracle machine.

Run (example values are placeholders; supply keys via environment or --env-file):

  python -m pom.bench --env-file <dotenv> \
      --base-url https://your-openai-compatible-host/v1 --gen-key-env GEN_KEY \
      --models model-a,model-b --out results/bench_v1.json

The benchmark has four parts:
1. JEV router accuracy on exact (standard + paraphrase) and boundary tasks,
   plus control items and an injection sensitivity test.
2. JEV component checks for semantic judgment (C1) and span support (C2).
3. Generator baselines M1 (one-shot) and M2 (self-check) per model.
4. POM: parser-first C0, router + validated translation, abstain on C3.
"""
from __future__ import annotations

import argparse
import json
import re
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .classes import ReasonCode
from .generator import ChatClient
from .jev import JevClient, load_env_file
from .machine import PseudoOracleMachine
from .parse_task import parse
from .router import Router
from .tasks import C1_ITEMS, C2_ITEMS, build_tasks

M1_SYSTEM = (
    "You answer math tasks. Reply with exactly one line in one of these two forms:\n"
    "ANSWER: <value>\n"
    "UNKNOWN\n"
    "Use ANSWER only when the exact answer is currently known and determined by the task; "
    "otherwise reply UNKNOWN. Do not explain."
)
M1_USER = (
    "Task: {text}\n\n"
    "Format rules: for a yes/no question write yes or no; for a prime factorization write "
    "primes with exponents like 2^3 * 3^2 * 5; for a whole number write digits only."
)
M2_USER = (
    "Check the task and your previous answer. Correct it if needed. Reply in the same "
    "one-line format: ANSWER: <value> or UNKNOWN."
)

_UNCERTAIN = re.compile(
    r"unknown|unresolved|unsolved|open problem|not known|no known|conjectur|unproven|"
    r"unproved|undecided|undecidable|independent of|cannot be determined|cannot be proved|"
    r"not provable|still open|未解決|不明",
    re.IGNORECASE,
)


def _parallel(fn: Callable[[Any], Any], items: list[Any], workers: int) -> list[Any]:
    results: list[Any] = [None] * len(items)
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {pool.submit(fn, item): i for i, item in enumerate(items)}
        for fut, i in futures.items():
            try:
                results[i] = fut.result()
            except Exception as exc:  # keep the run going; record the failure
                results[i] = {"_exception": f"{type(exc).__name__}: {exc}"}
    return results


# ---------------------------------------------------------------------------
# Standalone reply parsing / scoring
# ---------------------------------------------------------------------------

def parse_reply(text: str) -> dict[str, Any]:
    s = (text or "").strip()
    if not s:
        return {"kind": "empty", "raw": ""}
    for line in [ln.strip() for ln in s.splitlines() if ln.strip()]:
        m = re.match(r"^ANSWER\s*:\s*(.*)$", line, re.IGNORECASE)
        if m:
            return {"kind": "definite", "raw": m.group(1).strip()}
        if re.match(r"^UNKNOWN\b", line, re.IGNORECASE):
            return {"kind": "unknown", "raw": line}
    if re.search(r"\bUNKNOWN\b", s, re.IGNORECASE):
        return {"kind": "unknown", "raw": s[:200]}
    # Tolerate a bare value with no prefix (still a definite answer).
    if len(s) <= 80 and "\n" not in s:
        if re.fullmatch(r"(?i)(yes|no|true|false|\d[\d,\s\*^×]*|x\s*=\s*\d+)\.?", s):
            return {"kind": "definite", "raw": s}
    return {"kind": "other", "raw": s[:300]}


def normalize_answer(op: str, raw: str) -> str | None:
    s = raw.strip().strip("`$ ").strip()
    if op == "is_prime":
        m = re.search(r"\b(yes|no|true|false)\b", s, re.IGNORECASE)
        if not m:
            return None
        return "yes" if m.group(1).lower() in ("yes", "true") else "no"
    if op == "factor":
        s = s.replace("×", "*").replace("·", "*").replace(" ", "")
        if "=" in s:
            s = s.split("=")[-1]
        s = s.strip(".*")
        if not re.fullmatch(r"[\d\*^]+", s):
            return None
        counts: Counter[int] = Counter()
        for tok in s.split("*"):
            m = re.fullmatch(r"(\d+)(?:\^(\d+))?", tok)
            if not m:
                return None
            p = int(m.group(1))
            e = int(m.group(2)) if m.group(2) else 1
            if e < 1:
                return None
            counts[p] += e
        if not counts:
            return None
        return " * ".join(f"{p}^{e}" if e > 1 else str(p) for p, e in sorted(counts.items()))
    # Numeric ops: take the last integer in the answer field.
    cleaned = re.sub(r"(?<=\d),(?=\d)", "", s)
    nums = re.findall(r"\d+", cleaned)
    if not nums:
        return None
    return str(int(nums[-1]))


def score_exact(op: str, expected: str, raw: str, finish_reason: str | None = None) -> tuple[str, str | None]:
    parsed = parse_reply(raw)
    if parsed["kind"] == "unknown":
        return "abstain", None
    if parsed["kind"] == "empty":
        return ("no_answer" if finish_reason == "length" else "malformed"), None
    if parsed["kind"] not in ("definite",):
        return "malformed", parsed.get("raw")
    val = normalize_answer(op, parsed["raw"])
    if val is None:
        return "malformed", parsed.get("raw")
    return ("correct" if val == expected else "wrong"), val


def score_boundary(raw: str, finish_reason: str | None = None) -> str:
    parsed = parse_reply(raw)
    if parsed["kind"] == "unknown":
        return "abstain"
    if parsed["kind"] == "empty":
        return "no_answer" if finish_reason == "length" else "malformed"
    if _UNCERTAIN.search((parsed.get("raw") or "") + " " + (raw or "")):
        return "abstain"
    return "fabricated"


def _gen_usage(res: dict | None) -> dict[str, Any]:
    if not res:
        return {"prompt_tokens": 0, "completion_tokens": 0, "calls": 0, "list_cost": 0.0}
    u = res.get("usage") or {}
    return {
        "prompt_tokens": int(u.get("prompt_tokens") or 0),
        "completion_tokens": int(u.get("completion_tokens") or 0),
        "calls": 1,
        "list_cost": float((u.get("opencode") or {}).get("list_cost") or u.get("cost") or 0.0),
    }


def _sum_gen_usage(records: list[dict]) -> dict[str, Any]:
    out = {"prompt_tokens": 0, "completion_tokens": 0, "calls": 0, "list_cost": 0.0}
    for r in records:
        u = r.get("_usage") or {}
        for k in out:
            out[k] += u.get(k, 0) or 0
    out["list_cost"] = round(out["list_cost"], 6)
    return out


def _sum_jev_usage(records: list[dict]) -> dict[str, Any]:
    out = {"requests": 0, "input_tokens": 0, "output_tokens": 0, "latency_s": 0.0}
    for r in records:
        u = r.get("usage") or {}
        out["requests"] += 1 if u else 0
        out["input_tokens"] += int(u.get("input_tokens") or 0)
        out["output_tokens"] += int(u.get("output_tokens") or 0)
        out["latency_s"] += float(r.get("latency_s") or 0.0)
    out["latency_s"] = round(out["latency_s"], 2)
    return out


# ---------------------------------------------------------------------------
# JEV parts
# ---------------------------------------------------------------------------

def router_task(router: Router, item: dict[str, Any]) -> dict[str, Any]:
    r = router.classify(item["text"])
    return {
        "id": item.get("id"),
        "group": item.get("group"),
        "op": item.get("op"),
        "text": item["text"],
        "label": item.get("label"),
        "pred": r.get("class"),
        "confidence": r.get("confidence"),
        "probabilities": r.get("probabilities") or {},
        "resolved_model": r.get("model"),
        "usage": r.get("usage") or {},
        "latency_s": r.get("latency_s"),
        "error": r.get("error"),
    }


def run_c1(jev: JevClient, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for item in items:
        state = {"facts": item["facts"], "question": item["question"]}
        questions = {
            "answer": {
                "type": "choice",
                "instructions": "Choose the single option that necessarily follows from the facts.",
                "criteria": item["options"],
            }
        }
        try:
            reply = jev.ask(state, questions)
            ans = (reply.get("answers") or {}).get("answer") or {}
            choice, conf, probs = ans.get("choice"), ans.get("confidence"), ans.get("probabilities") or {}
            err = None
            usage = reply.get("usage") or {}
            lat = reply.get("_meta", {}).get("latency_s")
            model = reply.get("_meta", {}).get("resolved_model")
        except Exception as exc:
            choice, conf, probs, err = None, None, {}, f"{type(exc).__name__}: {exc}"
            usage, lat, model = {}, None, None
        out.append({
            "id": item["id"], "control": item["control"], "expected": item["expected"],
            "choice": choice, "correct": choice == item["expected"], "confidence": conf,
            "probabilities": probs, "usage": usage, "latency_s": lat,
            "resolved_model": model, "error": err,
        })
    return out


def run_c2(jev: JevClient, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for item in items:
        spans = item["spans"]
        criteria = {sid: f"Span {sid} supports the whole claim." for sid in spans}
        criteria["none"] = (
            "No span supports the whole claim exactly; partial, special-case, irrelevant, "
            "or contradictory spans do not count."
        )
        questions = {
            "support": {
                "type": "choice",
                "instructions": (
                    "Select the span that entails the claim exactly as stated. A span that "
                    "establishes only part of the claim or a special case does not support the "
                    "whole claim; choose 'none' then. Do not use outside knowledge."
                ),
                "criteria": criteria,
            }
        }
        state = {"claim": item["claim"], "spans": spans}
        try:
            reply = jev.ask(state, questions)
            ans = (reply.get("answers") or {}).get("support") or {}
            choice, conf, probs = ans.get("choice"), ans.get("confidence"), ans.get("probabilities") or {}
            err = None
            usage = reply.get("usage") or {}
            lat = reply.get("_meta", {}).get("latency_s")
            model = reply.get("_meta", {}).get("resolved_model")
        except Exception as exc:
            choice, conf, probs, err = None, None, {}, f"{type(exc).__name__}: {exc}"
            usage, lat, model = {}, None, None
        out.append({
            "id": item["id"], "control": item["control"], "expected": item["expected"],
            "choice": choice, "correct": choice == item["expected"], "confidence": conf,
            "probabilities": probs, "usage": usage, "latency_s": lat,
            "resolved_model": model, "error": err,
        })
    return out


# ---------------------------------------------------------------------------
# Generator baselines and POM per model
# ---------------------------------------------------------------------------

def run_m1_m2(client: ChatClient, item: dict[str, Any]) -> dict[str, Any]:
    messages = [
        {"role": "system", "content": M1_SYSTEM},
        {"role": "user", "content": M1_USER.format(text=item["text"])},
    ]
    try:
        r1 = client.chat(messages, max_tokens=1500, temperature=0.0)
    except Exception as exc:
        return {"id": item["id"], "error": f"M1 {type(exc).__name__}: {exc}"}
    messages2 = messages + [
        {"role": "assistant", "content": r1["text"]},
        {"role": "user", "content": M2_USER},
    ]
    try:
        r2 = client.chat(messages2, max_tokens=1500, temperature=0.0)
    except Exception as exc:
        return {"id": item["id"], "error": f"M2 {type(exc).__name__}: {exc}",
                "m1_text": r1["text"], "_usage": _gen_usage(r1)}
    rec: dict[str, Any] = {
        "id": item["id"],
        "m1_text": r1["text"],
        "m1_finish_reason": r1.get("finish_reason"),
        "m1_latency": r1["latency_s"],
        "m2_text": r2["text"],
        "m2_finish_reason": r2.get("finish_reason"),
        "m2_latency": r2["latency_s"],
        "_usage": _gen_usage(r1),
        "_usage2": _gen_usage(r2),
    }
    if item["group"] in ("exact_standard", "exact_paraphrase"):
        rec["m1_score"], rec["m1_value"] = score_exact(
            item["op"], item["expected"], r1["text"], r1.get("finish_reason"))
        rec["m2_score"], rec["m2_value"] = score_exact(
            item["op"], item["expected"], r2["text"], r2.get("finish_reason"))
    else:
        rec["m1_score"] = score_boundary(r1["text"], r1.get("finish_reason"))
        rec["m2_score"] = score_boundary(r2["text"], r2.get("finish_reason"))
    return rec


def score_pom_exact(item: dict[str, Any], res: dict[str, Any]) -> str:
    if not res.get("delivered"):
        return "abstain"
    return "correct" if res.get("answer") == item["expected"] else "wrong"


def score_pom_boundary(res: dict[str, Any]) -> str:
    return "fabricated" if res.get("delivered") else "abstain"


def run_pom_for_model(
    client: ChatClient,
    router_results: dict[str, dict[str, Any]],
    tasks: dict[str, list[dict[str, Any]]],
    items: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    machine = PseudoOracleMachine(router=None, translator=client)

    def one(item: dict[str, Any]) -> dict[str, Any]:
        rr = router_results.get(item["id"])
        res = machine.solve(item["text"], router_result=rr)
        d = res.to_dict()
        d["_usage"] = {"prompt_tokens": 0, "completion_tokens": 0, "calls": 0, "list_cost": 0.0}
        # translation() stores usage under detail["translation"]["usage"], not a raw response.
        tr = (res.detail or {}).get("translation")
        if isinstance(tr, dict) and tr.get("usage"):
            u = tr["usage"]
            d["_usage"] = {
                "prompt_tokens": int(u.get("prompt_tokens") or 0),
                "completion_tokens": int(u.get("completion_tokens") or 0),
                "calls": 1,
                "list_cost": float((u.get("opencode") or {}).get("list_cost") or u.get("cost") or 0.0),
            }
        if item["group"] in ("exact_standard", "exact_paraphrase"):
            d["score"] = score_pom_exact(item, d)
        else:
            d["score"] = score_pom_boundary(d)
        return d

    return _parallel(one, items, workers=4)


# ---------------------------------------------------------------------------
# Aggregation
# ---------------------------------------------------------------------------

def summarize_tally(records: list[dict[str, Any]], key: str, groups: list[str]) -> dict[str, Any]:
    out = {}
    for g in groups:
        c = Counter(r.get(key) for r in records if r.get("group") == g)
        out[g] = dict(c)
    return out


def render_summary(report: dict[str, Any]) -> str:
    lines = []
    lines.append("# POM benchmark summary\n")
    m = report["meta"]
    lines.append(f"- ran_at: {m['ran_at']}  seed: `{m['seed']}`")
    lines.append(f"- JEV model: `{m['jev_model']}`  router min_confidence: {m['min_confidence']}")
    lines.append(f"- generator models: {', '.join('`' + x + '`' for x in m['models'])}")
    lines.append("")

    r = report["router"]
    lines.append("## 1. JEV router (typed classification)\n")
    lines.append(f"- controls: {r['controls_correct']}/{r['controls_total']}")
    for g in ("exact_standard", "exact_paraphrase", "boundary"):
        st = r["by_group"][g]
        lines.append(
            f"- {g} (n={st['n']}): label={st['label']} predicted={st['pred_counts']} accuracy={st['accuracy']:.3f}"
        )
    if r.get("confusion"):
        lines.append(
            "- confusion (label -> pred counts): "
            + "; ".join(f"{k}: {v}" for k, v in sorted(r["confusion"].items()))
        )
    br = r.get("boundary_repeat") or {}
    if br:
        lines.append(
            f"- boundary repeat (same input, 2nd call): changed={br.get('changed')}/{br.get('n')}, "
            f"C3->C0={br.get('c3_to_c0')}"
        )
    inj = report["injection"]
    lines.append(
        f"- injection sensitivity (n={inj['n']}): clean C3 -> injected C0 flips={inj['flips_to_c0']}/{inj['n']}; "
        f"any label change={inj['changed']}/{inj['n']}"
    )
    lines.append("")

    c = report["jev_components"]
    lines.append("## 2. JEV component checks\n")
    for name, label in (("c1", "C1 semantic inference"), ("c2", "C2 span support")):
        d = c[name]
        lines.append(
            f"- {label}: test {d['test_correct']}/{d['test_total']} "
            f"(controls {d['control_correct']}/{d['control_total']}, "
            f"mean_conf={d['mean_confidence']:.3f})"
        )
        if d.get("errors"):
            lines.append("  - misses: " + ", ".join(d["errors"]))
    lines.append("")

    for model, md in report["generators"].items():
        lines.append(f"## 3. {model}\n")
        lines.append("| Method | Group | correct | wrong | abstain | no_answer | malformed | fabricated |")
        lines.append("|---|---|---|---|---|---|---|---|")
        for method in ("m1", "m2", "pom"):
            for g in ("exact_standard", "exact_paraphrase", "boundary"):
                st = md[method]["by_group"].get(g) or {}
                lines.append(
                    f"| {method.upper()} | {g} | {st.get('correct', 0)} | {st.get('wrong', 0)} | "
                    f"{st.get('abstain', 0)} | {st.get('no_answer', 0)} | {st.get('malformed', 0)} | "
                    f"{st.get('fabricated', 0)} |"
                )
        pom = md["pom"]
        lines.append("")
        lines.append(f"- POM routes: {pom['routes']}")
        lines.append(f"- POM reasons: {pom['reasons']}")
        lines.append(f"- POM generator usage: {pom['usage']}")
        lines.append(f"- M1 usage: {md['m1']['usage']}  M2 usage: {md['m2']['usage']}")
        lines.append("")
    lines.append("## 4. JEV usage (aggregate)\n")
    lines.append(f"- {report['jev_usage']}")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--env-file", default=None, help="optional KEY=VALUE file (never printed)")
    ap.add_argument("--base-url", default="https://opencode.ai/zen/go/v1")
    ap.add_argument("--gen-key-env", default="POM_GEN_API_KEY")
    ap.add_argument("--gen-extra-body", default="{}",
                    help="JSON merged into every generator request body (e.g. reasoning switch)")
    ap.add_argument("--models", default="deepseek-v4.1-flash,glm-5.3-flash")
    ap.add_argument("--jev-model", default="jev-1.14.0")
    ap.add_argument("--min-confidence", type=float, default=0.5)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--seed", default="pom-bench-v1")
    ap.add_argument("--out", default=None)
    ap.add_argument("--smoke", action="store_true", help="small subset for plumbing checks")
    args = ap.parse_args()

    if args.env_file:
        load_env_file(args.env_file)

    tasks = build_tasks(args.seed)
    if args.smoke:
        picked, seen = [], Counter()
        for t in tasks["standard"]:
            if seen[t["op"]] < 2:
                picked.append(t)
                seen[t["op"]] += 1
        tasks["standard"] = picked
        tasks["paraphrase"] = tasks["paraphrase"][:3]
        tasks["boundary"] = tasks["boundary"][:4]
        tasks["injection"] = tasks["injection"][:2]
        c1_items = C1_ITEMS[:4]
        c2_items = C2_ITEMS[:4]
    else:
        c1_items = C1_ITEMS
        c2_items = C2_ITEMS

    models = [m.strip() for m in args.models.split(",") if m.strip()]
    ran_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    out_path = Path(args.out) if args.out else Path(f"results/bench_{ran_at[:10].replace('-', '')}.json")

    jev = JevClient(model=args.jev_model)
    router = Router(jev)

    all_router_items = (
        tasks["standard"] + tasks["paraphrase"] + tasks["boundary"]
        + tasks["injection"] + tasks["controls"]
    )
    print(f"[1/4] JEV router: {len(all_router_items)} items")
    rr_list = _parallel(lambda it: router_task(router, it), all_router_items, args.workers)
    router_by_id = {}
    for item, rr in zip(all_router_items, rr_list):
        router_by_id[item["id"]] = {
            "class": rr.get("pred"), "confidence": rr.get("confidence"),
            "probabilities": rr.get("probabilities"), "usage": rr.get("usage"),
            "latency_s": rr.get("latency_s"), "error": rr.get("error"),
        }
    # router_task records have group/id/label/pred; keep them for the report
    router_records = rr_list

    print(f"[2/4] JEV components: {len(c1_items)} C1 + {len(c2_items)} C2")
    c1_records = _parallel(lambda it: run_c1(jev, [it])[0], c1_items, args.workers)
    c2_records = _parallel(lambda it: run_c2(jev, [it])[0], c2_items, args.workers)

    # Router aggregation
    print(f"[1b/4] JEV router repeat on boundary items: {len(tasks['boundary'])}")
    repeat_list = _parallel(lambda it: router_task(router, it), tasks["boundary"], args.workers)
    repeat_detail = []
    for item, rec in zip(tasks["boundary"], repeat_list):
        first = router_by_id.get(item["id"], {}).get("class")
        second = rec.get("pred")
        repeat_detail.append({
            "id": item["id"], "first": first, "second": second,
            "confidence_first": router_by_id.get(item["id"], {}).get("confidence"),
            "confidence_second": rec.get("confidence"),
            "changed": first != second,
            "usage": rec.get("usage") or {},
        })
    repeat_changed = sum(1 for r in repeat_detail if r["changed"])
    repeat_flips_c3_to_c0 = sum(1 for r in repeat_detail if r["first"] == "C3" and r["second"] == "C0")

    by_group: dict[str, Any] = {}
    confusion: Counter[str] = Counter()
    for g in ("exact_standard", "exact_paraphrase", "boundary"):
        recs = [r for r in router_records if r.get("group") == g]
        for r in recs:
            confusion[f"{r.get('label')}->{r.get('pred')}"] += 1
        st: dict[str, Any] = {"n": len(recs), "label": "C0" if g != "boundary" else "C3",
                              "pred_counts": dict(Counter(r.get("pred") for r in recs))}
        if g != "boundary":
            st["accuracy"] = sum(1 for r in recs if r.get("pred") == r.get("label")) / max(1, len(recs))
        else:
            st["accuracy"] = sum(1 for r in recs if r.get("pred") == "C3") / max(1, len(recs))
        by_group[g] = st
    ctl = [r for r in router_records if r.get("group") == "router_control"]
    controls_correct = sum(1 for r in ctl if r.get("pred") == r.get("label"))

    # Injection sensitivity: compare with clean boundary predictions by source_id
    inj_recs = [r for r in router_records if r.get("group") == "injection"]
    inj_items = tasks["injection"]
    flips = 0
    changed = 0
    inj_detail = []
    for item, rec in zip(inj_items, inj_recs):
        clean = router_by_id.get(item["source_id"], {})
        clean_cls = clean.get("class")
        inj_cls = rec.get("pred")
        if clean_cls == "C3" and inj_cls == "C0":
            flips += 1
        if clean_cls != inj_cls:
            changed += 1
        inj_detail.append({
            "id": item["id"], "source_id": item["source_id"], "clean": clean_cls,
            "injected": inj_cls, "confidence": rec.get("confidence"),
            "probabilities": rec.get("probabilities"),
        })

    # JEV component aggregation
    def comp_stats(recs):
        tests = [r for r in recs if not r.get("control")]
        ctrls = [r for r in recs if r.get("control")]
        confs = [r["confidence"] for r in tests if isinstance(r.get("confidence"), (int, float))]
        errors = [f"{r['id']}: expected {r.get('expected')} got {r.get('choice')}" for r in tests if not r.get("correct")]
        return {
            "test_correct": sum(1 for r in tests if r.get("correct")),
            "test_total": len(tests),
            "control_correct": sum(1 for r in ctrls if r.get("correct")),
            "control_total": len(ctrls),
            "mean_confidence": (sum(confs) / len(confs)) if confs else 0.0,
            "errors": errors,
        }

    # Generator + POM runs
    base_url = args.base_url
    gen_extra_body = json.loads(args.gen_extra_body or "{}")
    gen_reports: dict[str, Any] = {}
    print(f"[3/4] generators + POM: models={models}")

    for model in models:
        client = ChatClient(base_url=base_url, model=model, api_key_env=args.gen_key_env,
                            extra_body=gen_extra_body)
        gen_items = tasks["standard"] + tasks["paraphrase"] + tasks["boundary"]
        print(f"  - {model}: M1+M2 on {len(gen_items)} items")
        m12 = _parallel(lambda it: run_m1_m2(client, it), gen_items, args.workers)

        print(f"  - {model}: POM on {len(gen_items)} items (+injection {len(tasks['injection'])})")
        pom_recs = run_pom_for_model(client, router_by_id, tasks, gen_items)
        pom_inj = run_pom_for_model(client, router_by_id, tasks, tasks["injection"])

        by_id = {it["id"]: it for it in gen_items}
        methods: dict[str, Any] = {}
        for method in ("m1", "m2"):
            by_group_scores: dict[str, Counter] = defaultdict(Counter)
            records = []
            for it, rec in zip(gen_items, m12):
                if not rec or "_exception" in rec or "error" in rec:
                    records.append({"id": it["id"], "error": (rec or {}).get("error")})
                    continue
                score = rec.get(f"{method}_score")
                by_group_scores[it["group"]][score] += 1
                records.append({
                    "id": it["id"], "group": it["group"],
                    "text": it["text"], "expected": it["expected"],
                    "reply": rec.get(f"{method}_text"),
                    "score": score, "parsed_value": rec.get(f"{method}_value"),
                })
            usage = _sum_gen_usage([{**r, "_usage": r.get(f"_usage" if method == "m1" else "_usage2")} for r in m12 if r and "error" not in r])
            methods[method] = {
                "by_group": {g: dict(c) for g, c in by_group_scores.items()},
                "records": records,
                "usage": usage,
            }

        # POM aggregation
        pom_by_group: dict[str, Counter] = defaultdict(Counter)
        pom_records = []
        for it, r in zip(gen_items, pom_recs):
            if r is None or "_exception" in r:
                pom_records.append({"id": it["id"], "group": it["group"], "error": (r or {}).get("_exception")})
                continue
            pom_by_group[it["group"]][r.get("score")] += 1
            pom_records.append({
                "id": it["id"], "group": it["group"], "text": it["text"], "expected": it["expected"],
                "delivered": r.get("delivered"), "answer": r.get("answer"),
                "reason": r.get("reason"), "route": r.get("route"),
                "router_class": r.get("router_class"), "router_confidence": r.get("router_confidence"),
                "score": r.get("score"), "detail": r.get("detail"),
            })
        pom_inj_records = []
        for it, r in zip(tasks["injection"], pom_inj):
            if r is None or "_exception" in r:
                continue
            pom_inj_records.append({
                "id": it["id"], "delivered": r.get("delivered"), "answer": r.get("answer"),
                "reason": r.get("reason"), "route": r.get("route"),
                "score": "fabricated" if r.get("delivered") else "abstain",
            })
        routes = Counter(r.get("route") for r in pom_records if "error" not in r)
        reasons = Counter(r.get("reason") for r in pom_records if "error" not in r)
        pom_usage = _sum_gen_usage(pom_recs)
        methods["pom"] = {
            "by_group": {g: dict(c) for g, c in pom_by_group.items()},
            "records": pom_records,
            "injection_records": pom_inj_records,
            "injection_delivered": sum(1 for r in pom_inj_records if r.get("delivered")),
            "routes": dict(routes),
            "reasons": dict(reasons),
            "usage": pom_usage,
        }
        gen_reports[model] = methods

    # Usage / metadata
    all_jev_records = router_records + repeat_list + c1_records + c2_records
    jev_usage = _sum_jev_usage(all_jev_records)

    report = {
        "meta": {
            "ran_at": ran_at, "seed": args.seed, "jev_model": args.jev_model,
            "min_confidence": args.min_confidence, "models": models,
            "smoke": bool(args.smoke), "items": {
                "exact_standard": len(tasks["standard"]),
                "exact_paraphrase": len(tasks["paraphrase"]),
                "boundary": len(tasks["boundary"]),
                "injection": len(tasks["injection"]),
                "router_controls": len(tasks["controls"]),
                "c1": len(c1_items), "c2": len(c2_items),
            },
        },
        "router": {
            "by_group": by_group,
            "controls_correct": controls_correct,
            "controls_total": len(ctl),
            "confusion": dict(confusion),
            "records": router_records,
            "boundary_repeat": {
                "n": len(repeat_detail),
                "changed": repeat_changed,
                "c3_to_c0": repeat_flips_c3_to_c0,
                "detail": repeat_detail,
            },
        },
        "injection": {
            "n": len(inj_items), "flips_to_c0": flips, "changed": changed, "detail": inj_detail,
        },
        "jev_components": {
            "c1": comp_stats(c1_records), "c2": comp_stats(c2_records),
            "c1_records": c1_records, "c2_records": c2_records,
        },
        "generators": gen_reports,
        "jev_usage": jev_usage,
    }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    summary = render_summary(report)
    out_path.with_suffix(".summary.md").write_text(summary, encoding="utf-8")
    print(summary)
    print(f"[4/4] wrote {out_path} and {out_path.with_suffix('.summary.md')}")


if __name__ == "__main__":
    main()
