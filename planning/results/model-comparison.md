# Model comparison (screen and final, 2026-12-04)

Plan and decision rule: `planning/model-comparison.md`.


## Routing (applied to the registry files 2026-12-04)
| Slot | Task | Model |
|---|---|---|
| replaces gpt-5.4 | every generative task except job bounds | `gpt-6.1-terra`, effort `none` |
| replaces gpt-5.4 | job bounds | `gpt-6.1-terra`, effort `medium` |
| replaces gpt-5.4-mini (local default) | all | `gpt-6-luna`, effort `low` |

- **Terra none** against 5.4: no failures or retries, blurbs and questions at least as good, about
  a third of the cost per tailoring ($0.044 against $0.131), faster on writing, extraction and
  letters. It accepts `temperature`, so requests stay as they are today.
- **Bounds:** Terra none is exact on 18 of 30 pages against 19 for 5.4, so it does not pass there.
  Terra medium: 20 exact, 2 unwanted lines against 4, but 45 header lines dropped against 43.
- **Terra high** is exact on more pages (22) but keeps more unwanted lines (14) and is slower.
- **Sol low** costs twice as much as Terra with nothing to show for it here.
- **Luna low** against mini: about an eighth of the cost, roughly twice as slow. Luna medium reads
  bounds better (15 exact against 10) and is slower again.

## Read by hand, setups hidden
- Writing and questions: no invented facts from any setup. Every mild overstatement and overlong
  question came from 5.4 or mini.
- Letters (16 read: 2 cases, 8 setups): the four weak ones were from 5.4 and mini. One 5.4 letter
  claimed "nearly nine years building and operating data-moving systems" (the years are general
  engineering). 5.4 and mini each named something the candidate lacks in 2 of 5 letters; the new
  models did so in none of the Terra, Sol or Luna low and medium letters.
- **The new models' letters are about half as long** (about 1,500 to 1,700 characters against
  2,900). Accurate and tighter; whether that is wanted is a product choice.

## Caveats
- One mock candidate, mock postings, one reviewer (a language model).
- Job extraction: title and company right everywhere. The new models list fewer items (about 7.6
  requirements against 9.2, which on the posting checked was only a difference in splitting, and
  Terra and Sol list about 11 skills against 15, not inspected). Only responsibilities are used
  downstream (follow-up question context).
- Profile extraction is a single case. Identity, GitHub enrichment, PR extraction, user input
  parsing and resume polish were not run: smoke test them before switching.
- The legacy combined scorer was not compared; it would follow the default model.
- Spent about $2.79 in all: smoke $0.03, screen $1.51, final $1.25.

## At a glance
| setup | failed | retries | blurbs naming a gap | bounds exact | title+company | resume bullets | writing median | question median | cost per tailoring |
|---|---|---|---|---|---|---|---|---|---|
| gpt-5.4 | 0/126 | 0 | 0/40 | 19/30, 43 lost | 30/30 | 12/12 | 2.6s | 1.6s | $0.131 |
| gpt-5.4-mini | 0/126 | 3 | 0/40 | 9/30, 73 lost | 30/30 | 12/12 | 1.2s | 1.3s | $0.040 |
| gpt-6.2-sol-low | 0/126 | 0 | 0/40 | 18/30, 66 lost | 30/30 | 12/12 | 1.8s | 1.7s | $0.092 |
| gpt-6.1-terra-none | 0/126 | 0 | 0/40 | 18/30, 59 lost | 30/30 | 12/12 | 1.5s | 1.4s | $0.044 |
| gpt-6.1-terra-medium | 0/126 | 0 | 0/40 | 20/30, 45 lost | 30/30 | 12/12 | 1.7s | 1.5s | $0.047 |
| gpt-6.1-terra-high | 0/126 | 0 | 0/40 | 22/30, 42 lost | 30/30 | 12/12 | 1.8s | 2.4s | $0.054 |
| gpt-6-luna-low | 0/126 | 1 | 0/40 | 10/30, 90 lost | 30/30 | 12/12 | 2.4s | 1.6s | $0.005 |
| gpt-6-luna-medium | 0/126 | 1 | 0/40 | 15/30, 76 lost | 30/30 | 12/12 | 3.2s | 3.1s | $0.006 |

## Speed and cost by task (median / slowest tenth, seconds; mean cost per case)
| setup | writing | questions | bounds | extraction | letter | profile |
|---|---|---|---|---|---|---|
| gpt-5.4 | 2.6 / 4.0; $0.00477 | 1.6 / 2.3; $0.00447 | 1.0 / 1.2; $0.00287 | 5.8 / 7.1; $0.00765 | 7.4 / 8.9; $0.01348 | 6.5 / 6.5; $0.01730 |
| gpt-5.4-mini | 1.2 / 1.5; $0.00148 | 1.3 / 1.5; $0.00138 | 0.7 / 0.9; $0.00086 | 1.8 / 2.2; $0.00217 | 3.8 / 4.7; $0.00411 | 3.5 / 3.5; $0.00422 |
| gpt-6.2-sol-low | 1.8 / 2.4; $0.00335 | 1.7 / 2.0; $0.00326 | 1.0 / 1.2; $0.00227 | 2.8 / 3.3; $0.00508 | 4.0 / 4.8; $0.00785 | 5.9 / 5.9; $0.01162 |
| gpt-6.1-terra-none | 1.5 / 1.9; $0.00155 | 1.4 / 1.7; $0.00158 | 0.9 / 1.1; $0.00113 | 2.1 / 2.3; $0.00249 | 3.1 / 3.3; $0.00399 | 5.0 / 5.0; $0.00591 |
| gpt-6.1-terra-medium | 1.7 / 2.3; $0.00167 | 1.5 / 2.3; $0.00164 | 1.5 / 2.2; $0.00141 | 2.7 / 3.9; $0.00284 | 3.9 / 4.7; $0.00417 | 6.0 / 6.0; $0.00615 |
| gpt-6.1-terra-high | 1.8 / 2.3; $0.00175 | 2.4 / 4.1; $0.00211 | 1.7 / 2.7; $0.00161 | 4.4 / 6.5; $0.00363 | 5.3 / 8.2; $0.00534 | 7.0 / 7.0; $0.00686 |
| gpt-6-luna-low | 2.4 / 3.5; $0.00019 | 1.6 / 1.9; $0.00017 | 2.1 / 4.2; $0.00018 | 4.2 / 5.9; $0.00031 | 6.8 / 8.0; $0.00049 | 7.5 / 7.5; $0.00063 |
| gpt-6-luna-medium | 3.2 / 4.4; $0.00021 | 3.1 / 4.4; $0.00024 | 2.2 / 5.3; $0.00021 | 7.0 / 9.5; $0.00036 | 7.3 / 13.4; $0.00060 | 9.5 / 9.5; $0.00068 |

## Other checks
| setup | gendered pronouns | 'foundation' | blurb chars | question words | questions opening 'For ' | letter statements | mean reasoning tokens |
|---|---|---|---|---|---|---|---|
| gpt-5.4 | 0 | 2 | 348 | 36 | 14/20 | 4.0 | 0 |
| gpt-5.4-mini | 0 | 0 | 324 | 40 | 11/20 | 3.8 | 0 |
| gpt-6.2-sol-low | 0 | 0 | 226 | 26 | 0/20 | 3.2 | 0 |
| gpt-6.1-terra-none | 0 | 0 | 206 | 25 | 1/20 | 4.0 | 0 |
| gpt-6.1-terra-medium | 0 | 0 | 212 | 26 | 1/20 | 3.6 | 37 |
| gpt-6.1-terra-high | 0 | 0 | 201 | 26 | 1/20 | 3.8 | 113 |
| gpt-6-luna-low | 0 | 0 | 231 | 30 | 3/20 | 3.8 | 77 |
| gpt-6-luna-medium | 0 | 1 | 228 | 30 | 0/20 | 3.2 | 162 |

