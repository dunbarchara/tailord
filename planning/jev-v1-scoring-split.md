# Jev v1: split requirement scoring

Status: **in progress.** Written and approved 2026-11-30. Phases 0–3 are done and the phase 4 comparison has run (results in `planning/results/pipelines.md`); `split` is off by
default and has made no real model calls through the app.

## Goal
Jev classifies and scores each job requirement. A generative model gets the same context plus
that decision, writes the supporting text and cites its sources. It makes no scoring decision.
Keep it straightforward, establish a new baseline, then iterate.

**Not in v1:** claim ranking or selection; matching the writer's sources to what influenced Jev;
posting bounds or any other task; the `llm` (batch) matching mode; showing scores before text;
using Jev's probabilities to change behavior; tuning prompts for `gpt-5.4-mini` weaknesses.

## Design

Per requirement, after the existing code filters, embedding and retrieval:

1. **Classify** (one Jev request): `match_score` (-1, 0, 1, 2) and `semantic_type` (8 types), plus
   a yes/no "show this?" question that is used only when the type is `other`.
2. **Apply rules** (code): flags from `SEMANTIC_TYPE_RULES`, and the final score (table below).
3. **Write** (generative, only when the table says so): explanation, blurb and sources.
4. **Save** the result and Jev's raw answers.

**Jev decides a score or "not scored"; the writer follows that decision.** Every stored 0, 1 or 2
gets a writing call (gaps get an explanation only). Code overrides Jev only here:

| Semantic type on first scoring | Override |
|---|---|
| `compensation`, `location`, `application_info`, `legal` | Always -1: nothing a candidate could have or lack |
| `company_description` | A gap becomes -1; strong and partial stand as normal scores |
| `role_description`, chunk is a paragraph | The same: a paragraph introducing the role is never a gap; bullets can still be gaps |
| Any type, chunk is a lead-in line | Always -1: a short line ending in a colon ("Minimum Qualifications:") only introduces what follows |
| All other types | None |

`should_render` comes from the type rules (the yes/no answer for `other`). `include_in_scoring` is
true whenever the stored score is not -1 for `company_description`, `other` and role-description
paragraphs, and never for a lead-in line, so scored items are refreshed. Other types keep their
current rule. A lead-in line still shows as it does today (its type's display rule).

About the flag: score counts, gap questions and the letter ignore `include_in_scoring`; they use
the score and `should_render`. The flag mainly controls whether a refresh rescores the item, and
sets the "Requirement / Not a req." toggle. Today a company description can therefore show and
count as a strong match while marked as not a requirement, and refresh never updates it.

- **Err toward the lower score when Jev is split.** Jev's answer comes with a probability per
  score. A "strong" answer needs a probability of at least 0.6 (0.8 until 2026-12-03), otherwise it is stored as partial
  (`STRONG_MIN_PROBABILITY` in `requirement_rules.py`). It applies before the type rules, to
  every scoring (first, rescore, forced), and the raw answer is kept with `adjusted_from`. The
  partial-against-gap equivalent exists but is switched off (`PARTIAL_MAX_GAP_PROBABILITY`):
  see "Confidence threshold" below.
- **No score:** the explanation is a fixed sentence written by code from the type, so every
  item still says why it was not scored.
- **Rescoring** (refresh, one requirement, gap answer): keep the stored type and flags, so user
  edits and "score this anyway" are never overridden. Classify the type only if it is missing
  (manual or previously excluded chunks). This replaces the earlier idea of reapplying the type
  rules every time. It also fixes today's overwrite of `should_render` on rescore.
- **Forced scoring:** Jev's choices exclude -1, and the writer always runs.
- **Failure** of either call: the requirement is a scoring error, as today. No fallback to the
  combined call. Existing content-filter handling stays.

### Writer
- Input: the same candidate header, requirement and retrieved context Jev saw, plus the score
  (and type). The writer's copy labels the source of **every** claim, because some lines have no
  label today. Jev's input stays as benchmarked.
- Output: `rationale`, `advocacy_blurb`, `experience_sources`. No score or classification.
- Prompt: carry over the app's current writing rules, drop scoring and classification rules, say
  the score is final, and add the agreed advocacy rule (reasonable inferences from real adjacent
  experience are welcome; never claim experience the user does not have). No "dispute" flag.
- Checks in code: strong and partial need a blurb and at least one source; gaps have neither;
  every source must be present in the context (computed years of experience count as `resume`).
- Stored sources stay detailed, using the claim's own source type (today's prompt allows five and
  omits `github_pr` and `partial_response`; allow all). Users see three names: see "Source names".
- These checks cannot prove the text is supported by the cited source. That needs review.

### Code and data
- New tasks: `requirement_classification` (`system_one`, Jev) and `requirement_writing`
  (generative, `gpt-5.4` in staging and production). `chunk_matching` stays for the old path.
- Setting `scoring_pipeline`: `combined` (default at first) or `split`. Applies to `vector` mode
  only; `llm` mode always uses `combined`.
- One shared scoring function for new tailorings, refresh, single rescore and gap answers.
- Move the Jev instructions and label descriptions into `app/prompts/`, and have the eval tasks
  import them, so app and benchmark cannot drift. Move the text unchanged, so stored eval results
  stay valid. The app must not import from `evals/`.
- New nullable JSON column on `job_chunks` (Alembic migration): pipeline name, Jev model, answers
  with probabilities. Record both model ids on `Tailoring.models`.
- Log Jev calls like other model calls (tokens, cost, latency, errors).
- Update the debug panel so it does not show the combined prompt for a split run.

## Confidence threshold (decided 2026-12-03)
Chosen from Jev's recorded probabilities on the 478 mock requirements and their adjudicated labels
(`planning/results/pipelines.md`). The probabilities barely differ between asking one question and
three (median difference 0.02), so one number serves first scoring and rescoring.
- **Strong needs 0.8.** Of 127 strong answers, 35 were wrong; at 0.8, 11 are wrong and 13 right
  ones become partial. Strong precision goes from 72% to 88%, overclaims fall from 82 to 70 and
  underclaims rise from 21 to 34; accuracy stays about the same (78.5% to 78.2%). Correct strong
  answers have a median probability of 0.97; wrong ones sit between 0.4 and 0.9. Held out (the 278
  requirements outside the 200 sample) the direction is the same.
- **Lowered to 0.6 on 2026-12-03** after real tailorings read as too cautious: on the 478, 85
  strong answers match their label and 23 do not.
- **Partial against gap: no rule.** A partial answer's own probability is the same whether it is
  right or wrong (median 0.58 and 0.60). Demoting on the probability of gap at 0.4 fixes 5 and
  wrongly demotes 4; at 0.3 it fixes 12 and demotes 22. A wrongly demoted partial also loses a
  showcased experience. Revisit with more data.
- Not addressed: items labelled not scored (company and role introductions) that Jev scores
  partial or strong. About 35 of 478; no probability signal separates them.

## Source names
Users should see **Resume**, **GitHub** and **Additional Context**.

| Stored claim source | Shown as |
|---|---|
| `resume` | Resume |
| `github`, `github_pr` | GitHub |
| `user_input`, `gap_response`, `partial_response`, `additional_experience` | Additional Context |

Today the labels are inconsistent: requirement views (including the public posting view) show both
"Direct Input" and "Additional Context"; the backend map says "Additional context" and lacks most
types (Notion export shows raw values); the letter's schema and prompt use "Direct Input"; and the
experience pages use "Direct", "Response" and "Webhook". For tailoring views, export and letters,
use one shared mapping per codebase, and display old saved "Direct Input" values as "Additional
Context". The experience-management pages keep their more detailed labels.

## Phases

### 0. Deployment prerequisite
**Order matters: pushing to `main` deploys.** Set the Key Vault secrets, then apply Terraform,
then merge. Terraform reads the secrets, so it fails if they do not exist yet.
- [x] Terraform wires `prod-typesafe-api-key` and `staging-typesafe-api-key` into both backend
      Container Apps (`TYPESAFE_API_KEY`). Not validated: Terraform and Checkov were not
      installed where this was written.
- [x] Documented in `BOOTSTRAP.md` and the root README (there is no `.env.example` file).
- [x] Checked CI by reading it: tests use the test registry; the eval workflows do not run the
      startup validation and resolve only the scoring model, so they need no Jev key.
- [x] Created both secrets, reviewed `terraform plan` and applied; both backends were healthy.
      Phases 0 and 1 were later deployed to production.
- [ ] Confirm Jev credit and rate limits are enough (about $5 of credit was available when
      testing began).

### 1. Foundations (scoring behavior unchanged)
- [x] Task names and kinds; `system_one` default in the dev, production and test registries.
      The classification task requires the `jev` adapter.
- [x] Shared prompt module for Jev (`app/prompts/requirement_classification.py`); saved eval
      results still match all 478 items per model and task checked. Writer prompt, response
      model and validation. The "show?" question and forced-score note are new, untested text.
- [x] Migration and setting. Later run in local development and by the production deploy.
- [x] Unified source names. This also renames "Direct Input" in the letter prompt and the
      profile text given to models; old saved letters still validate and display the new name.
      Old letters shown from stored markdown, without structured content, keep the old text.

### 2. Split path
- [x] Classification, rules and writing as small functions; rules covered row by row by tests.
- [x] Used from all four scoring paths behind the setting.
- [x] Logging (including Jev pricing in the dashboard cost queries), model ids and debug panel.

Details settled while building:
- A first scoring that fails or times out stores no type and a "pending" note, so the retry
  still applies the first-scoring rules. A content-filter block is not retried.
- Rescoring no longer sets `should_render` in either pipeline. The single-requirement rescore
  now shows a requirement when it first marks it as scored.
- A forced score is always treated as a rescore: no rule removes the score or hides the item.
- A rescore that is not forced applies the same two score rules: introductions are never gaps, and
  lead-in lines are not scored (decided 2026-12-02 and 2026-12-03). The flags still stay as they are.

### 3. Tests (no paid calls)
- [x] Fake Jev and writer: every table row, forced scoring, rescore keeping user flags, missing
      type, source checks, each failure, timeout and content filter. (Written with phase 2.)
      Checked by breaking the rules on purpose: the tests fail.
- [x] The `combined` path behaves as before, except flag handling on rescore, which changes for
      both paths. Existing tests pass; one was updated for that change.
- [x] Gap analysis still picks the right gaps and partials from split results: a test scores a
      mixed posting with a fake Jev, then runs the real gap analysis on the saved chunks.
- [x] `make check-backend`.

### 4. Comparison (paid: estimate and approval first)
- [x] Harness built: `backend/evals/probes/pipelines.py` runs the **app's** split and combined
      scoring on the frozen mock set, with `gpt-5.4` for writing and for the combined path. It
      has a dry run, a spend cap, resumable results and a `report` command. The paid run is
      Ran on 2026-12-03: a 10-item trial, then a 200-item sample, about $2.41 in all.
- [x] Report: score and type agreement, errors, gap counts, flag differences, cost and latency.
      Jev's three questions together gave the same score as its earlier single question on 95% of
      items and the same type on 94%.
- [x] Blind review of a writing sample (14 of 40 pairs read): the text supports the score, cites
      accurate sources, invents nothing.
- [ ] Re-run the split arm with the confidence rule (estimate $0.51, cap $0.77) and compare.
- [ ] Before making `split` the default: no more errors than `combined`; no gaps on types the
      table never counts; no invalid sources; writing review accepted; score differences reviewed.
- [ ] Extend the offline CI gate to the split path (recording its cache is also a paid step).

### 5. Rollout
- [x] Ran `split` locally end to end (3 mock tailorings, gap answer, rescore, forced score,
      refresh, debug view): about $0.49, no failures. Found and fixed: pronouns guessed from the
      name when none are saved, and a refresh undoing a forced score.
- [x] `split` is the default (code and Terraform). A tailoring can choose its pipeline at
      creation (`/dashboard/tailorings/new?debug=1`); the debug tab shows cost and time.
- [ ] Check in the local app: both flows on the same posting, and the debug tab.
- [ ] Turn on in staging, check, then production. Record the baseline results in `planning/results/`.
- [ ] Remove the `combined` path later, as its own change.

## Rollback
Set `scoring_pipeline` back to `combined` and restart. The new column is nullable and can stay.
Keep the Jev key in place. Tailorings scored by `split` stay as they are until rescored; the old
path's rescore uses the same stored fields.

## Confirmed decisions (2026-11-30)
1. Both code overrides above.
2. Rescoring keeps the stored type and flags.
3. Code writes the "not scored" explanation.
4. Resume, GitHub and Additional Context for tailorings, letters and exports; detailed values stay
   stored; experience-management pages are unchanged.

## Review of Jev's judgments
`planning/results/jev-merit-review.md`: a blind review of 55 of the 200 scores found about 85% clearly
defensible, 12% borderline and 3% not defensible, and 12 of 13 differing types defensible. The
exceptions are mostly chunks that are not requirements. Two code rules now cover them: short lead-in
lines ending in a colon are not scored, and a role-description paragraph is never a gap. On the
saved 200 results they change exactly two requirements, both labelled not scored.

## Known issues to carry into the baseline
- A plain label with no colon ("Your responsibilities") is not recognised as a lead-in and is left
  to Jev.
- Company introductions: Jev's tested instructions mostly treat them as not scored, so the "score
  it when it can showcase experience" rule is handled inconsistently.
- Jev's instructions are a condensed version of the app's rubric, so some scores will differ.
- Unmet years-of-experience requirements are always gaps, based on total years.
- The writer's sources may differ from the evidence that influenced Jev (accepted for v1).
- Time to finished text may not improve; in the earlier `gpt-5.4-mini` test the average did not.
- Separate from this work: the public view fix in `critical-todos.md`.
