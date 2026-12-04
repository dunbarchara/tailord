"""job_bounds probe: where the real posting starts and ends on a scraped page.

A span task, so it does not fit the classification runner. Three approaches over the same
frozen markdown, scored on non-blank lines against each bounds label source:

    anchors    production's prompt and `apply_bounds` on a generative model
    jev-lines  Jev: one keep/drop question per non-blank line, one request per posting
    jev-edges  Jev: two questions per posting, "which line is first" and "which is last"
    chunks     production's chunk mode: split first, a generative model picks two chunk numbers
    jev-chunk-edges  Jev: "which chunk is first" and "which is last"

    uv run python -m evals.probes.job_bounds                    # dry run: estimate only
    uv run python -m evals.probes.job_bounds --max-spend 0.20   # paid run under a cap
    uv run python -m evals.probes.job_bounds summarize

jev-edges is limited to pages of up to 255 non-blank lines (Jev's options per question).
"""

import argparse
import hashlib
import json
import time
from pathlib import Path
from statistics import mean, median

from app.clients.jev_client import MAX_CHOICES, choice_question
from app.clients.llm_client import resolve_model
from app.core.llm_utils import LLMCallStats, llm_parse_with_retry
from app.prompts import job_bounds as prompt
from app.services.chunk_extractor import extract_chunks
from app.services.job_bounds_detector import (
    ChunkBounds,
    JobContentBounds,
    apply_bounds,
    chunk_bounds_messages,
    numbered_chunks,
)
from evals.runner import RESULTS_DIR, cost_usd, price_for
from evals.schema import item_id
from evals.stages import MARKDOWN_PATH, numbered
from evals.store import DATA_DIR, canonical, read_artifact, read_labels
from evals.tokens import count_tokens

SCORER = "jev-1.14.0"
# gpt-5.4 is what staging and production route job_bounds to.
ANCHOR_MODELS = ("gpt-5.4-mini", "gpt-5.4")
JEV_ARMS = ("jev-lines", "jev-edges", "jev-chunk-edges")
LABEL_SOURCES = ("silver_sonnet-5-5", "silver_opus-5-5", "agreed")
OUT_DIR = RESULTS_DIR / "job_bounds"

JEV_OVERHEAD_TOKENS = 325  # per question; measured on single-question requests
ANCHOR_OUTPUT_TOKENS = 80  # a guess, for the estimate only

RULES = """A real job posting includes the job title, company intro, responsibilities, \
requirements and qualifications, skills, benefits, compensation, and any culture or values \
sections that are part of the posting body. It excludes page navigation, site headers and \
breadcrumbs, application forms, EEO, ITAR and other legal compliance boilerplate, "ready to \
apply" and "powered by" footers, voluntary self-identification surveys, cookie banners and \
language selectors. The posting ends after all substantive content, including compensation \
and culture sections that come before the legal block."""

LINE_LABELS = {
    "keep": "The line is part of the job posting.",
    "drop": "The line is page furniture, a form, legal boilerplate or a footer.",
}


# ── Lines ─────────────────────────────────────────────────────────────────────


def content_lines(markdown: str) -> list[int]:
    """1-indexed numbers of the non-blank lines, the only ones that are scored."""
    return [n for n, line in enumerate(markdown.splitlines(), 1) if line.strip()]


def anchor_lines(markdown: str, bounds: JobContentBounds) -> set[int]:
    """The non-blank lines production would keep: those overlapping `apply_bounds`' core."""
    pre, core, _ = apply_bounds(markdown, bounds)
    first, last = len(pre), len(pre) + len(core)
    kept, offset = set(), 0
    for n, line in enumerate(markdown.splitlines(keepends=True), 1):
        text_end = offset + len(line.rstrip())
        if line.strip() and offset < last and text_end > first:
            kept.add(n)
        offset += len(line)
    return kept


def best_span(keep_probability: dict[int, float]) -> set[int]:
    """The contiguous run of scored lines with the largest total of (p_keep - 0.5), so one
    doubtful line inside the posting does not split it. Empty if no line favours keeping."""
    lines = sorted(keep_probability)
    best, best_total, start, total = (0, 0), 0.0, 0, 0.0
    for i, n in enumerate(lines):
        if total <= 0:
            start, total = i, 0.0
        total += keep_probability[n] - 0.5
        if total > best_total:
            best, best_total = (start, i + 1), total
    return set(lines[slice(*best)])


def chunk_span_lines(markdown: str, first: int | None, last: int | None) -> set[int]:
    """The non-blank lines from the first line of chunk `first` to the last of chunk `last`.
    Picking the first or the last chunk cuts nothing at that end, as in the app, so lines too
    short to be chunks there count as kept."""
    chunks = extract_chunks(markdown)
    start = chunks[first - 1].first_line if first and first > 1 else 1
    end = chunks[last - 1].last_line if last and last < len(chunks) else len(markdown.splitlines())
    return {n for n in content_lines(markdown) if start <= n <= end}


def kept_lines(arm: str, markdown: str, output: dict) -> set[int]:
    lines = content_lines(markdown)
    if arm.startswith("chunks:"):
        return chunk_span_lines(markdown, output["first_chunk"], output["last_chunk"])
    if arm == "jev-chunk-edges":
        return chunk_span_lines(markdown, output["first"], output["last"])
    if arm == "jev-lines":
        return best_span({int(n): p for n, p in output["keep_probability"].items()})
    if arm == "jev-edges":
        first, last = output["first"], output["last"]
        return {n for n in lines if first <= n <= last}
    return anchor_lines(markdown, JobContentBounds(**output))


def score(kept: set[int], truth: set[int]) -> dict:
    union = kept | truth
    return {
        "exact_start": bool(kept) and min(kept) == min(truth),
        "exact_end": bool(kept) and max(kept) == max(truth),
        "exact": kept == truth,
        "lost": len(truth - kept),  # real content cut: the costly error
        "junk": len(kept - truth),
        "iou": len(kept & truth) / len(union) if union else 1.0,
    }


# ── Requests ──────────────────────────────────────────────────────────────────


def jev_request(arm: str, markdown: str) -> tuple[str, dict]:
    if arm == "jev-chunk-edges":
        chunks = extract_chunks(markdown)
        if len(chunks) > MAX_CHOICES:
            raise ValueError(f"jev-chunk-edges takes at most {MAX_CHOICES} chunks")
        options = {str(n): None for n in range(1, len(chunks) + 1)}
        state = "A job posting web page, split into numbered chunks:\n" + numbered_chunks(chunks)
        return state, choice_question(
            f"Which chunk number is the first chunk of the job posting? {RULES}",
            options,
            question_id="first",
        ) | choice_question(
            f"Which chunk number is the last chunk of the job posting? {RULES}",
            options,
            question_id="last",
        )
    lines = content_lines(markdown)
    state = (
        f"A job posting web page converted to markdown, with line numbers:\n{numbered(markdown)}"
    )
    if arm == "jev-lines":
        questions = {}
        for n in lines:
            instructions = f"Is line {n} part of the job posting? {RULES}"
            questions |= choice_question(instructions, LINE_LABELS, question_id=f"line_{n}")
        return state, questions
    if len(lines) > MAX_CHOICES:
        raise ValueError(f"jev-edges takes at most {MAX_CHOICES} lines, got {len(lines)}")
    options = {str(n): None for n in lines}
    return state, choice_question(
        f"Which line number is the first line of the job posting? {RULES}",
        options,
        question_id="first",
    ) | choice_question(
        f"Which line number is the last line of the job posting? {RULES}",
        options,
        question_id="last",
    )


def anchor_messages(markdown: str) -> list[dict]:
    return [
        {"role": "system", "content": prompt.SYSTEM},
        {"role": "user", "content": prompt.USER_TEMPLATE.format(markdown=markdown)},
    ]


def arm_name(model: str) -> str:
    return model if model.startswith("jev-") else f"anchors:{model}"


def all_arms() -> list[str]:
    chunk_arms = [f"chunks:{m}" for m in ANCHOR_MODELS]
    return [arm_name(m) for m in ANCHOR_MODELS] + chunk_arms + list(JEV_ARMS)


def model_of(arm: str) -> str:
    return SCORER if arm in JEV_ARMS else arm.split(":", 1)[1]


def messages_for(arm: str, markdown: str) -> list[dict]:
    if arm.startswith("chunks:"):
        return chunk_bounds_messages(extract_chunks(markdown))
    return anchor_messages(markdown)


def estimate(arm: str, markdown: str) -> float:
    if arm in JEV_ARMS:
        # Conservative: how Jev bills several questions over one state is unconfirmed, so
        # assume the state and the overhead are charged once per question.
        state, questions = jev_request(arm, markdown)
        per_request = count_tokens(state) + JEV_OVERHEAD_TOKENS
        tokens_in = sum(per_request + count_tokens(json.dumps(q)) for q in questions.values())
        tokens_out = 0
    else:
        tokens_in = sum(count_tokens(m["content"]) for m in messages_for(arm, markdown)) + 10
        tokens_out = ANCHOR_OUTPUT_TOKENS
    cost = cost_usd(price_for(model_of(arm)), tokens_in, tokens_out)
    if cost is None:
        raise SystemExit(f"{model_of(arm)} has no pricing, so a spend cap cannot be enforced")
    return cost


def request_hash(arm: str, markdown: str) -> str:
    request = jev_request(arm, markdown) if arm in JEV_ARMS else messages_for(arm, markdown)
    return hashlib.sha256(canonical([model_of(arm), request]).encode()).hexdigest()[:12]


def call(arm: str, markdown: str) -> dict:
    """One paid call. Errors propagate: the run stops, and re-running resumes."""
    resolved = resolve_model(model_of(arm))
    started = time.perf_counter()
    if arm in JEV_ARMS:
        state, questions = jev_request(arm, markdown)
        response = resolved.client.system_one(resolved.model, state, questions)
        tokens_in, tokens_out = response.usage.input_tokens, response.usage.output_tokens
        if arm == "jev-lines":
            output = {
                "keep_probability": {
                    name.removeprefix("line_"): a.probabilities["keep"]
                    for name, a in response.answers.items()
                }
            }
        else:
            output = {k: int(response.answers[k].choice) for k in ("first", "last")}
    else:
        sink: list[LLMCallStats] = []
        parsed = llm_parse_with_retry(
            resolved.client,
            resolved.model,
            messages_for(arm, markdown),
            response_model=ChunkBounds if arm.startswith("chunks:") else JobContentBounds,
            temperature=prompt.TEMPERATURE,
            max_retries=1,
            prompt_name="eval_job_bounds",
            stats_sink=sink,
        )
        tokens_in = sum(c.input_tokens for c in sink)
        tokens_out = sum(c.output_tokens for c in sink)
        output = parsed.model_dump()
    return {
        "output": output,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "cost_usd": cost_usd(price_for(model_of(arm)), tokens_in, tokens_out),
        "latency_ms": int((time.perf_counter() - started) * 1000),
    }


# ── Run and report ────────────────────────────────────────────────────────────


def pages() -> dict[str, str]:
    return {p["id"]: p["markdown"] for p in read_artifact(MARKDOWN_PATH)[1]}


def out_path(arm: str) -> Path:
    return OUT_DIR / f"{arm.replace(':', '_')}.jsonl"


def load_records(arm: str, docs: dict[str, str]) -> dict[str, dict]:
    """Stored results whose request is unchanged, by page id."""
    path = out_path(arm)
    if not path.exists():
        return {}
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    return {
        r["id"]: r
        for r in records
        if r["id"] in docs and r["request_hash"] == request_hash(arm, docs[r["id"]])
    }


def run(arms: list[str], max_spend: float | None) -> None:
    docs = pages()
    units = []
    for arm in arms:
        done = load_records(arm, docs)
        todo = [page for page in docs if page not in done]
        print(
            f"{arm}: {len(todo)} calls, estimate ${sum(estimate(arm, docs[p]) for p in todo):.4f}"
        )
        units += [(arm, page) for page in todo]
    total = sum(estimate(arm, docs[page]) for arm, page in units)
    print(f"total estimate ${total:.4f}; assumes no prompt-cache discount")
    if max_spend is None:
        print(f"dry run, nothing called. Suggested cap: ${total * 1.5:.4f}")
        return
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    spent = 0.0
    for arm, page in units:
        # Sequential, so the cap can only be passed by one call costing more than estimated.
        if spent + estimate(arm, docs[page]) > max_spend:
            print(f"stopped at the cap; ${spent:.4f} spent. Re-run to resume.")
            return
        result = call(arm, docs[page])
        spent += result["cost_usd"]
        record = {"id": page, "arm": arm, "request_hash": request_hash(arm, docs[page]), **result}
        with out_path(arm).open("a", encoding="utf-8") as f:
            f.write(canonical(record) + "\n")
    print(f"done; ${spent:.4f} spent")


def truth_lines(source: str, docs: dict[str, str]) -> dict[str, set[int]]:
    labels = read_labels(DATA_DIR / "labels" / f"job_bounds.{source}.jsonl")
    return {
        r.item_id: {
            n for n in content_lines(docs[r.item_id]) if r.label["start"] <= n <= r.label["end"]
        }
        for r in labels
    }


def summary_row(name: str, scores: list[dict]) -> str:
    n = len(scores)
    return (
        f"| {name} | {sum(s['exact'] for s in scores)}/{n} "
        f"| {sum(s['exact_start'] for s in scores)}/{n} "
        f"| {sum(s['exact_end'] for s in scores)}/{n} "
        f"| {sum(s['lost'] for s in scores)} ({sum(s['lost'] > 0 for s in scores)} pages) "
        f"| {sum(s['junk'] for s in scores)} | {mean(s['iou'] for s in scores):.3f} |"
    )


def summarize() -> None:
    docs = pages()
    records = {arm: load_records(arm, docs) for arm in all_arms()}
    complete = {arm: r for arm, r in records.items() if len(r) == len(docs)}
    for arm, r in records.items():
        if r and arm not in complete:
            print(f"{arm}: INCOMPLETE ({len(r)}/{len(docs)}), left out")
    if not complete:
        raise SystemExit("no complete arm yet")
    for source in LABEL_SOURCES:
        truth = truth_lines(source, docs)
        print(f"\n## Against {source}\n")
        print(
            "| approach | exact | start | end | content lines lost | junk lines kept | mean IoU |"
        )
        print("|---|---|---|---|---|---|---|")
        fallback = [score(set(content_lines(docs[p])), truth[p]) for p in docs]
        print(summary_row("keep everything (fallback)", fallback))
        for arm, r in complete.items():
            scores = [score(kept_lines(arm, docs[p], r[p]["output"]), truth[p]) for p in docs]
            print(summary_row(arm, scores))
    print("\n| approach | cost | cost per 1k pages | median ms |\n|---|---|---|---|")
    for arm, r in complete.items():
        cost = sum(x["cost_usd"] for x in r.values())
        latency = median(x["latency_ms"] for x in r.values())
        print(f"| {arm} | ${cost:.4f} | ${cost / len(r) * 1000:.3f} | {latency:.0f} |")
    for arm, r in complete.items():
        agreed = truth_lines("agreed", docs)
        misses = []
        for p in docs:
            s = score(kept_lines(arm, docs[p], r[p]["output"]), agreed[p])
            if not s["exact"]:
                misses.append(f"{item_id(p)} (lost {s['lost']}, junk {s['junk']})")
        print(f"\n{arm} differs from agreed on {len(misses)}: {', '.join(misses)}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("command", nargs="?", choices=["run", "summarize"], default="run")
    ap.add_argument("--max-spend", type=float, help="USD cap; omit for a dry run")
    ap.add_argument("--arms", help=f"comma-separated; default: {','.join(all_arms())}")
    args = ap.parse_args()
    if args.command == "summarize":
        summarize()
        return
    arms = args.arms.split(",") if args.arms else all_arms()
    if unknown := set(arms) - set(all_arms()):
        raise SystemExit(f"unknown arm(s): {', '.join(sorted(unknown))}")
    run(arms, args.max_spend)


if __name__ == "__main__":
    main()
