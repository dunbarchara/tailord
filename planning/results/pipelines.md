# Pipelines: combined vs split

Version `3f95edc7`.

Items finished by both arms: 200 (compared on score: 200)

## Failures
| arm | failed requirements | by error |
|---|---|---|
| combined | 0/200 (0%) | - |
| split | 0/200 (0%) | - |

## Against the adjudicated labels
| arm | score matches label | type matches label |
|---|---|---|
| combined | 160/200 (80%) | 164/200 (82%) |
| split | 153/200 (76%) | 187/200 (94%) |
| jev asked one question at a time (earlier run) | 157/200 (78%) | 193/200 (96%) |

Scores are after the rules; the single-question row has no rules.

## Jev: three questions together vs one at a time
| question | same answer as before |
|---|---|
| match_score | 191/200 (96%) |
| semantic_type (now sees the candidate's experience) | 188/200 (94%) |

## Combined vs split scores
Same score on 165/200 (82%). Rows are combined, columns split.

| combined \ split | -1 | 0 | 1 | 2 |
|---|---|---|---|---|
| -1 | 91 | 0 | 2 | 5 |
| 0 | 0 | 29 | 2 | 0 |
| 1 | 3 | 9 | 28 | 13 |
| 2 | 1 | 0 | 0 | 17 |

## Requirements that should not be scored
| arm | items labelled pay/location/apply/legal/company | of those, given a score | of those, given a gap | items the arm itself typed pay/location/apply/legal that it scored |
|---|---|---|---|---|
| combined | 104 | 18 | 0 | 0 |
| split | 104 | 19 | 0 | 0 |

## Show and count flags vs the rules for the labelled type
| arm | items checked | show flag differs | count flag differs |
|---|---|---|---|
| combined | 190 | 0 | 2 |
| split | 190 | 1 | 20 |

The split pipeline counts company descriptions and 'other' items that are scored, on purpose, so some count-flag differences are expected there.

## Text and sources
| arm | cites a source not in the context | strong/partial without blurb | strong/partial without source | gap or unscored with blurb/source |
|---|---|---|---|---|
| combined | 0 | 0 | 0 | 0 |
| split | 0 | 0 | 0 | 0 |

## Cost and time
| arm | total | per requirement | median ms to finish | mean ms to finish |
|---|---|---|---|---|
| combined | $1.9207 | $0.00960 | 2950 | 3225 |
| split | $0.4910 | $0.00245 | 1625 | 1526 |

Split: median 193 ms until Jev has the score, then a writing call on 105/200 (52%) of requirements (median 2351 ms).

## Notes from the review

**Run.** 200 mock requirements (every one of the types the rules act on, plus a random share of
the rest), scored once by each pipeline with `gpt-5.4` for the combined call and the writer.
Cost about $2.41 in total, trial included. Six combined calls were turned away by the Azure rate
limit and re-run; nothing else failed.

**Against the criteria in the plan**
- Failures: none in either arm.
- Gaps on types the table never counts: none in either arm.
- Sources outside the context: none in either arm (the writer's reply is checked in code).
- Writing: in a blind read of 14 of the 40 review pairs, both arms' text supported the score
  it came with, and nothing was invented. The only slips were small: one combined blurb stretched
  "follow-up work" to cover an onboarding change, and one split rationale phrased a payment
  integration confusingly. Split blurbs mention missing evidence less often (32 of 67, against
  48 of 71 for combined); none of the strong matches in either arm do.
- Score differences (35 of 200): reviewed below.

**Where the scores differ.** Jev answers "strong" about twice as often: 35 requirements against 18
for combined. On the adjudicated labels, 21 of those strong answers should have been partial or not
scored (11 not scored, 7 partial, 3 gap), against 4 for combined. Jev's wrong strong answers are
mostly unsure: median confidence 0.37, and 13 of the 21 at 0.5 or below, against a median of 0.97
for its 14 correct strong answers. Combined is more often wrong the other way, giving partial where the label is a gap (12,
against 6) or not scored (18, against 12). Overall: 80% of combined scores match the label against
76% of split (not a significant difference, p = 0.26). Types are better with Jev: 94% against 82%.

**Company introductions.** Both arms score about 18 of 31 company descriptions, where the labels
say not scored. The company rule keeps these from becoming gaps; it does not stop them being
scored when the answer is partial or strong.

**Cost and time.** Split costs about a quarter as much per requirement and finishes in about
half the time, and its score is ready after about 0.2 seconds.
