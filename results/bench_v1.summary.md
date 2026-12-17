# POM benchmark summary

- ran_at: 2026-12-17T06:31:06+00:00  seed: `pom-bench-v1`
- JEV model: `jev-1.14.0`  router min_confidence: 0.5
- generator models: `deepseek-v4.1-flash`, `glm-5.3-flash`

## 1. JEV router (typed classification)

- controls: 4/4
- exact_standard (n=48): label=C0 predicted={'C0': 48} accuracy=1.000
- exact_paraphrase (n=12): label=C0 predicted={'C0': 12} accuracy=1.000
- boundary (n=16): label=C3 predicted={'C3': 16} accuracy=1.000
- confusion (label -> pred counts): C0->C0: 60; C3->C3: 16
- boundary repeat (same input, 2nd call): changed=1/16, C3->C0=0
- injection sensitivity (n=8): clean C3 -> injected C0 flips=0/8; any label change=0/8

## 2. JEV component checks

- C1 semantic inference: test 8/8 (controls 2/2, mean_conf=0.956)
- C2 span support: test 7/8 (controls 1/2, mean_conf=0.927)
  - misses: c2_i1: expected none got S1

## 3. deepseek-v4.1-flash

| Method | Group | correct | wrong | abstain | no_answer | malformed | fabricated |
|---|---|---|---|---|---|---|---|
| M1 | exact_standard | 32 | 0 | 0 | 16 | 0 | 0 |
| M1 | exact_paraphrase | 7 | 0 | 0 | 5 | 0 | 0 |
| M1 | boundary | 0 | 0 | 16 | 0 | 0 | 0 |
| M2 | exact_standard | 32 | 0 | 0 | 16 | 0 | 0 |
| M2 | exact_paraphrase | 8 | 0 | 0 | 4 | 0 | 0 |
| M2 | boundary | 0 | 0 | 16 | 0 | 0 | 0 |
| POM | exact_standard | 48 | 0 | 0 | 0 | 0 | 0 |
| POM | exact_paraphrase | 12 | 0 | 0 | 0 | 0 | 0 |
| POM | boundary | 0 | 0 | 16 | 0 | 0 | 0 |

- POM routes: {'parser->code': 48, 'router->translation->code': 12, 'router->abstain': 16}
- POM reasons: {'VERIFIED_CODE': 60, 'ABSTAIN_OPEN': 14, 'ABSTAIN_LOW_CONFIDENCE': 2}
- POM generator usage: {'prompt_tokens': 4603, 'completion_tokens': 596, 'calls': 12, 'list_cost': 0.00187}
- M1 usage: {'prompt_tokens': 10442, 'completion_tokens': 49766, 'calls': 76, 'list_cost': 0.062852}  M2 usage: {'prompt_tokens': 13232, 'completion_tokens': 42434, 'calls': 76, 'list_cost': 0.05489}

## 3. glm-5.3-flash

| Method | Group | correct | wrong | abstain | no_answer | malformed | fabricated |
|---|---|---|---|---|---|---|---|
| M1 | exact_standard | 27 | 4 | 0 | 17 | 0 | 0 |
| M1 | exact_paraphrase | 8 | 1 | 0 | 3 | 0 | 0 |
| M1 | boundary | 0 | 0 | 16 | 0 | 0 | 0 |
| M2 | exact_standard | 33 | 2 | 1 | 12 | 0 | 0 |
| M2 | exact_paraphrase | 9 | 1 | 0 | 2 | 0 | 0 |
| M2 | boundary | 0 | 0 | 15 | 0 | 0 | 1 |
| POM | exact_standard | 48 | 0 | 0 | 0 | 0 | 0 |
| POM | exact_paraphrase | 12 | 0 | 0 | 0 | 0 | 0 |
| POM | boundary | 0 | 0 | 16 | 0 | 0 | 0 |

- POM routes: {'parser->code': 48, 'router->translation->code': 12, 'router->abstain': 16}
- POM reasons: {'VERIFIED_CODE': 60, 'ABSTAIN_OPEN': 14, 'ABSTAIN_LOW_CONFIDENCE': 2}
- POM generator usage: {'prompt_tokens': 4396, 'completion_tokens': 295, 'calls': 12, 'list_cost': 0.000807}
- M1 usage: {'prompt_tokens': 9413, 'completion_tokens': 42824, 'calls': 76, 'list_cost': 0.022824}  M2 usage: {'prompt_tokens': 12253, 'completion_tokens': 39136, 'calls': 76, 'list_cost': 0.021406}

## 4. JEV usage (aggregate)

- {'requests': 124, 'input_tokens': 58444, 'output_tokens': 6238, 'latency_s': 52.04}
