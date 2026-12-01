# Eval report: match_score

478 items. Quality is against each label source separately, on each item's first run; an item whose model gave an invalid answer counts as wrong. Items with no answer because of rate limits or connection errors are excluded, not wrong. Per-class, confusion and calibration tables use the **adjudicated** labels.

## Comparison

| model | coverage | no answer | acc vs adjudicated | acc vs agreed | acc vs silver:opus-5-5 | acc vs silver:sonnet-5-5 | macro-F1 (adjudicated) | ECE | p50 ms | p95 ms | $/1k items | errors | retried | consistency |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| gpt-5.4-mini | 100% | 0 | 74.5% (70.4%-78.2%) | 73.4% (69.3%-77.2%) | 73.4% (69.3%-77.2%) | 69.0% (64.8%-73.0%) | 0.754 | n/a | 811 | 1,205 | $0.6032 | 0.0% | 0.0% | n/a |
| jev-1.14.0 | 100% | 0 | 78.9% (75.0%-82.3%) | 78.0% (74.1%-81.5%) | 78.0% (74.1%-81.5%) | 73.2% (69.1%-77.0%) | 0.788 | 0.067 | 85 | 117 | $0.0444 | 0.0% | 0.0% | n/a |

Accuracy shows the 95% Wilson interval. ECE is expected calibration error on the top-class probability (n/a where a model reports none).

## Ordered scale

| model | labels | partial credit | weighted kappa (items both on scale) | agrees whether to score |
|---|---|---|---|---|
| gpt-5.4-mini | adjudicated | 82.4% | 0.815 (343) | 90.6% |
| gpt-5.4-mini | agreed | 81.3% | 0.817 (340) | 89.3% |
| gpt-5.4-mini | silver:opus-5-5 | 81.3% | 0.817 (340) | 89.3% |
| gpt-5.4-mini | silver:sonnet-5-5 | 78.6% | 0.776 (333) | 88.3% |
| jev-1.14.0 | adjudicated | 85.7% | 0.845 (347) | 92.9% |
| jev-1.14.0 | agreed | 84.6% | 0.848 (344) | 91.6% |
| jev-1.14.0 | silver:opus-5-5 | 84.6% | 0.848 (344) | 91.6% |
| jev-1.14.0 | silver:sonnet-5-5 | 81.8% | 0.797 (338) | 91.0% |

Partial credit: 1 for an exact answer, 0.5 for one level off, otherwise 0.

## Pairwise (exact McNemar)

- vs agreed labels: gpt-5.4-mini vs jev-1.14.0 on 478 items: only gpt-5.4-mini right on 30, only jev-1.14.0 right on 52; p = 0.020 (significant)
- vs adjudicated labels: gpt-5.4-mini vs jev-1.14.0 on 478 items: only gpt-5.4-mini right on 31, only jev-1.14.0 right on 52; p = 0.028 (significant)

## gpt-5.4-mini

Cost $0.2883 total, 347,909 tokens in, 6,085 out. Latency p50 811 ms, max 1,768 ms.

Accuracy on items all silver label sources agree on vs contested items (adjudicated labels): unanimous: 75.6% of 410; contested: 67.6% of 68

| class | precision | recall | F1 | support |
|---|---|---|---|---|
| 2 | 0.77 | 0.90 | 0.83 | 99 |
| 1 | 0.51 | 0.80 | 0.62 | 112 |
| 0 | 0.96 | 0.64 | 0.76 | 137 |
| -1 | 0.95 | 0.69 | 0.80 | 130 |

Confusion (rows gold = adjudicated, columns predicted; non-zero cells only):

- -1 -> 1: 31
- -1 -> 2: 9
- 0 -> -1: 3
- 0 -> 1: 46
- 0 -> 2: 1
- 1 -> -1: 2
- 1 -> 0: 4
- 1 -> 2: 16
- 2 -> 1: 10

## jev-1.14.0

Cost $0.0212 total, 505,448 tokens in, 22,084 out. Latency p50 85 ms, max 188 ms.

Accuracy on items all silver label sources agree on vs contested items (adjudicated labels): unanimous: 80.7% of 410; contested: 67.6% of 68

| class | precision | recall | F1 | support |
|---|---|---|---|---|
| 2 | 0.72 | 0.93 | 0.81 | 99 |
| 1 | 0.62 | 0.70 | 0.66 | 112 |
| 0 | 0.87 | 0.80 | 0.83 | 137 |
| -1 | 0.99 | 0.75 | 0.85 | 130 |

Confusion (rows gold = adjudicated, columns predicted; non-zero cells only):

- -1 -> 0: 3
- -1 -> 1: 17
- -1 -> 2: 13
- 0 -> 1: 25
- 0 -> 2: 2
- 1 -> 0: 14
- 1 -> 2: 20
- 2 -> -1: 1
- 2 -> 1: 6

Calibration on the top-class probability (adjudicated labels):

| confidence | n | mean conf | accuracy |
|---|---|---|---|
| 0.3-0.4 | 4 | 0.39 | 25.0% |
| 0.4-0.5 | 48 | 0.46 | 56.2% |
| 0.5-0.6 | 76 | 0.55 | 64.5% |
| 0.6-0.7 | 94 | 0.64 | 78.7% |
| 0.7-0.8 | 54 | 0.74 | 72.2% |
| 0.8-0.9 | 57 | 0.85 | 87.7% |
| 0.9-1.0 | 145 | 0.96 | 94.5% |

If only answers at or above a confidence were kept:

| threshold | coverage | accuracy |
|---|---|---|
| 0.5 | 89.1% | 81.9% |
| 0.7 | 53.6% | 88.3% |
| 0.9 | 30.3% | 94.5% |
| 0.99 | 7.5% | 97.2% |
