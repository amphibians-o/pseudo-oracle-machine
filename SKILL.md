---
name: pseudo-oracle-machine
description: Use when 検証不能な断定やスロップ増加のときだけ。手続き→JEV→abstain、常用しない。
version: 1.1.0
license: MIT
metadata:
  hermes:
    tags: [oracle, jev, typesafe, verification, hallucination, reward-hacking, peer-review, cca]
    related_skills: [typesafe-ai, loop-drift-gate, public-release-sanitization]
---

# 疑似オラクルマシン（POM）

LLM の答えをそのまま信じず、**決定論的手続きの実行結果だけを配信し、手続きが無ければ abstain する**ためのスキル。同梱の `pom/` が参考実装、`pom/bench.py` が比較テスト。詳細は呼んだときだけ `references/` を開く。

## 即決チェック（10行以内・これだけで判断）

- **常用しない。** 索引は1行だけ常時。呼ぶのは: ①配信する答えが計算・真偽・分類で決まり、間違えたときのコストが高い（コードで確かめられる）②スロップの兆候（同じ主張の言い換え反復／未検証の断定／判定の揺れ／同じ手の失敗）③プロンプト・自己確認では幻覚や取り違えが残る、のどれか。
- **呼ばない**: 単発の創作・雑談・探索、検証手続きの無い広い問い（abstain を返すだけ）、既に別の検証がある、コンテキストが重い。作品の好みの採点（R18 の質判定など）は対象外。
- **スロップの処方**: 足す前に止める。検証できる部分だけ POM に渡す。未検証の断定は消す。改善しなければ**方向転換**（別案へ移る。門を増やさない）。
- **鉄則**: 答えを決めるのは手続きの実行結果だけ。分類器（JEV）が C0 と言っても手続きが無ければ配信しない。parse-first。C3 は推測で埋めず理由コードで人へ。
- **範囲**: 動くのは C0（数論8演算）＋ C3（abstain）のみ。C1/C2 は未配線（`ABSTAIN_NO_HANDLER`）。真のオラクルではない。
- **残存リスク**: ルータ偽陽性＋翻訳検証通過、引数の入れ替え、有限テスト。詳細は `references/pitfalls.md`。
- **役割分担**: 行動のドリフト検知は `loop-drift-gate`。両方を常時回さない。

## 使い方（最短）

```bash
python -m unittest discover -s tests -v          # 16 tests、鍵・ネットワーク不要
python -m pom.solve "Is 97 a prime number?"     # パーサ+registry のみ、鍵不要
python -m pom.solve "Compute 7^13 mod 19." --json
```

- 配信で exit 0、abstain で exit 1。`--json` は `delivered/answer/reason/route/...` を出す。
- パーサに当たらない文は `--router jev` と翻訳用生成器を指定（`--translate-base-url` / `--translate-model` / `--translate-key-env`）。鍵は `TYPESAFE_API_KEY`。詳細は `references/protocol.md`。
- 比較テスト: `python -m pom.bench --env-file <dotenv> --base-url <openai-compatible>/v1 --gen-key-env <KEY_ENV> --models <a>,<b> --out results/bench.json`（設計・実測は `references/benchmark.md`）。
- 実装: `pom/`（registry, parse_task, translator, router, machine, tasks, bench, budget_check, solve）、テスト16件。英語の説明と図は `README.md`。

## 参照（必要になったときだけ開く）

- `references/protocol.md` — クラス、理由コード、JEV 質問の門、コントロール、翻訳検証、報酬ハッキング対策、査読アナロジー、運用の鉄則。
- `references/pitfalls.md` — 実測の落とし穴（ルータの揺れ、部分支持、自己確認の捏造、推論トークン切れ、小標本）。
- `references/benchmark.md` — 比較テストの設計と実測（POM 60/60、境界 16/16 abstain、注入 0/8、8192 追試、C2 control の追試、限界）。
- `references/theory.md` — 出典（arXiv:2508.07334）と「真のオラクルではない」非主張。
- 生データ: `results/bench_v1.json` ほか。数字は手書きせず registry の実行結果から取る。
