"""Which model should do each generative task: the same inputs to every setup, side by side.

Each case is run through the app's own function for the task (prompt, retries and validation
included), with the model swapped for one registry entry. Plan and decision rule:
planning/model-comparison.md.

    uv run python -m evals.probes.model_comparison                      # dry run, screen set
    uv run python -m evals.probes.model_comparison --max-spend 3.50     # paid run under a cap
    uv run python -m evals.probes.model_comparison --stage final --entries a,b,c
    uv run python -m evals.probes.model_comparison report [--write]
    uv run python -m evals.probes.model_comparison review               # blind reading file

The final set contains the screen set, so screen answers are reused. A case's saved answer is
dropped when what is sent for it changes. Results: evals/results/model_comparison/.
Calls are not written to the app's call log.
"""

import argparse
import contextlib
import contextvars
import functools
import hashlib
import json
import random
import re
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from statistics import mean, median
from types import SimpleNamespace

from app.clients.llm_client import resolve_model
from app.core.llm_pricing import compute_cost_usd
from app.core.llm_utils import llm_parse_with_retry
from app.prompts import gap_analysis, job_extraction, requirement_writing, tailoring
from app.prompts import job_bounds as bounds_prompt
from app.services import (
    gap_analyzer,
    job_extractor,
    letter_generator,
    profile_extractor,
    requirement_writer,
)
from app.services.chunk_extractor import extract_chunks
from app.services.job_bounds_detector import ChunkBounds, _check_range, chunk_bounds_messages
from app.services.profile_formatter import format_sourced_profile
from app.services.requirement_rules import apply_confidence_bias
from evals.probes import job_bounds as bounds_probe
from evals.probes import model_smoke, pipelines
from evals.retrieval import DEFAULT_PROFILE, RETRIEVAL_PATH, load_profile
from evals.runner import RESULTS_DIR, TRANSIENT_ERRORS, cost_usd, price_for
from evals.store import DATA_DIR, canonical, read_artifact

OUT_DIR = RESULTS_DIR / "model_comparison"
RESULTS = OUT_DIR / "results.jsonl"
REPORT_PATH = Path(__file__).resolve().parents[3] / "planning" / "results" / "model-comparison.md"
TASKS = ("writing", "questions", "bounds", "extraction", "letter", "profile")
COUNTS = {
    "screen": {
        "writing": 20,
        "questions": 10,
        "bounds": 10,
        "extraction": 10,
        "letter": 3,
        "profile": 1,
    },
    "final": {
        "writing": 40,
        "questions": 20,
        "bounds": 30,
        "extraction": 30,
        "letter": 5,
        "profile": 1,
    },
}
# For estimates only: input tokens, visible output tokens, and how much more a task is likely to
# reason than the single writing call each setup made in the smoke test.
SHAPE = {
    "writing": (1200, 150, 1),
    "questions": (1750, 95, 1),
    "bounds": (2000, 20, 1),
    "extraction": (1900, 480, 3),
    "letter": (3950, 650, 4),
    "profile": (5000, 1800, 3),
}
# What one tailoring in the split pipeline calls, for a cost per tailoring.
PER_TAILORING = {"writing": 15, "questions": 8, "bounds": 1, "extraction": 1, "letter": 1}
CANDIDATE, PRONOUNS = "Alex Chen", "they/them"
SEED = 21


@dataclass
class Case:
    task: str
    id: str
    inputs: dict = field(default_factory=dict)

    def key(self) -> str:
        """Identity of what is sent, so a changed input or prompt is run again."""
        prompts = {
            "writing": requirement_writing.SYSTEM,
            "questions": gap_analysis.SYSTEM + gap_analysis.PARTIAL_SYSTEM,
            "bounds": bounds_prompt.CHUNK_SYSTEM,
            "extraction": job_extraction.SYSTEM,
            "letter": tailoring.SYSTEM,
            "profile": "",
        }
        payload = {"id": self.id, "inputs": self.inputs, "prompt": prompts[self.task]}
        return hashlib.sha256(canonical(payload).encode()).hexdigest()[:12]


# ── Cases ─────────────────────────────────────────────────────────────────────


def posting_meta(page_id: str) -> dict:
    raw = (DATA_DIR / "postings" / "src" / f"{page_id}.md").read_text(encoding="utf-8")
    front = raw.split("---", 2)[1]
    return dict(line.split(": ", 1) for line in front.strip().splitlines() if ": " in line)


def scored_items() -> list[dict]:
    """Mock requirements with the score and type the split pipeline gave them in the pipelines
    comparison, and its explanation: the fixed input every setup writes from."""
    records = pipelines.load_records(pipelines.OUT_DIR / "split-pre-bias.jsonl")
    rows = {r["id"]: r for r in read_artifact(RETRIEVAL_PATH)[1]}
    kept = {i: rec for (arm, i), rec in records.items() if not rec.get("error")}
    items = {item.id: item for item in pipelines.build_items([rows[i] for i in sorted(kept)])}
    out = []
    for i, rec in sorted(kept.items()):
        answer = rec["classification"]["answers"]["match_score"]
        score = rec["output"]["score"]
        if score == 2:
            score = apply_confidence_bias(score, answer.get("probabilities") or {})
        out.append(
            {
                "id": i,
                "row": rows[i],
                "claims": items[i].claims,
                "score": score,
                "type": rec["output"]["semantic_type"],
                "rationale": rec["output"]["rationale"],
            }
        )
    return out


def _mix(items: list[dict], total: int, shares: dict[int, float]) -> list[dict]:
    """`total` items in fixed proportions of scores; a smaller total is a prefix of a larger."""
    rng = random.Random(SEED)
    pools = {}
    for score in shares:
        pool = [i for i in items if i["score"] == score]
        rng.shuffle(pool)
        pools[score] = pool
    return [i for score, share in shares.items() for i in pools[score][: round(total * share)]]


def build_cases(stage: str) -> list[Case]:
    counts = COUNTS[stage]
    items = scored_items()
    _, sourced = load_profile(DEFAULT_PROFILE)
    cases: list[Case] = []

    for item in _mix(items, counts["writing"], {2: 0.35, 1: 0.4, 0: 0.25}):
        row = item["row"]
        sources = sorted({c.source_type for c in item["claims"]} | {"resume"})
        cases.append(
            Case(
                "writing",
                item["id"],
                {
                    "candidate_header": row["candidate_header"],
                    "job_requirement": row["job_requirement"],
                    "labeled_context": pipelines._build_grouped_context(
                        item["claims"], label_all=True
                    ),
                    "semantic_type": item["type"],
                    "score": item["score"],
                    "available_sources": sources,
                },
            )
        )

    # As the app sends it. The computed years depend on today's date, so these cases are run
    # again if they change.
    profile_text = format_sourced_profile(sourced, candidate_name=CANDIDATE, pronouns=PRONOUNS)
    for item in _mix(items, counts["questions"], {0: 0.4, 1: 0.6}):
        meta = posting_meta(item["row"]["chunk_id"].split(":")[0])
        cases.append(
            Case(
                "questions",
                item["id"],
                {
                    "mode": "gap" if item["score"] == 0 else "partial",
                    "requirement": item["row"]["content"],
                    "match_rationale": item["rationale"],
                    "formatted_profile": profile_text,
                    "job_context": f"Role: {meta['title']}\nCompany: {meta['company']}",
                },
            )
        )

    pages = bounds_probe.pages()
    order = sorted(pages)
    random.Random(SEED).shuffle(order)
    for page in order[: counts["bounds"]]:
        cases.append(Case("bounds", page, {"markdown": pages[page]}))
    for page in order[: counts["extraction"]]:
        cases.append(Case("extraction", page, {"markdown": pages[page]}))

    by_page: dict[str, list[dict]] = {}
    for item in items:
        if item["score"] >= 1:
            by_page.setdefault(item["row"]["chunk_id"].split(":")[0], []).append(item)
    for page in sorted(by_page, key=lambda p: (-len(by_page[p]), p))[: counts["letter"]]:
        meta = posting_meta(page)
        ranked = [
            {
                "requirement": i["row"]["content"],
                "score": i["score"],
                "rationale": i["rationale"],
                "advocacy_blurb": "",
                "experience_sources": ["resume"],
                "is_preferred": False,
            }
            for i in sorted(by_page[page], key=lambda i: -i["score"])
        ]
        job = {"title": meta["title"], "company": meta["company"]}
        cases.append(Case("letter", page, {"job": job, "ranked": ranked}))

    cases.append(Case("profile", DEFAULT_PROFILE, {"text": resume_text(sourced["resume"])}))
    return cases


def resume_text(resume: dict) -> str:
    """The mock profile written out as the text of a resume."""
    lines = [CANDIDATE, resume["title"], resume["location"], "", "SUMMARY", resume["summary"], ""]
    lines.append("EXPERIENCE")
    for job in resume["work_experience"]:
        lines.append(f"{job['title']} — {job['company']}, {job['location']} ({job['duration']})")
        lines += [f"- {b}" for b in job["bullets"]]
        lines.append("")
    lines.append("SKILLS")
    for group, values in resume["skills"].items():
        lines.append(f"{group}: {', '.join(values)}")
    lines += ["", "EDUCATION"]
    for school in resume["education"]:
        lines.append(", ".join(str(v) for v in school.values() if v))
    return "\n".join(lines)


# ── Running one case with one setup ──────────────────────────────────────────

_CURRENT: contextvars.ContextVar = contextvars.ContextVar("model_comparison")


def _recording_client(client, requests: list):
    def create(**kwargs):
        started = time.perf_counter()
        response = client.chat.completions.create(**kwargs)
        usage = response.usage
        out = getattr(usage, "completion_tokens_details", None)
        cached = getattr(usage, "prompt_tokens_details", None)
        requests.append(
            {
                "in": usage.prompt_tokens,
                "out": usage.completion_tokens,
                "reasoning": getattr(out, "reasoning_tokens", 0) or 0,
                "cached": getattr(cached, "cached_tokens", 0) or 0,
                "ms": int((time.perf_counter() - started) * 1000),
            }
        )
        return response

    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


def _resolve_current(task=None):
    entry, requests = _CURRENT.get()
    llm = resolve_model(entry)
    return SimpleNamespace(client=_recording_client(llm.client, requests), model=llm.model)


@contextlib.contextmanager
def routed_to_current():
    """Point the app's task functions at the setup under test, and keep the benchmark's calls
    out of the app's call log."""
    import app.core.llm_call_logger as call_logger

    modules = (requirement_writer, gap_analyzer, letter_generator, job_extractor, profile_extractor)
    saved = [(m, m.resolve_llm) for m in modules]
    saved_log = call_logger.log_llm_call
    for module in modules:
        module.resolve_llm = _resolve_current
    call_logger.log_llm_call = lambda **kwargs: None
    try:
        yield
    finally:
        for module, original in saved:
            module.resolve_llm = original
        call_logger.log_llm_call = saved_log


def perform(case: Case) -> dict:
    """Call the app's function for the task and return what it produced."""
    x = case.inputs
    if case.task == "writing":
        return requirement_writer.write_requirement(**x).model_dump()
    if case.task == "questions":
        return gap_analyzer._generate_question(**x).model_dump()
    if case.task == "bounds":
        chunks = extract_chunks(x["markdown"])
        llm = _resolve_current()
        return llm_parse_with_retry(
            llm.client,
            llm.model,
            chunk_bounds_messages(chunks),
            response_model=ChunkBounds,
            temperature=bounds_prompt.TEMPERATURE,
            validate_fn=_check_range(len(chunks)),
            max_retries=1,
            prompt_name=bounds_prompt.CHUNK_PROMPT_NAME,
        ).model_dump()
    if case.task == "extraction":
        return job_extractor.extract_job(x["markdown"])
    if case.task == "letter":
        _, sourced = load_profile(DEFAULT_PROFILE)
        _, content = letter_generator.generate_letter(
            sourced, x["job"], CANDIDATE, ranked_matches=x["ranked"], pronouns=PRONOUNS
        )
        return content
    return profile_extractor.extract_profile(x["text"])


# ── Checks that need no judge ─────────────────────────────────────────────────

_GAP_MENTION = re.compile(
    r"(even though|even if|\bthough\b|does not|doesn't|not explicitly|not directly|not shown|stops short)",
    re.I,
)
_GENDERED = re.compile(r"\b(he|him|his|she|her|hers)\b", re.I)


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9+]+", text.lower()))


def checks(case: Case, output: dict) -> dict:
    if case.task == "writing":
        blurb = output.get("advocacy_blurb") or ""
        return {
            "blurb_names_a_gap": bool(_GAP_MENTION.search(blurb)),
            "gendered": bool(_GENDERED.search(blurb)),
            "has_blurb": bool(blurb),
            "foundation": "foundation" in blurb.lower(),
            "chars": len(blurb),
        }
    if case.task == "questions":
        q = output["question_for_candidate"]
        return {
            "words": len(q.split()),
            "starts_for": q.startswith("For "),
            "gendered": bool(_GENDERED.search(q)),
        }
    if case.task == "bounds":
        truth = bounds_probe.truth_lines(
            "agreed", {case.id: case.inputs["markdown"]} | bounds_probe.pages()
        )
        kept = bounds_probe.chunk_span_lines(
            case.inputs["markdown"], output["first_chunk"], output["last_chunk"]
        )
        scored = bounds_probe.score(kept, truth[case.id])
        return {k: scored[k] for k in ("exact", "lost", "junk")}
    if case.task == "extraction":
        meta = posting_meta(case.id)
        title, company = output.get("title") or "", output.get("company") or ""
        requirements = output.get("requirements") or {}
        return {
            "title_right": _words(meta["title"]) <= _words(title),
            "company_right": meta["company"].lower() in company.lower(),
            "requirements": sum(len(v) for v in requirements.values() if isinstance(v, list)),
        }
    if case.task == "letter":
        text = canonical(output)
        return {
            "statements": len(output.get("advocacy_statements") or []),
            "gendered": bool(_GENDERED.search(text)),
            "chars": len(text),
        }
    _, sourced = load_profile(DEFAULT_PROFILE)
    resume = output.get("resume", output)
    jobs = resume.get("work_experience") or []
    found = [_words(b) for job in jobs for b in (job.get("bullets") or [])]
    wanted = [_words(b) for job in sourced["resume"]["work_experience"] for b in job["bullets"]]
    kept = sum(any(len(w & f) >= 0.8 * len(w) for f in found) for w in wanted)
    return {
        "roles": len(jobs),
        "roles_expected": len(sourced["resume"]["work_experience"]),
        "bullets_kept": kept,
        "bullets_expected": len(wanted),
        "bullets_extra": max(len(found) - kept, 0),
    }


def run_one(entry: str, case: Case) -> dict:
    requests: list[dict] = []
    token = _CURRENT.set((entry, requests))
    record = {"entry": entry, "task": case.task, "case": case.id, "key": case.key()}
    started = time.perf_counter()
    try:
        output = perform(case)
        record["output"] = output
        record["checks"] = checks(case, output)
    except Exception as exc:  # a failed case is a measured outcome
        record["error"] = type(exc).__name__
        record["detail"] = str(exc)[:300]
    finally:
        _CURRENT.reset(token)
    record["ms"] = int((time.perf_counter() - started) * 1000)
    record["requests"] = requests
    model = resolve_model(entry).model
    record["cost_usd"] = sum(
        compute_cost_usd(
            model=model, input_tokens=r["in"], cached_tokens=r["cached"], output_tokens=r["out"]
        )
        or 0.0
        for r in requests
    )
    return record


# ── Running ───────────────────────────────────────────────────────────────────


def load_records(path: Path = RESULTS) -> dict[tuple[str, str], dict]:
    """The last record per (entry, case key). Rate limits and the like count as not done."""
    records: dict[tuple[str, str], dict] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                records[(r["entry"], r["key"])] = r
    return {k: r for k, r in records.items() if r.get("error") not in TRANSIENT_ERRORS}


@functools.cache
def smoke_reasoning() -> dict[str, int]:
    out = {}
    if model_smoke.OUT.exists():
        for line in model_smoke.OUT.read_text().splitlines():
            r = json.loads(line)
            out[r["entry"]] = r.get("reasoning_tokens") or 0
    return out


def estimate(entry: str, task: str) -> float:
    tokens_in, visible, factor = SHAPE[task]
    return cost_usd(price_for(entry), tokens_in, visible + smoke_reasoning().get(entry, 0) * factor)


def run(stage: str, entries: list[str], max_spend: float | None, concurrency: int) -> None:
    cases = build_cases(stage)
    done = load_records()
    # Interleaved by case, so a stopped run still compares the setups on the same cases.
    todo = [(e, c) for c in cases for e in entries if (e, c.key()) not in done]
    units = [(e, c, estimate(e, c.task)) for e, c in todo]
    print(f"{stage}: {len(cases)} cases x {len(entries)} setups; {len(units)} to run")
    per_entry = Counter()
    for e, _, cost in units:
        per_entry[e] += cost
    for e in entries:
        print(f"  {e:24s} ${per_entry[e]:.3f}")
    total = sum(u[2] for u in units)
    print(f"total estimate ${total:.2f}")
    if max_spend is None:
        print("dry run, nothing called")
        return
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    lock = threading.Lock()

    def save(record: dict) -> None:
        with lock, RESULTS.open("a", encoding="utf-8") as f:
            f.write(canonical(record) + "\n")

    with routed_to_current():
        outcome = pipelines.execute(units, run_one, save, max_spend, concurrency)
    print(f"done {outcome['done']} of {len(units)}; ${outcome['spent']:.4f} spent")
    if outcome["stopped_at_cap"]:
        print("stopped at the cap")


# ── Report ────────────────────────────────────────────────────────────────────


def _p90(values: list[int]) -> int:
    values = sorted(values)
    return values[min(len(values) - 1, int(0.9 * len(values)))]


def summarize(records: list[dict], entries: list[str], keys: set[str] | None = None) -> str:
    rows = [r for r in records if r["entry"] in entries and (keys is None or r["key"] in keys)]
    by = {
        (e, t): [r for r in rows if r["entry"] == e and r["task"] == t]
        for e in entries
        for t in TASKS
    }
    lines: list[str] = []

    def table(header: list[str], body: list[list]) -> None:
        lines.append("| " + " | ".join(header) + " |")
        lines.append("|" + "|".join("---" for _ in header) + "|")
        lines.extend("| " + " | ".join(str(c) for c in row) + " |" for row in body)
        lines.append("")

    def ok(e, t):
        return [r for r in by[(e, t)] if "error" not in r]

    def count(e, t, name):
        return sum(bool(r["checks"][name]) for r in ok(e, t))

    def extra_requests(e, t):
        base = 2 if t == "profile" else 1
        return sum(max(len(r["requests"]) - base, 0) for r in by[(e, t)])

    lines.append("## At a glance")
    body = []
    for e in entries:
        cases = [r for t in TASKS for r in by[(e, t)]]
        per_tailoring = sum(
            n * mean(r["cost_usd"] for r in by[(e, t)])
            for t, n in PER_TAILORING.items()
            if by[(e, t)]
        )
        writing = ok(e, "writing")
        questions = ok(e, "questions")
        bounds = ok(e, "bounds")
        extraction = ok(e, "extraction")
        profile = ok(e, "profile")
        body.append(
            [
                e,
                f"{sum('error' in r for r in cases)}/{len(cases)}",
                sum(extra_requests(e, t) for t in TASKS),
                f"{count(e, 'writing', 'blurb_names_a_gap')}/{len(writing)}",
                f"{count(e, 'bounds', 'exact')}/{len(bounds)}, {sum(r['checks']['lost'] for r in bounds)} lost",
                f"{sum(r['checks']['title_right'] and r['checks']['company_right'] for r in extraction)}/{len(extraction)}",
                f"{profile[0]['checks']['bullets_kept']}/{profile[0]['checks']['bullets_expected']}"
                if profile
                else "-",
                f"{median(r['ms'] for r in writing) / 1000:.1f}s" if writing else "-",
                f"{median(r['ms'] for r in questions) / 1000:.1f}s" if questions else "-",
                f"${per_tailoring:.3f}",
            ]
        )
    table(
        [
            "setup",
            "failed",
            "retries",
            "blurbs naming a gap",
            "bounds exact",
            "title+company",
            "resume bullets",
            "writing median",
            "question median",
            "cost per tailoring",
        ],
        body,
    )

    lines.append("## Speed and cost by task (median / slowest tenth, seconds; mean cost per case)")
    body = []
    for e in entries:
        row = [e]
        for t in TASKS:
            group = by[(e, t)]
            if not group:
                row.append("-")
                continue
            ms = [r["ms"] for r in group]
            row.append(
                f"{median(ms) / 1000:.1f} / {_p90(ms) / 1000:.1f}; ${mean(r['cost_usd'] for r in group):.5f}"
            )
        body.append(row)
    table(["setup", *TASKS], body)

    lines.append("## Other checks")
    body = []
    for e in entries:
        writing, questions, letters = ok(e, "writing"), ok(e, "questions"), ok(e, "letter")
        reasoning = [q["reasoning"] for t in TASKS for r in by[(e, t)] for q in r["requests"]]
        body.append(
            [
                e,
                count(e, "writing", "gendered")
                + count(e, "questions", "gendered")
                + count(e, "letter", "gendered"),
                count(e, "writing", "foundation"),
                f"{mean([r['checks']['chars'] for r in writing if r['checks']['has_blurb']] or [0]):.0f}",
                f"{mean([r['checks']['words'] for r in questions] or [0]):.0f}",
                f"{count(e, 'questions', 'starts_for')}/{len(questions)}",
                f"{mean([r['checks']['statements'] for r in letters] or [0]):.1f}",
                f"{mean(reasoning or [0]):.0f}",
            ]
        )
    table(
        [
            "setup",
            "gendered pronouns",
            "'foundation'",
            "blurb chars",
            "question words",
            "questions opening 'For '",
            "letter statements",
            "mean reasoning tokens",
        ],
        body,
    )

    errors = Counter(
        (r["entry"], r["task"], r["error"], r.get("detail", "")[:120]) for r in rows if "error" in r
    )
    if errors:
        lines.append("## Failures")
        table(
            ["setup", "task", "error", "detail", "n"],
            [
                [e, t, err, detail.replace("\n", " ").replace("|", "/"), n]
                for (e, t, err, detail), n in sorted(errors.items())
            ],
        )
    return "\n".join(lines)


def current(stage: str) -> tuple[list[dict], set[str]]:
    keys = {c.key() for c in build_cases(stage)}
    records = [r for r in load_records().values() if r["key"] in keys]
    return records, keys


def report(stage: str, entries: list[str], write: bool) -> None:
    records, keys = current(stage)
    text = summarize(records, entries, keys)
    spent = sum(r["cost_usd"] for r in load_records().values())
    print(text)
    print(f"saved answers cost ${spent:.2f}")
    if write:
        REPORT_PATH.write_text(
            f"# Model comparison ({stage} set)\n\nPlan and decision rule: `planning/model-comparison.md`."
            f"\n\n{text}\n",
            encoding="utf-8",
        )
        print(f"wrote {REPORT_PATH}")


def review(stage: str, entries: list[str], task: str, size: int) -> None:
    """Every setup's text for the same cases, setups hidden behind shuffled letters."""
    records, _ = current(stage)
    cases = [c for c in build_cases(stage) if c.task == task]
    rng = random.Random(SEED)
    if task == "writing":
        cases = [c for c in cases if c.inputs["score"] >= 1]
    picked = rng.sample(cases, min(size, len(cases)))
    found = {(r["entry"], r["key"]): r for r in records}
    parts, key = [], {}
    for n, case in enumerate(picked, 1):
        order = list(entries)
        rng.shuffle(order)
        x = case.inputs
        if task == "writing":
            head = f"{x['job_requirement']}\nscore {x['score']}\n{x['labeled_context']}"
        else:
            head = f"[{x['mode']}] {x['requirement']}\nwhy: {x['match_rationale']}"
        parts.append(f"## {n}\n{head}\n")
        for letter, entry in zip("ABCDEFGHIJKLMNOP", order):
            key[f"{n}{letter}"] = entry
            r = found.get((entry, case.key()))
            if not r or "error" in r:
                parts.append(f"{letter}: (failed)")
            elif task == "writing":
                parts.append(f"{letter}: {r['output'].get('advocacy_blurb')}")
            else:
                parts.append(f"{letter}: {r['output']['question_for_candidate']}")
        parts.append("")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / f"review-{task}.md").write_text("\n".join(parts), encoding="utf-8")
    (OUT_DIR / f"review-{task}-key.json").write_text(json.dumps(key, indent=1), encoding="utf-8")
    print(f"wrote {len(picked)} cases to {OUT_DIR / f'review-{task}.md'}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("command", nargs="?", choices=["run", "report", "review"], default="run")
    ap.add_argument("--stage", choices=["screen", "final"], default="screen")
    ap.add_argument("--entries", help="comma-separated registry entries; default: all")
    ap.add_argument("--max-spend", type=float, help="USD cap; omit for a dry run")
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--write", action="store_true", help="report: save to planning/results")
    ap.add_argument("--task", choices=["writing", "questions"], default="writing")
    ap.add_argument("--size", type=int, default=6)
    args = ap.parse_args()
    entries = args.entries.split(",") if args.entries else model_smoke.entries()
    if args.command == "report":
        report(args.stage, entries, args.write)
    elif args.command == "review":
        review(args.stage, entries, args.task, args.size)
    else:
        run(args.stage, entries, args.max_spend, args.concurrency)


if __name__ == "__main__":
    main()
