# Plan: replace gpt-5.4 and gpt-5.4-mini

Status: **comparison done**, 2026-12-04. Results and a recommended routing in
`planning/results/model-comparison.md`; applied the same day: Terra in production (medium for job bounds), Luna as the
local default. Not yet deployed.

## Goal
Pick a replacement for each generative slot, including a reasoning effort:
- **`gpt-5.4`** (every generative task in staging and production)
- **`gpt-5.4-mini`** (the local development default)

Routing is per task, so the answer may differ by task. The follow-up question redesign is separate
and comes later: this compares the prompts as they are today.

## Candidates
Prices per 1M tokens (input / cached input / output), from the Foundry pricing page, Global, short
context. Luna's page shows two price columns; the higher is used until confirmed.

| Model | Price | Efforts to test | Slot |
|---|---|---|---|
| gpt-5.4 | $2.50 / $0.25 / $15 | as sent today (none given) | baseline |
| gpt-5.4-mini | $0.75 / $0.08 / $4.50 | as sent today | baseline |
| gpt-6.2-sol | $2 / $0.10 / $10 | low, medium | replace 5.4 |
| gpt-6.1-terra | $1 / $0.05 / $5 | none, low, medium, high, xhigh | replace 5.4 or mini |
| gpt-6-luna | $0.10 / $0.01 / $0.50 | low, medium, high, xhigh | replace mini |

Thirteen configurations. `max` was asked for on Terra and Luna, but the deployments refuse it
(supported: none, low, medium, high, xhigh). Terra at a high effort can replace 5.4 if it does at
least as well while costing less and running faster than Sol.

## Step 1: client support (done)
- A model entry in the registry can set `reasoning_effort` and whether `temperature` is sent. One
  deployment can have several entries (for example Terra low and Terra medium).
- Every LLM call site passes those settings through. A test checks none is missed.
- Record reasoning tokens (billed as output) and prices for the new models, including the dashboard
  cost queries.
- Check token counting copes with the new model names.
- We use JSON mode with Pydantic validation, no tool calling and no `max_tokens`, so `temperature`
  and `reasoning_effort` are the expected differences.

## Step 2: smoke test (done)
Results: all 13 configurations return valid JSON; reasoning models refuse `temperature`; `max` is
refused; `gpt-5.4`'s one reply cited a company name as a source (the app retries that). $0.028.
Rough cost of the comparison from this: screen about $2.50, final about $1 to $4.50.

What it checked:
One real structured call per configuration: is the effort accepted, is `temperature` accepted, does
JSON mode work, how many reasoning tokens are used. Also confirm each deployment's
tokens-per-minute quota in Foundry: a small quota would show up as slowness or failures.

## Step 3: build the comparison (free)
One probe with a dry run, a spend cap, resumable results and one report. Every configuration gets
identical inputs.

| Task | Inputs | How judged |
|---|---|---|
| Requirement writing | Frozen mock requirements with Jev's stored score, mix of strong, partial, gap | Checks in code (valid first time, sources, gap mentions in blurbs, pronouns, length) and a blind read |
| Gap and partial questions | The same requirements with one fixed explanation for all | Valid, length, repetition, blind read |
| Job bounds | 30 mock pages with labels | Exact pages, lines lost, junk kept |
| Job extraction | Mock postings, whose title, company and location are known | Field accuracy; requirements read by hand |
| Letter | Mock postings with fixed ranked matches | Valid, grounded in the evidence, blind read |
| Profile extraction | The mock profile rendered as resume text | Roles and bullets recovered or invented |

The rarely run tasks (identity, GitHub enrichment, PR extraction, user input parsing, resume
polish) get a smoke test of valid output on the finalists, not a quality comparison.

Not reusable: the writer prompt and threshold changed, so 5.4 and mini answer again. Only the
`gpt-5.4` job bounds results are still valid. The legacy combined scorer is not compared.

## Step 4: screen, then decide (paid, each approved from a dry run)
- **Screen:** all thirteen configurations on a small set (about 20 writing, 10 questions, 10 bounds
  pages, 10 extractions, 3 letters). Rough estimate $2.50.
- **Final:** the two or three best per slot on the full set (about 40 writing, 20 questions, 30
  pages, 30 extractions, 5 letters). Rough estimate $1 to $4.50.
These are rough; reasoning tokens could raise them. The dry run gives the figure to approve.

## Decision rule, fixed before any result
For each task and slot:
1. Fails no more often than the model it replaces.
2. No worse on that task's measured checks.
3. Blind read at least as good.
4. Among those that pass: lowest cost, then lowest latency. For the mini slot, cost must not
   exceed mini's.
If none passes, keep the current model for that task and say so.

## What you get
`planning/results/model-comparison.md`: one summary table (configuration against task quality,
failures, median and slow-case latency, cost per tailoring), a recommended routing table, and
side-by-side samples of the same requirement from each configuration.

## Limits
- One mock candidate and mock postings. Check the chosen routing on a real tailoring before
  production.
- The blind read is one language model's judgment, and the reviewer (Claude) is not neutral about
  model quality in general. None of the candidates is a Claude model.
- Cache write charges are not counted in our cost figures.
- The offline CI gate replays a `gpt-5.4-mini` recording of the legacy scorer and is unaffected.

## After choosing
Change the registry files, run one tailoring locally, deploy to staging, check, then production.
Rollback is the registry entry. Keep the 5.4 entries until the new routing has held in production.
