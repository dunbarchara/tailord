# Session log: Jev eval testing (started 2026-11-28)

Entries are in the order the work happened. The first three were written after the fact, when the log was requested.

## 1. Repository recap
- Checked branch, recent commits and planning files. `dunbarchara/jev` was clean, matched its remote-tracking branch (no fetch run), and was 18 commits ahead of local `main`.
- A combined command that also checked for a pull request was denied. I reran only the local git and file checks, so pull request status is unchecked.
- Per `jev-and-evals.md`: per-task model routing and the classification eval harness are done, `semantic_type` is benchmarked, and two chunking bugs are fixed. Jev handles no production task yet.

## 2. Remaining benchmarks and phases
- Planned and not yet benchmarked: `match_score` and `job_bounds`.
- I found no numbered dependency tiers in the plans I searched, only two chains: `job_bounds` -> chunks -> `semantic_type`, and claims -> retrieval -> `match_score`.
- Proposed phases: (1) `match_score`, (2) `job_bounds`, (3) possible extras (claim classification, gap yes/no decisions), each needing confirmation that it is a standalone decision.
- The plan's fit table lists claim dedup as an LLM task. A code search suggests it uses embedding similarity (`app/services/claim_dedup.py`; search and partial output only, not a full review).

## 3. Agreed next step
Start Phase 1 with a check of the `match_score` labels. No paid calls.

## 4. `match_score` label check
Read the labeling tool, label definitions, scoring rubric (the production prompt) and adjudications, then compared both silver label sets, the agreed set and the adjudicated set over all 478 items. No labels, code or prompts were changed.

**Already handled:** `adjudications.json` sets the 8 section labels and banners to -1 (this changed 2 labels; the other 6 were already -1).

**The 78 disagreements between the two labelers:**

| Group | Count |
|---|---|
| 1 (partial) vs 2 (strong) | 29 |
| 0 (gap) vs 1 (partial) | 20 |
| Scored vs not scored (-1) | 27 |

Of the 27, 19 are `role_description` chunks: 18 role intro paragraphs and 1 bullet (`wd-01:10`). The other 8 are 4 requirements, 2 section labels (already adjudicated), 1 company description and 1 location line.

**Findings**
1. **Role intro paragraphs** ("We're looking for a ... You'll ...") drive most of the scored-vs-not split. The rubric has no explicit rule for them.
2. **Two non-requirements are still scored in the adjudicated set:** `wd-01:2` (a location line, labeled 1; the rubric says location lines are -1) and `lever-06:4` (an intro paragraph typed as company description, labeled 0).
3. **Years in a specific field:** rubric rule 3 says to compare year thresholds with total experience (8.7 years for the test profile). Read literally, requirements such as 5+ years in product design or recruiting would score 2. Both labelers scored many unrelated-field items 0 instead. Borderline cases are inconsistent: `site-01:16` (SRE/DevOps) is 0, while `lever-01:15` (data pipelines) and `gh-07:14` (performance-sensitive web apps) are 2 in the final labels.
   - This may also affect the live app: a model that follows rule 3 literally could overstate a candidate's fit. This comes from reading the prompt; I have not tested model behavior.
4. **The 1-vs-2 and 0-vs-1 splits** (49 items) are adjacent levels. From the list, many look like judgment calls (for example soft skills). I did not re-judge them one by one.

**Limit:** I reviewed disagreements, non-requirement chunk types and year-based items. Other items where both labelers agree were not audited.

## 5. Proposed label rules (awaiting decision)
- **A.** Role intro paragraphs: -1. The individual responsibility bullets are scored separately in most postings (not checked for every posting).
- **B.** `wd-01:2` and `lever-06:4`: -1.
- **C.** Year thresholds in a specific field: count only relevant experience; if it falls short, score 0. This differs from the current production wording, so the rule given to the benchmarked models must be updated to match, or the comparison is unfair. Changing the prompt used by the live app is a separate decision. The affected items need review against the test profile.
- **D.** Adjacent-level splits: leave the labels as they are. Report results per label source, with agreed and contested items separated and a measure that gives partial credit for being one level off.

Corrections would go in `adjudications.json` with a reason each; the silver label files stay untouched.

## 6. Decisions from review
- **A. Intro paragraphs:** score as 1 or 2 when it showcases the candidate's experience; otherwise -1 (unscored), never 0 (gap). Whether the live app behaves this way still needs checking.
- **B. `wd-01:2` and `lever-06:4`:** use judgment, and note for later review. These are test answer labels only. Both will be -1 (`lever-06:4` follows from rule A).
- **C. Years in a specific field:** no change to the app; give reasonable benefit of the doubt, since claims rarely say how long each skill was used. Existing labels stay; report year items separately.
  - **Backlog (review later):** rubric rule 3 uses total career years and never allows 1 (partial) for an unmet year threshold. That does not allow "partial" for a case like 5+ years of Kubernetes asked, 1 year evidenced. Read literally, it can also score unrelated-field requirements as 2.
- **D. Jev judgment:** answers with a logical basis are acceptable even when they differ from labels. Keep the strict score and add a "reasonable answer" score. Review both models' disagreements without showing which model gave each answer.
- **Priority:** use Jev's speed and cost advantage wherever practical, tuning prompts as needed.

## 7. Approved: steps 1 to 5
1. Update labels and test instructions for A and B, rechecking intro paragraphs.
2. Add `match_score` support to the harness, with partial credit for off-by-one answers.
3. Dry-run cost estimate.
4. Run Jev vs `gpt-5.4-mini` and review disagreements.
5. If Jev holds up, test the split design (Jev scores, a generative model writes).

**Rule:** get approval for a dollar amount before any paid call. About $5 is available on the Jev account.

## 8. Step 1: label corrections (done, free)
- Tagged 25 role intro paragraphs in `evals/data/labels/intro_paragraphs.json` (picked by reading the longer description-type paragraph chunks). Final labels: 10 unscored, 12 partial, 3 strong, none a gap.
- Added corrections to `adjudications.json`, each with a reason; silver and agreed files are untouched. The adjudicated set now differs from the agreed set on 16 `match_score` labels (2 before).
  - 9 intro paragraphs from gap to -1, plus `lever-06:4` (rule A/B).
  - `wd-01:2` (location line) to -1 (B).
  - **Review later (my judgment; both labelers said -1):** `site-03:22`, `amzn-01:29` and `ashby-03:11` to partial, because scoring them showcases experience. `amzn-01:29` is the weakest case.
- Company-only blurbs were left unchanged.
- Rebuilding also rewrote timestamps in `semantic_type.adjudicated.jsonl`; I restored that file.

**Live app finding (from code reading):** `chunk_matcher.py` forces `role_description` chunks into scoring and display, and gap analysis picks up any displayed chunk scored 0. So an intro paragraph scored 0 shows as a gap. Rule A is not enforced; it depends on the model returning -1. **Backlog:** app change.

## 9. Step 2: `match_score` in the eval harness (done, free)
- New task `evals/tasks/match_score.py`: a 4-way choice (2, 1, 0, -1). Both models get the same instructions, condensed from the production rubric (without its examples), plus rule A. The total-years rule is unchanged (decision C).
- This measures scoring on its own, not the current combined production call.
- For tagged intro paragraphs, "gap" and "not scored" count as the same answer, for labels and predictions.
- Reports now include partial credit (0.5 for one level off), weighted kappa and agreement on whether to score.
- Added a `match` suite (`gpt-5.4-mini`, `jev-1.14.0`) and tests. Eval unit tests passed (one skipped); ruff lint and format checks passed. I did not run the full backend suite.
- Not yet built: reporting year-requirement items separately (C) and the "reasonable answer" score (D). Both come with step 4.

## 10. Step 3: cost dry run (done, nothing called)
| Model | Calls | Estimate |
|---|---|---|
| `gpt-5.4-mini` | 478 | $0.2867 |
| `jev-1.14.0` | 478 | $0.0210 |
| **Total** | | **$0.3077** (suggested cap $0.4615) |

The saved retrieval data is reused, so no new embedding cost. **Waiting for approval.** Nothing has been committed.

## 11. Step 4: benchmark run (approved cap $0.47)
961 calls (including retries), **$0.3095 spent**, no errors; 5 rate-limit backoffs, all recovered. Repeated `llm_call_log_write_failed` warnings appeared; likely the app's own call logging with no local database (not checked). Report: `planning/results/match_score.md`.

## 12. Clarified product rules
- **Private view:** never hide scoring data. Gaps are always shown, with the reason.
- **Public view:** showcases strong and partial matches with advocacy text; gaps are not highlighted.
- **Intro paragraphs (job or company):** score when it is a real surface to showcase experience for this role; otherwise "not applicable". It should not count as a gap merely for being unrelated to the role (for example, a company's social platform when applying for a security role).
- Decisions should be consistent, explainable and transparent.

**How this fits section 8:** the existing "not scored" result (-1, status `skipped`) is the "not applicable" mechanism. The earlier finding does not mean gaps should be hidden. The gap is only that an intro scored 0 counts as a real gap, because nothing turns it into "not applicable". Any later fix should set it to not applicable at scoring time, with a recorded reason, and never filter real gaps out of the private view.

**View check (code reading only, not run; not every component was read):**
- The private chunks endpoint returns every chunk, unfiltered. The posting view colors gaps and shows their reason when expanded.
- The private posting and analysis views leave out chunks marked not to display or not display-ready (and the posting view, chunks without a section). This is not based on the score. I did not check whether any scored gap can end up in those groups.
- The public view gives gaps no highlight and hides the reason on screen.
- **Review soon:** the public endpoint (`get_public_tailoring`) sends the full chunk data when the posting is public, including gap scores and `match_rationale`. A visitor could read them in the page's network data even though the screen hides them. Not changed.

## 13. Step 4: benchmark results (adjudicated labels, 478 items)
| | `gpt-5.4-mini` | `jev-1.14.0` |
|---|---|---|
| Strict accuracy | 74.5% | 78.9% |
| Partial credit | 82.4% | 85.7% |
| "Reasonable answer" (blind review) | 88.7% | 92.3% |
| Median latency | 811 ms | 85 ms |
| Cost per 1k items | $0.60 | $0.044 |

- Jev is ahead on strict accuracy (p = 0.028) and on reasonable answers (34 items only Jev got right vs 17 only mini, p = 0.024). On this standalone test Jev was about 14x cheaper and 10x faster.
- Cost: $0.2883 mini, $0.0212 Jev.

## 14. Step 4: "reasonable answer" review
- 153 items had a model answer differing from the label. For each, I saw the item and the distinct answers (label and models mixed, unattributed) and marked every reasonable one. Verdicts: `planning/results/match_score_review_verdicts.txt`. Items where both models matched the label count as reasonable without review.
- Standards fixed beforehand: a named tool absent from the profile is a gap; related evidence supports partial or strong for soft skills and responsibilities; non-requirements stay unscored, and company or team blurbs may be scored only when they describe related work.
- **Limits:** one reviewer (Claude, the same model family as the labelers). I had already seen the overall confusion totals. I judged against the full test profile, while models saw only the header and retrieved context. One mock profile, mock postings.
- **Main weaknesses** (answers judged not reasonable):
  - Jev (37): 18 scored a non-requirement (mostly company or team blurbs, some intros, a location line, a section label), 10 overrated, 7 underrated, 1 skipped a scorable item, 1 marked a non-requirement as a gap.
  - Mini (54): 27 scored a non-requirement, 22 overrated, 5 skipped something scorable.
  - Both received the same instructions, which say company descriptions are unscored and have no relevance rule for company blurbs. **Prompt tuning:** add the clarified rule from section 12, then rerun (paid).
- **Jev confidence** (its `confidence` field): at 0.7 or higher, 99.0% reasonable on 43% of items; at 0.5 or higher, 97.8% on 67%. Thresholds were checked on this same data. Most of Jev's unreasonable answers had confidence under 0.5.
- **Years items (33):** reasonable on 32 (mini) and 31 (Jev). I judged `site-01:16` as a gap only, which is stricter than the total-years instruction.
- **Labels to review:** I judged 8 adjudicated labels not reasonable: `gh-08:24`, `site-03:39`, `site-03:41`, `wd-01:7`, `wd-01:10`, `wd-01:14`, `wd-01:18`, `wwr-01:19`. Labels were not changed.

## 15. Step 5: proposed design (not built; no spend)
- Jev passes the quality bar on this test.
- Because the private view must explain gaps, every **scored** item (gap, partial, strong) still needs generated text: a reason, plus advocacy text for partial and strong. Only unscored items can skip the generative call, so end-to-end savings will be much smaller than the scoring-only result.
- Compare: (A) the current combined production call, with (B) Jev scoring, then `gpt-5.4-mini` writing text for the given score. Measure quality, including whether the text agrees with the score, plus cost, time to first score and total time.
- A possible benefit to measure: scores could appear first, with text filled in afterwards.
- Needs a dry-run estimate and approval before any paid call.

## 16. Decisions after the match score results
- **Use Jev wherever it reasonably makes sense.** Where a flow mixes classification and writing: Jev classifies, then a generative model writes text given that classification and the context. Comparable quality differences are acceptable; handle limits with prompts or better instrumentation and iterate.
- The public view data issue is recorded in the new `planning/critical-todos.md`, to do after the Jev work.
- Further paid runs are fine if each cost is approved first.
- Commit in manageable pieces; find a good point soon.

## 17. Step 5: building the split test
- `backend/evals/probes/split_scoring.py` compares (A) the app's single-item vector scoring call with (B) the stored Jev score followed by a `gpt-5.4-mini` call that only writes text. It does not cover the app's batched scoring paths.
- B reuses the stored Jev results (no new Jev cost) and uses Jev's raw score, without the hand-tagged intro normalization the app would not have.
- Unscored (-1) items get no writing call. The writer can flag a score it thinks is wrong; the flag does not change the score.
- `vector` is the code's default matching mode, so arm A matches the default single-item path (deployed settings only searched for an override in the Azure Terraform files).

## 18. Step 5: dry run (nothing called)
Random sample of 100 items (fixed seed).

| Arm | Paid calls | Estimate |
|---|---|---|
| A: combined | 100 | $0.3279 |
| B: split, writing only | 78 | $0.0842 |
| **Total** | 178 | **$0.4120** (suggested cap $0.62) |

Output lengths in the estimate are guesses and no prompt-cache discount is assumed, so the combined arm may cost less in practice. B reuses stored Jev results. Ruff passed after formatting. (Correction: when this was written, the test run's output had not actually confirmed a pass. Rerun before the paid call: 164 passed, 1 skipped.) The new probe has no tests of its own, and its paid path has not run. **Waiting for approval.**

## 19. Step 5: approved run and results
Approved cap $0.62. **Spent $0.3767** (estimate $0.4120); 178 calls recorded.

| 100 sample items | A: combined call | B: Jev scores, mini writes |
|---|---|---|
| Cost | $0.2951 | $0.0861 (includes Jev's share from the earlier run) |
| Median time to a score | 1235 ms | 85 ms |
| Mean time to score and text | 1246 ms | 1243 ms |

- B is about 3.4x cheaper even though 78 of 100 items still needed writing. The likely main reason is size: A sent 317k input tokens (about 71% cached), B's writer 51k (none cached).
- Time to finished text is no better on average. The writer alone has a median of about 1.45 s, so items that need text probably finish later than with A; the average is pulled down by items needing no writing.
- Same score on 74 of 100. Largest difference: 14 items A called partial and Jev called a gap. Others: 4 strong to partial, 3 partial to unscored, 2 partial to strong, 2 unscored to strong, 1 gap to unscored (A to Jev).
- The writer disputed Jev's score 0 times, so that flag should not be relied on as a safety net.

### Text review
40 randomly chosen items (33 with text in each arm), arms shuffled as X/Y, verdicts recorded before unblinding. A text was flagged if it claimed something the evidence did not support, or read as more positive than the evidence or its score justified.

| | A: combined | B: split |
|---|---|---|
| Texts flagged | 10 of 33 | 6 of 33 |

- Common problem in both: blurbs that oversell, e.g. "could ramp quickly" or "plausible ramp" for experience that is not shown. Worth a rule in whichever writing prompt is used.
- Verdict: split text is comparable or better on this sample. The sample is too small to claim it is better.
- Limits: one reviewer (Claude); blinding is partial because the writing styles differ and one output had appeared in the run log; evidence was checked against the whole mock profile, not each item's retrieved context; one mock profile. The two arms also use different writing instructions, and A's app prompt was not tuned for this comparison. Batched scoring paths were not tested.
- Verdicts: `planning/results/split_scoring_review.md`.

## 20. Commits
- No real users yet, so the public view detail in this log is fine to commit as written. The fix is still open in `planning/critical-todos.md`.
- Three commits were approved by the user in chat (match_score eval, split scoring probe, planning notes), but the commit command was blocked by a permission denial. **Nothing is committed yet.** Not retried.

## 21. Decision: advocating from adjacent experience
- Tailord is an experience repository and an advocate. Some reasonable stretch is wanted, as long as it is rooted in the user's history.
- Real adjacent experience should be highlighted, including in partial matches. A reasonable inference from it is fine (e.g. Terraform experience suggests a foundation for picking up other infrastructure-as-code tools).
- Proposed wording rules (not yet applied to any prompt): name the real experience; draw a connection a person could reasonably argue; never say or imply the user has done something they have not; with nothing adjacent, make no stretch. Scores stay as they are; the private rationale stays candid about what is missing.
- This changes how to read section 19: some flagged texts (such as "could ramp quickly" claims) may be acceptable under this standard. The flags have not been re-judged, so the 10 vs 6 counts reflect the stricter standard.

## 22. Commits: cause and workaround
- Cause: the project's `.claude/settings.json` denies `git commit*`, `git push*` and `gh *` (this also explains the earlier denied command). The rule was left unchanged and no way around it was attempted.
- Workaround agreed as the fallback: finished work is **staged**. Staged means ready to commit. `planning/pending-commits.md` lists how to split it into commits later.


## 23. Model context for writing quality
- Production is not expected to use anything weaker than GPT-5.4 for advocacy text or for applying the user's background to a job. `gpt-5.4-mini` showed limits at this in early development, so its writing quality here should be taken with a grain of salt.
- Later: once the Jev refactor is done, review the platform's fidelity with production-grade models, possibly with better evaluation tools.

## 24. Writer instructions updated (test probe only; no spend)
- Applied the advocacy rules from section 21 to the split probe's writer. App prompts are unchanged.
- Added a `rewrite` command that reruns only the writing call on the same 33 reviewed texts, keeping results separate per version of the instructions, so old and new can be compared.
- Dry run: 33 calls, estimate **$0.0387** (suggested cap $0.06; the old writing on these items actually cost $0.0348). No new Jev spend. Lint and eval tests pass; the paid path of `rewrite` has not run. **Waiting for approval.**
- Commit limit: leaving the project settings as they are; the user may allow `git commit` later.

## 25. Writer rewrite: approved run and results
Approved cap $0.06. **Spent $0.0388** (estimate $0.0387). No new Jev spend. 33 texts: 23 blurbs and 10 gap reasons. Not blind; one reviewer; `gpt-5.4-mini` only.

- **Better:** related experience is used more consistently to argue a foundation (e.g. Python toward other languages, ETL toward reporting automation, payment integration work toward a payments team). No invented tools or employers noticed.
- **Gaps:** all 10 have no blurb, so nothing was stretched there; their reasons are much like before.
- **Problem: blurbs still say what is missing** (9 of 23, was 8 by a keyword count), often as "even though the evidence does not show...". That is internal wording in public text. Likely cause: the instruction said the blurb "need not" list gaps instead of forbidding it.
- **Problem: formulaic.** 20 of 23 use "foundation" (was 2), likely echoing the instruction's wording. Average length rose from 46 to 52 words.
- **Overstated:** `wwr-02:7` claims a background in end-to-end feature delivery (wording taken from the job post); `wwr-02:22` calls the user active in public code, which imported repositories do not show. `gh-08:13` stretches weakly toward distributed teamwork.
- The writer again disputed no scores.
- Proposed next edit: blurbs never mention missing experience or "the evidence" (that belongs in the rationale); vary the phrasing; do not borrow the job's wording as a claim about the user. **Not applied; waiting for approval of the edit and a rerun.**

## 26. Decision: pause writing-prompt iteration
- The proposed edit and rerun in section 25 are **not being done** (nothing changed, nothing spent). The user first approved them, then reasoned against iterating now; treated as on hold.
- Why: the benchmarking is mainly to decide whether Jev can take over classification-type tasks. In earlier development, a stronger writer model had much less of the context bleed and invented detail seen with smaller ones. Don't lengthen prompts to fix problems not yet seen on production-grade models.
- The advocacy rules already added to the test probe stay: they express product intent. App prompts are unchanged.
- **Check on production-grade models before changing any prompt:**
  - blurbs mentioning missing experience or "the evidence" (the probe's instructions only say the blurb "need not" list gaps, so this may persist);
  - repeated wording such as "foundation" (possibly echoed from the instructions);
  - claims borrowed from the job post, or not shown by the evidence;
  - weak stretches from unrelated experience.
- Also for that review: the match_score comparison used `gpt-5.4-mini` as the baseline. Jev has not been compared with a stronger model on scoring.

## 27. job_bounds benchmark: built and dry run (nothing called)
- `backend/evals/probes/job_bounds.py`: a separate probe, since finding a span does not fit the classification runner. Uses the 30 frozen mock pages and existing boundary labels. No new labels.
- Approaches: the app's anchor prompt on `gpt-5.4-mini` and on `gpt-5.4` (what staging and production route this task to); Jev asking keep/drop per line (`jev-lines`); Jev picking the first and last line (`jev-edges`).
- Scoring on non-blank lines against each label source: exact boundaries, real content lines lost (the costly error), junk lines kept, overlap. A keep-everything row shows the app's fallback.
- Fixed before any results: `jev-lines` keeps the contiguous run with the strongest keep probabilities, because the labels are contiguous spans.
- `jev-edges` only works up to 255 non-blank lines per page. These pages have at most 62; long real pages could exceed the limit.
- New tests (including the Jev paid path with a fake client), lint and eval tests pass. The live paid path has not run; how Jev bills many questions in one request, and whether it limits their number, is unconfirmed.

| Approach | Calls | Estimate |
|---|---|---|
| anchors, gpt-5.4-mini | 30 | $0.0321 |
| anchors, gpt-5.4 | 30 | $0.1071 |
| jev-lines (assumes worst-case billing) | 30 | $0.0618 |
| jev-edges | 30 | $0.0038 |
| **Total** | 120 | **$0.2049** (suggested cap $0.31; Jev part about $0.066) |

**Waiting for approval.**

## 28. job_bounds: approved run and results
- Approved cap $0.31. **Spent $0.1300** (estimate $0.2049); Jev's part about $0.012, far below the worst-case estimate. All 120 calls recorded; `jev-lines` requests with many questions were accepted.
- Details: `planning/results/job_bounds.md`.
- Jev is about 7 to 10x faster and, per line, about 10x cheaper than `gpt-5.4` (first/last-line version about 37x cheaper).
- No approach wins outright. The anchor approaches and `jev-edges` lost nothing below the kept text. `gpt-5.4`'s higher lost count is at the top of pages.
- `jev-lines` as built cut real pay and role text because of the contiguous-span rule chosen here, not because of Jev's answers. Allowing gaps (a check chosen after the results) keeps that text and drops legal blocks inside the posting. Needs confirming on other pages, and an app change to support gaps.
- This was the last of the main planned benchmarks. Next: decide how Jev goes into the app, then the public view fix.
- Back at the dev machine: `planning/pending-commits.md` removed. Work is staged for the user to commit.

## 29. Model call map
- The match_score and job_bounds work was committed by the user.
- Added `planning/llm-call-map.html` (static, self-contained): the 11 LLM tasks plus embeddings, and the flows that call them. Traced from the code, no model calls made. It is a snapshot and will not update itself. Not staged.
- Added click-for-details panels to the call map: input and output examples, prompts, JSON schemas, task type and Jev split. Prompts and schemas are generated from the code. Scoring and boundary outputs are recorded from earlier mock-data runs; the rest are hand-written, labeled as such, and checked against the response models. No new model calls. The generator script is a temporary file, not in the repo.

## 30. Decision: simple v1 for splitting requirement scoring
- Jev decides the score (and other classifications) without selecting or ranking claims. A capable generative model gets the same context plus Jev's decision, writes text supporting it and cites its sources. It makes no scoring decision.
- Why: easier to build, fewer moving parts, and it gives a baseline. Aligning the evidence behind the score with the sources in the text is deferred until that baseline exists.
- General approach: use Jev in the most straightforward way, take classification and scoring away from generative models, establish a new baseline, then iterate. The claim-selection test proposed earlier is not being built now.

## 31. v1 plan written; call map corrected
- Plan: `planning/jev-v1-scoring-split.md`. Not started; four points need confirmation. No paid calls.
- Found while planning: the Jev API key is missing from the infrastructure files and must be added before any task is routed to Jev.
- Corrected the call map's scoring note: code already derives both flags from the semantic type for 7 of 8 types (first scoring run only).

## 32. Plan clarifications
- Corrected the plan: "strong and partial blurbs not counted in scoring" was wrong. Score counts, gap questions and the letter ignore `include_in_scoring`. Plan now says Jev decides a score or "not scored", with two code overrides.
- Checked source names: user-facing labels are inconsistent today. Plan now proposes Resume, GitHub and Additional Context, with detailed stored values. Awaiting confirmation.

## 33. Plan approved
- Approved: both code overrides, keeping stored type and flags on rescore, code-written "not scored" explanations, and the three source names for tailorings, letters and exports (experience pages unchanged). Building has not started.
- Plan, call map and log staged for the user to commit.

## 34. Phases 0 and 1
- Phase 0: Terraform and docs for the Jev key. Secrets and `terraform apply` are the user's step, and must happen before this reaches `main`.
- Phase 1: two new tasks and routing, shared Jev prompts (eval fingerprints unchanged), writer prompt and checks, `job_chunks.classification` migration, `scoring_pipeline` setting (not used yet), unified source names.
- Found: Notion export re-validates saved letters, so the old "Direct Input" value is still accepted and renamed.
- Checks: ruff and bandit pass; 539 non-database tests passed, 1 skipped; offline eval gate 10/13 (passes 70%); frontend type check, lint (1 warning in an untouched file), 28 tests and build pass.
- Not run: database integration tests and the migration against a database (Docker not running), Terraform and Checkov (not installed), pip-audit, npm audit. No paid calls.

## 35. Azure apply, deploy and Docker build fix
- Terraform apply added the Jev key to both backends. The apply leaves traffic on the old
  revision (Terraform ignores later traffic changes); the deploy workflow does the promotion.
- The first deploy failed building the backend image: the Dockerfile did not copy
  `.python-version`, so uv chose Python 3.15, which a locked dependency has no wheel for.
  Fixed by copying the file. The production deploy then succeeded.

## 36. Phase 2: split scoring path
- Added `requirement_rules.py` (code rules) and `requirement_scorer.py` (Jev call, rules,
  writer). All four scoring paths reach it through the existing vector scoring function.
  `scoring_pipeline` still defaults to `combined`.
- Decisions made while building are listed under phase 2 in `jev-v1-scoring-split.md`.
  One question about rescoring company descriptions is open there.
- Debug view shows the prompts of whichever pipeline scored the tailoring. Dashboard cost
  queries now price Jev.
- Phase 3's fake-model tests were written alongside.
- `make check-backend` (735 passed, 1 skipped, including database tests) and
  `make check-frontend` passed. Eval fingerprints unchanged.
- No paid model calls. The three-question Jev request has not been tried against the real API.

## 37. Phase 3: tests
- Added the gap analysis test on split results: nine kinds of requirement go through the real
  rules and the real gap analysis. Only shown gaps and partials get questions; company
  introductions, scored pay, location and hidden items do not.
- Broke the rules on purpose to confirm the tests catch it, then restored them.
- `make check-backend`: 736 passed, 1 skipped. No paid calls.

## 38. Phase 4: comparison harness
- A rescore that is not forced now keeps a company introduction from becoming a gap.
- Moved the part of scoring that follows retrieval into one function (`score_with_claims`),
  used by the app and by the new comparison harness, so the comparison runs the app's own code.
- Harness: `evals/probes/pipelines.py`. Dry-run estimates, from the frozen mock postings with
  `gpt-5.4`: 10-item trial about $0.15; 200-item sample (every requirement of the types the rules
  act on, plus a random share of the rest) about $2.76; all 478 about $7.21. Jev is about $0.02
  of the sample figure. No paid calls made yet.

## 39. Phase 4: results
- Ran the comparison on 200 mock requirements with `gpt-5.4`: about $2.41 in all (trial $0.14,
  sample $2.27). Six combined calls hit the Azure rate limit and were re-run.
- No failures and no invalid sources in either arm; no gaps on pay, location, application or
  legal text. Split costs about a quarter as much per requirement and takes about half the time.
- Scores match the adjudicated labels 80% (combined) and 76% (split), not a significant difference;
  types 82% and 94%. Jev says "strong" about twice as often as combined, and its wrong strong
  answers are mostly low confidence (median 0.37, against 0.97 for the right ones).
- Small fix found in the trial: a writer may repeat a source label in full (`github: repo-name`);
  the writer's reply model now reads that as `github`, which saves a billed retry.
- Details and the review notes: `planning/results/pipelines.md`.

## 40. Confidence threshold for strong answers
- Decided to bias down when Jev is split. From the recorded probabilities and labels: a strong
  answer needs a probability of at least 0.8 (strong precision 72% to 88%, overclaims 82 to 70,
  accuracy unchanged). No rule for partial against gap: the data does not separate right partials
  from wrong ones. Both numbers are named constants in `requirement_rules.py`.
- Built it in the scorer (before the type rules, every scoring, raw answer kept as
  `adjusted_from`) with tests, including the exact boundary.
- The comparison harness now versions each arm separately, so re-running only the split arm
  with the new rule costs about $0.51 and keeps the combined results.

## 41. Do Jev's judgments have merit on their own?
- Asked to judge Jev against the product rules rather than against the model-written labels.
  Blind review of 55 requirements (43 that differ from the labels, 12 controls): about 85% of the 200
  scores clearly defensible, 12% borderline, 3% (six) not defensible; 12 of 13 differing types
  defensible. Details in `planning/results/jev-merit-review.md`.
- The six are mostly not-requirements that got scored (a "Minimum Qualifications:" line, an
  interview-process paragraph, an unrelated role paragraph as a gap).
- Decided not to run the $0.51 split re-run: it would only measure the confidence rule against the
  labels. The rule is a product choice, and a small local end-to-end run in phase 5 will exercise it.

## 42. Two rules for chunks that are not requirements
- Built the two rules proposed in the merit review: a short line ending in a colon (up to 20
  words) is not scored, and a role-description paragraph is never a gap, as for company descriptions.
  Bullets that describe the role can still be gaps. Both apply to first scoring and to rescoring that
  is not forced; a lead-in line also stops counting as a requirement.
- On the saved 200 results the rules change exactly two requirements, both labelled not scored.
  Breaking each rule on purpose makes the new tests fail.
- Not caught: a plain label without a colon ("Your responsibilities").

## 43. Phase 5 preparation
- Terraform: `staging_scoring_pipeline` and `prod_scoring_pipeline` variables (default `combined`)
  set `SCORING_PIPELINE` on each backend. `terraform validate` passes; not planned or applied.
- Prepared a local end-to-end run through the API routes on a throwaway database with the mock
  candidate and three mock postings (a fit, a partial fit, a mismatch): create, gap answer,
  rescore, forced score, refresh with a user-hidden item, debug view. Setup ran without model
  calls. Estimate with `gpt-5.4` for every generative task, as in production: about $0.60.
  The paid run is waiting for approval.

## 44. Phase 5: local end-to-end run
- Approved cap $1.00; spent $0.49. Three mock tailorings with `gpt-5.4` for every generative
  task, then gap answer, rescore, forced score, refresh with a user-hidden item and debug view.
  All ready, no scoring errors, flags kept, split model ids recorded. 30-38 s and about
  $0.12-0.15 per tailoring. Of the $0.49: writing $0.29, gap and partial questions $0.14,
  letter $0.05, Jev under $0.01.
- Found: with no saved pronouns, 31 of 32 blurbs and one letter called the candidate "he". The
  candidate block now says pronouns were not provided and to use they/them. This also affects
  the combined pipeline and the letter. Not yet re-checked with a real model.
- Found: a refresh rescored a forced item without force and removed its score. Fixed.

## 45. Default to Jev, and a choice per tailoring
- `scoring_pipeline` now defaults to `split`; Terraform staging and prod default to `split` too.
  Merging to `main` therefore turns it on in both. Merge after the local check.
- `tailorings.scoring_pipeline` (new column) holds a per-tailoring choice; null follows the
  setting. All four scoring paths read it. The new-tailoring page offers it with `?debug=1`.
- The debug tab shows cost and time: totals, and calls by kind and model from the call log.
- Tests that drive the combined path now say so. 956 passed; frontend lint and build passed.

## 46. Faster tailoring creation (both pipelines)
- Compared one tailoring per flow locally (`gpt-5.4-mini`). Scoring calls took 4.8 s with Jev
  and 6.1 s combined; after them, 16 unscored lines were embedded one at a time (4.9 s), and gap
  and partial questions were asked one at a time (13.3 s and 8.6 s).
- Job chunk embeddings now go in batches of up to 64 per request, falling back to one at a time
  if a batch fails.
- Gap and partial questions now run 4 at a time (`gap_question_concurrency`). A question turned
  away for the rate limit is asked again on its own afterwards.
- Chunk scoring still runs 8 at a time and a rate-limited requirement still shows as a scoring
  error: watch for that with `gpt-5.4`. Not yet timed with real calls.

## 47. Follow-ups from comparing the two flows with gpt-5.4
- Both flows cut a posting paragraph mid-way or dropped different header blocks: the bounds step
  quotes the first and last words, and the model's choice varies. Not caused by scoring.
- Every partial blurb in both flows named what the candidate was missing (8 of 8, 10 of 10),
  which a public view shows. The Jev writer is now told to say only what the candidate brings
  and not to open with "<name> brings". The combined prompt is unchanged: it is being retired,
  and changing it makes the offline gate stale until a paid re-recording. Not yet checked with
  real calls.
- Built chunk-based bounds behind `job_bounds_mode` (default `anchors`): split first, then the
  model picks the first and last chunk. Added `chunks:*` and `jev-chunk-edges` to the
  job_bounds probe. Not benchmarked yet (estimate $0.15).
- Torn company paragraphs: of 31, Jev scores 17; P(not scored) for those runs from 0.05 to 0.43.
  A cut at 0.3 would drop 4. The labels cannot judge this (they never score a company
  description), so it is a product choice. Not built.
- Tests no longer read model overrides from the developer's `backend/.env`.

## 48. Chunk bounds benchmarked and turned on
- First run: far fewer lines lost than anchors, but it cut pay that follows legal text on two
  pages and kept page title and logo lines. Not turned on.
- Revised two points of the prompt, re-ran the gpt-5.4 arm: exact 19/30 against 14, lost 46
  against 72 (all page header blocks), junk 5 against 6, all pay lines kept. Tuned on the same
  pages. About $0.19 of the $0.22 cap. `job_bounds_mode` now defaults to `chunks`.
- Linked logo images are no longer shown as posting content.
- Company paragraphs: decided to keep scoring them partial or strong where Jev does (they can
  be a real surface for showing shared values). Later idea, not for now: have Jev say whether a
  chunk is about values or technical requirements, and tell the writer.

## 49. Blurb openings and the strong threshold
- The opening rule added for the Jev writer made 13 of 15 blurbs start "At ...", often assuming
  the reader already knew the project. Removed, with no replacement: the legacy prompt opens
  with the name and introduces context without being told. The rule against naming gaps stays
  (0 of 10 partial blurbs named one, against 5 of 6 legacy).
- The writer prompt suggested "a foundation" twice and 9 of 10 partial blurbs used the word.
  Removed.
- Strong threshold lowered from 0.8 to 0.7. The four answers it had lowered in the latest run
  had probabilities 0.49, 0.58, 0.62 and 0.68, so 0.7 would have lowered them too.
- Not yet checked with real calls.
- Then set to 0.6: of the four, the 0.62 and 0.68 ones stay strong; 0.49 and 0.58 stay partial.
  On the 478 mock requirements: 85 strong match their label, 23 do not.

## 50. Newer generative models: plumbing and smoke test
- Plan in `model-comparison.md`. Registry entries can now set `reasoning_effort` and drop
  `temperature`; reasoning tokens are recorded. Entries for gpt-6.2-sol, gpt-6.1-terra and
  gpt-6-luna are in the local registry only; production is unchanged. Prices added to the cost
  catalog and dashboard queries.
- Smoke test (`evals/probes/model_smoke.py`), $0.028: the 13 configurations (with the two
  baselines) return valid JSON; the new models refuse `temperature` with reasoning on and refuse
  `max` effort. gpt-5.4 cited a company name as a source on its one try.

## 51. Model comparison: screen
- Built `evals/probes/model_comparison.py`: the app's own task functions, with the model swapped
  per registry entry; every request recorded; nothing written to the app's call log.
- Screen of 13 setups, $1.51 (estimate $2.53, cap $3.50): no failures or retries. New models match
  or beat 5.4 on the small sample at a third to two thirds of the cost; Luna costs a small
  fraction of mini but is slower.
- Final-round dry run for 8 setups: about $1.98. Waiting for approval.

## 52. Model comparison: final round
- 8 setups on 126 cases: $1.25 (cap $2.50), no failures.
- Recommended: gpt-6.1-terra at effort none for generative tasks, medium for job bounds;
  gpt-6-luna low as the local default. Not applied; waiting for a decision.
- Open before switching: smoke test the rarely run tasks; decide whether shorter letters are
  wanted; check deployment quotas.

## 53. Switched to Terra and Luna
- Smoke test of the four untested tasks (user input parse, resume polish, GitHub enrichment, PR
  extraction) on Terra none and Luna low: all returned valid output.
- `llm_models.json`: generative default `gpt-6.1-terra-none`, job bounds `gpt-6.1-terra-medium`.
  `llm_models.dev.json`: default `gpt-6-luna-low`. The 5.4 entries stay, for rollback.
- Before deploying: confirm the `gpt-6.1-terra` deployment exists on the Foundry resource that
  staging and production use. Deployment quota: Terra 250K tokens per minute (5.4 had 150K).

## 54. Terra run, relevance rule, LLM_MODEL cleanup
- First tailoring on Terra: 13.7 s and about $0.06, against 26-33 s and $0.16 with gpt-5.4.
  Scores 18 of 20 the same. Blurbs shorter and accurate, but several listed facts without
  connecting them to the requirement.
- Writer now told to say how the evidence bears on the requirement. Not yet checked with calls.
- Removed `LLM_MODEL` and `LLM_API_VERSION` from Azure Terraform, CI, the live eval and docs.
  The app still warns if either is set. AWS (inactive) left as it is.
- The weekly live eval uses the local registry default, now Luna: it must be deployed on the
  eval endpoint, and Luna has not been run against its pass mark.
