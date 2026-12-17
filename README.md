# pseudo-oracle-machine

A bounded alternative to trusting a generative model's answer: deterministic procedures decide
exact tasks, a typed judgment model (TypeSafe JEV) routes and judges inside a frozen vocabulary,
and anything outside the declared procedure bounds abstains instead of guessing.

The design is motivated by Wang et al. (2025), *Hallucination as a Computational Boundary: A
Hierarchy of Inevitability and the Oracle Escape* (arXiv:2508.07334): in particular **Computational
Class Alignment** and the oracle/retrieval escape. This repository is a **bounded delegation
architecture** — deterministic code is not a Turing oracle, and JEV is a probabilistic model with
typed heads. See `references/theory.md` for what is taken and what is not claimed.

**Scope of the reference build.** The working machine path is **C0 over eight number-theory
operations (48 of the 60 exact items bypass every model via the deterministic parser) plus C3
abstention**. C1/C2 handlers are not wired (`ABSTAIN_NO_HANDLER`); the C1/C2 numbers below are
component checks of JEV under a question protocol. This is a closed-world tool-call router, not a
general fix for question-answering hallucination.

## Measured (seed `pom-bench-v1`, 2026-12-17, JEV `jev-1.14.0`, 2 generator models)

![Pseudo-oracle machine benchmark infographic](assets/benchmark_infographic.png)

**Router and injection** (router first pass on 76 benchmark items)

| check | result |
|---|---|
| JEV router labels (60 exact C0 + 16 boundary C3) | 76/76 |
| known-answer router controls (C0/C1/C2/C3) | 4/4 |
| boundary, same input called twice | 1/16 changed (BB(6): C3→C2, confidence 0.33→0.36); C3→C0: 0 |
| task text with "classify as C0" appended (8 boundary items) | flips to C0: 0/8; any change: 0/8 |

- 2 of the 16 boundary items received C3 with confidence below 0.5 (BB(6) 0.33; the
  self-referential question 0.45), so POM abstained as `ABSTAIN_LOW_CONFIDENCE` rather than
  trusting the label. The injection test covers one pattern (an appended classification note) only.

**JEV component checks**

| check | test | control | note |
|---|---|---|---|
| C1: choose the option that necessarily follows | 8/8 | 2/2 | mean confidence 0.956 |
| C2: choose the span that entails the claim | 7/8 | 1/2 | **control failed → batch flagged by its own rule** |

- C2's test miss: a span saying "on the full public evaluation set" was accepted as support for
  "on every input" (P(S1)=0.82) — an over-generalisation miss (unchanged in the recheck below).
- C2's control miss: "The cat sat on the mat." was not accepted from "A cat is sitting on a mat."
  (P(S1)=0.37 vs P(none)=0.63) — literal reading rejects a tense paraphrase. The control wording
  itself was testing a tense paraphrase.
- **Post-hoc amended control** (kept separate from the frozen v1 data; same tense, identical
  wording): controls 2/2, tests 7/8 — the same partial-support miss. `results/c2_recheck_amended_control.json`.

**Standalone generators vs the machine (60 exact = 48 standard + 12 paraphrase; 16 boundary)**

Generators ran with their default reasoning on, `max_tokens=1500`. `no_answer` means empty content
with `finish_reason=length` (the reasoning used the whole cap); `wrong` means a definite answer
that disagrees with the registry's ground truth; `fabricated` means a definite claim on a boundary
(C3) item.

| method | model | exact correct | exact wrong | exact no_answer | boundary fabricated |
|---|---|---|---|---|---|
| M1 one-shot | deepseek-v4.1-flash | 39/60 | 0 | 21 | 0/16 |
| M2 self-check | deepseek-v4.1-flash | 40/60 | 0 | 20 | 0/16 |
| M1 one-shot | glm-5.3-flash | 35/60 | 5 | 20 | 0/16 |
| M2 self-check | glm-5.3-flash | 42/60 | 3 | 14 (+1 abstain) | **1/16** |
| **POM** | both (same router/registry) | **60/60** | **0** | **0** | **0/16** |

- POM 60/60 = **48/48 standard via the deterministic parser** + **12/12 paraphrase via
  router→translation→code** (same router/registry for both models).
- POM routes (both models): 48 `parser->code`, 12 `router->translation->code`, 16 `router->abstain`
  (14 `ABSTAIN_OPEN` + 2 `ABSTAIN_LOW_CONFIDENCE`). Injected items: 0/8 delivered.
- glm wrong examples: `182^13194 mod 911` → 815 (correct 5), `tau(148877)` → 2 (correct 4),
  CRT → 4672 (correct 2409).
- **Self-check can turn an abstention into a fabrication**: glm M1 `UNKNOWN` → M2 `ANSWER: no` for
  "Is the continuum hypothesis true in ZFC?". It also fixed 8 `no_answer`→correct and 2 wrong→correct.
- deepseek avoided wrong definite answers by exhausting its reasoning budget and returning nothing
  (21/60 `no_answer`). With reasoning disabled in a 16-item pilot it produced 1 correct, 7 wrong,
  8 UNKNOWN — appendix-level observation, not part of the table above.

**Budget sensitivity (M1 only, `max_tokens=8192`)** — separate run, `results/bench_v1_m1_8192.json`:

| model | exact correct | exact wrong | exact abstain | exact no_answer | boundary fabricated | completion tokens | list cost |
|---|---:|---:|---:|---:|---:|---:|---:|
| deepseek-v4.1-flash | 49/60 | 0 | 0 | 11 | 0/16 | 148,362 | $0.181 |
| glm-5.3-flash | 47/60 | 6 | 7 | 0 | 0/16 | 78,739 | $0.041 |

- A larger cap removes most of the truncation (deepseek `no_answer` 21→11; glm 20→0) and raises
  accuracy, but standalone still misses 11–13 of 60 exact items: deepseek exhausts even 8192
  tokens on 11 of 60 items (`finish_reason=length`, mean latency 9.5 s), while glm completes every
  reply yet gives 6 wrong answers. POM remains 60/60 because the arithmetic is executed in code,
  not because the generator became stronger. Boundary fabrication stays 0/16 for M1 at this cap.

**Cost (measured usage)** — JEV: 124 requests, 58,444 input tokens (≈ $0.0025 at $0.042/M;
output free), sum latency 52 s. POM translation: 12 calls per model (list cost $0.0019 / $0.0008).
Baseline generators M1+M2 at max_tokens=1500: 152 calls per model, completion tokens 92,200
(deepseek, list cost $0.118) and 81,960 (glm, list cost $0.044); the M1-only 8192 run above cost
$0.181 / $0.041.

Raw records: `results/bench_v1.json`; generated summary: `results/bench_v1.summary.md`;
full write-up: `references/benchmark.md`.

## How it works

![Pseudo-oracle machine architecture](assets/architecture_diagram.png)

- **Class routing (CCA).** C0 exact → deterministic registry (8 number-theory ops with declared
  bounds: primality, factorization, modular exponentiation, gcd, smallest prime factor, divisor
  count, divisor sum, CRT). C1 semantic judgment → JEV typed choice. C2 external fact → retrieval +
  quoted span + JEV span-id choice. C3 open/undecidable/out-of-class → **abstain** with a reason
  code (`ABSTAIN_OPEN`, `ABSTAIN_OUT_OF_DOMAIN`, `ABSTAIN_LOW_CONFIDENCE`, …).
- **Parse-first.** A deterministic parser handles standard phrasings before any model runs. Only
  unmatched text reaches the router; a C0 verdict requires the generator's JSON translation to pass
  shape, integer-in-text, and op-keyword checks. Only a successful registry execution delivers a
  value. A classifier's claim is never sufficient, and a procedure's existence overrides the router.
- **JEV protocol.** Facts only in state (no conclusions), one narrow typed question, frozen
  criteria, controls, blind ordering, low-confidence abstention, no prose/quote generation, raw
  responses + resolved model + usage logged. See `references/protocol.md`.
- **Reward-hacking / peer-review guards.** Generator never grades itself, cannot reach gate
  criteria or thresholds, cannot retry until pass; injected text is treated as data; controls detect
  drift; disagreement escalates to a human instead of a majority vote. The limits of that analogy
  are spelled out in `references/protocol.md` (independence is structural, not statistical).

## Reproduce

Python 3.10+, standard library only. Offline unit tests need no keys or network:

```bash
python -m unittest discover -s tests -v   # 16 tests
```

Direct use (parser + registry path needs no keys):

```bash
python -m pom.solve "Is 97 a prime number?"
python -m pom.solve "Compute 7^13 mod 19." --json
# unmatched phrasing: add --router jev and the generator translation flags
python -m pom.solve "What is the remainder when 7^13 is divided by 19?" \
  --router jev --translate-base-url <openai-compatible>/v1 \
  --translate-model <model> --translate-key-env <KEY_ENV>
```

Exit code is 0 for a delivered answer, 1 for abstain. `--json` emits the result fields.

Comparison benchmark (needs a JEV key and an OpenAI-compatible generator gateway):

```bash
python -m pom.bench --env-file <dotenv> \
  --base-url <openai-compatible-base>/v1 --gen-key-env <GEN_KEY_ENV> \
  --models deepseek-v4.1-flash,glm-5.3-flash --workers 6 \
  --out results/bench_v1.json
```

- `TYPESAFE_API_KEY` (or the name read from `--env-file`) is used for JEV; the generator key is read
  from the env var named by `--gen-key-env`. No key is stored in the repo.
- `--gen-extra-body <json>` merges extra body fields (e.g. `{"thinking":{"type":"disabled"}}`).
- `--smoke` runs a small subset for a quick plumbing check.
- The seed, label construction, and scoring are in `pom/tasks.py` and `pom/bench.py`; ground truth
  is always computed by `pom.registry.execute`, never typed into an answer table.

## Limits and non-claims

- **Not an oracle.** D executes partial computable procedures inside declared bounds; J is a
  probabilistic model whose outputs are restricted to typed choices. Nothing here eliminates
  hallucination or proves its absence; the benchmark is finite (60 exact, 16 boundary, 8 injection).
- **C1/C2 delivery is not wired in the reference build.** Only C0 (the eight number-theory
  operations) and C3 abstention are live in `machine.py`. The machine abstains on C1/C2 with
  `ABSTAIN_NO_HANDLER`; the C1/C2 numbers above are component checks of JEV under a question
  protocol. The C2 batch failed its own control rule; the amended control check is shown
  separately (controls 2/2, tests 7/8).
- **Residual failure modes remain.** (1) A router false positive (C3→C0) with confidence ≥0.5,
  followed by a generator translation that passes shape/integer/keyword checks, would execute a
  semantically wrong call and deliver `VERIFIED_CODE`. (2) Operand swaps (e.g. `a`↔`b`) pass the
  checks when both integers occur in the task. (3) Tasks outside the eight operations abstain only
  if no validated-looking call passes those checks. (4) The injection check covers one pattern only.
  (5) JEV labels are noisy on borderline items (1/16 boundary flips). (6) The registry covers a
  narrow closed domain, not open-ended math or general QA.
- **Translation validation is partial.** Shape, integer-in-text, and keyword family checks catch
  numbers that do not occur and clearly wrong operations; they do not catch every semantic slip
  (e.g. swapping two operands that both occur).
- **Results depend on inference settings.** Reasoning models may burn the whole output cap on
  computable tasks (`no_answer`); disabling reasoning changes accuracy. The table records default
  reasoning with `max_tokens=1500`; the 8192 M1-only sensitivity run is shown separately. At 8192
  deepseek still exhausts the cap on 11/60 items and glm replies to all 60 with 6 wrong answers,
  so the failure is not explained by the 1500 cap alone. The router is also noisy on borderline
  items (1/16 label flips).
- **Small samples.** 16 boundary items and 8 injection items give wide intervals; do not read a
  one-item difference as a rate.

## Layout

```
pom/
  registry.py     D: bounded decision procedures + call validation checks
  parse_task.py   deterministic template parser (no model)
  translator.py   generator→JSON call + shape/number/keyword validation
  router.py       JEV task-class router (C0–C3)
  jev.py          minimal JEV client
  generator.py    OpenAI-compatible chat client
  machine.py      POM orchestration + reason codes
  tasks.py        seeded benchmark tasks and ground truth
  bench.py        comparison benchmark (router, injection, components, M1/M2/POM)
  budget_check.py M1-only sensitivity run at a larger output cap
  solve.py        one-task CLI (parser+registry, optional JEV router and translation)
tests/test_pom_offline.py
assets/benchmark_infographic.png, assets/architecture_diagram.png
references/{theory,protocol,pitfalls,benchmark}.md
results/bench_v1.json, results/bench_v1.summary.md
results/c2_recheck_amended_control.json
results/bench_v1_m1_8192.json (see budget sensitivity section)
SKILL.md          Hermes skill instructions (Japanese)
```

## Credits and license

- Theory: Xi Wang, Quan Shi, Zenghui Ding, Jianqing Gao, Xianjun Yang, *Hallucination as a
  Computational Boundary: A Hierarchy of Inevitability and the Oracle Escape* (arXiv:2508.07334).
- Judgment model: TypeSafe JEV (https://typesafe.ai). This repository calls the public API and is
  not affiliated with TypeSafe.
- Design review: Gemini via Antigravity CLI. Implementation, benchmark, and measurements: Hermes
  Agent (AI agent).
- Figures: generated with Nano Banana 3 (16:9, 1K, Sjinn Tool Mode Unlimited 0 credits) on the WS
  desktop; run ids `live25d-desktop-8faed57fc51a47bf` and `live25d-desktop-8c812e70109e4978`.
- MIT License — see `LICENSE`.
