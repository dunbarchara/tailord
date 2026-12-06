"""Pipelines probe: the app's `combined` and `split` scoring, side by side, on frozen postings.

Each requirement goes through `chunk_matcher.score_with_claims` once per pipeline, exactly as a
first scoring does in the app (rules and flags included), with `gpt-5.4` for the generative
tasks as in production. The retrieved claims are rebuilt from the frozen retrieval artifact and
checked against it, so both arms read the context the earlier benchmarks used.

    uv run python -m evals.probes.pipelines                       # dry run: estimate only
    uv run python -m evals.probes.pipelines --max-spend 2.00      # paid run under a cap
    uv run python -m evals.probes.pipelines report [--write]      # tables; --write saves them
    uv run python -m evals.probes.pipelines review                # blind writing review file

`--items sample` (default) takes every requirement of the types the rules act on plus a
random share of the rest; `--items full` takes all 478. Results are kept per arm and per version of
that arm's prompts, models and rules, so changing one starts a fresh set for that arm only.
Local only: the model overrides need ENVIRONMENT=local.
"""

import argparse
import hashlib
import json
import os
import random
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterable
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path
from statistics import mean, median

from app.clients.llm_client import reset_llm_caches
from app.clients.llm_registry import resolve_spec
from app.config import settings
from app.core.llm_tasks import TaskName
from app.prompts import chunk_matching, requirement_classification, requirement_writing
from app.services.chunk_matcher import (
    _build_grouped_context,
    resolve_chunk_flags,
    score_with_claims,
)
from app.services.requirement_rules import (
    NEVER_SCORED_TYPES,
    PARTIAL_MAX_GAP_PROBABILITY,
    RULES_VERSION,
    SEMANTIC_TYPE_RULES,
    STRONG_MIN_PROBABILITY,
)
from app.services.requirement_scorer import ScoringStats, build_questions
from evals.probes.job_bounds import JEV_OVERHEAD_TOKENS
from evals.retrieval import (
    DEFAULT_PROFILE,
    RETRIEVAL_PATH,
    load_cache,
    load_profile,
    profile_claims,
    retrieve,
    sha,
)
from evals.runner import RESULTS_DIR, TRANSIENT_ERRORS, cost_usd, price_for
from evals.store import canonical, read_artifact, read_labels
from evals.tokens import count_tokens

ARMS = ("combined", "split")
GENERATIVE_MODEL = "gpt-5.4"
JEV_MODEL = "jev-1.14.0"
ROUTES = {  # the registry overrides that make the generative tasks run on GENERATIVE_MODEL
    "LLM_TASK_CHUNK_MATCHING": GENERATIVE_MODEL,
    "LLM_TASK_REQUIREMENT_WRITING": GENERATIVE_MODEL,
}
SAMPLE_SIZE = 200
SAMPLE_SEED = 11
REVIEW_SIZE = 40
REVIEW_SEED = 3
DEFAULT_CONCURRENCY = 4
# Output tokens per call, for the estimate only: replaced by what an earlier run measured.
OUTPUT_TOKENS = {"combined": 220, "writing": 140}
CAP_PADDING = 1.5  # suggested cap = estimate x this (retries, estimation error)
OUT_DIR = RESULTS_DIR / "pipelines"
REPORT_PATH = Path(__file__).resolve().parents[3] / "planning" / "results" / "pipelines.md"
CORE_TYPES = ("job_requirement", "role_description")


# ── Items ─────────────────────────────────────────────────────────────────────


@dataclass
class Item:
    id: str
    row: dict  # the frozen retrieval row
    claims: list  # the claims retrieved for it, in the app's order


def build_items(
    rows: Iterable[dict], profile_id: str = DEFAULT_PROFILE, model: str | None = None
) -> list[Item]:
    """Rebuild each row's retrieved claims, and refuse to go on if the rebuilt context is not
    the frozen one: the arms must see what the benchmarks saw."""
    model = model or settings.embedding_model
    _, sourced = load_profile(profile_id)
    claims = profile_claims(sourced)
    cache = load_cache()
    try:
        claim_vecs = [cache[(model, sha(c.content))] for c in claims]
        items = []
        for row in rows:
            top = retrieve(cache[(model, sha(row["content"]))], claims, claim_vecs)
            items.append(Item(row["id"], row, [t[0] for t in top]))
    except KeyError as exc:
        raise SystemExit(
            "the embedding cache lacks a vector this run needs; run `python -m evals.retrieval`"
        ) from exc
    for item in items:
        if _build_grouped_context(item.claims) != item.row["grouped_context"]:
            raise SystemExit(f"{item.id}: rebuilt context differs from the frozen retrieval")
    return items


def select(
    rows: list[dict], types: dict[str, str], kind: str, limit: int | None = None
) -> list[dict]:
    """The rows this run covers. `types` maps a chunk id to its adjudicated semantic type."""
    rows = sorted(rows, key=lambda r: r["id"])
    if kind == "sample":
        rule_types = [r for r in rows if types.get(r["chunk_id"]) not in CORE_TYPES]
        core = [r for r in rows if types.get(r["chunk_id"]) in CORE_TYPES]
        room = max(SAMPLE_SIZE - len(rule_types), 0)
        picked = set(random.Random(SAMPLE_SEED).sample(range(len(core)), min(room, len(core))))
        rows = sorted(rule_types + [core[i] for i in picked], key=lambda r: r["id"])
    return rows[:limit] if limit else rows


# ── Models and versions ───────────────────────────────────────────────────────


def route_models() -> dict[str, str]:
    """Point the generative scoring tasks at gpt-5.4 and return the model id each task uses."""
    if settings.environment != "local":
        raise SystemExit("this probe changes model routing, which only works locally")
    os.environ.update(ROUTES)
    reset_llm_caches()
    tasks = (
        TaskName.CHUNK_MATCHING,
        TaskName.REQUIREMENT_CLASSIFICATION,
        TaskName.REQUIREMENT_WRITING,
    )
    routed = {task.value: resolve_spec(task).model for task in tasks}
    expected = {
        "chunk_matching": GENERATIVE_MODEL,
        "requirement_classification": JEV_MODEL,
        "requirement_writing": GENERATIVE_MODEL,
    }
    if routed != expected:
        raise SystemExit(f"unexpected model routing {routed}, wanted {expected}")
    return routed


def versions_of(routed: dict[str, str]) -> dict[str, str]:
    """Identity of what each arm's results came from: its models, prompts and rules. Each arm
    has its own, so changing one never makes the other pay for its answers again."""
    payloads = {
        "combined": {"model": routed["chunk_matching"], "prompt": chunk_matching.SYSTEM},
        "split": {
            "models": [routed["requirement_classification"], routed["requirement_writing"]],
            "writing": requirement_writing.SYSTEM,
            "questions": build_questions(forced=False, ask_type=True, ask_show=True),
            "bias": [STRONG_MIN_PROBABILITY, PARTIAL_MAX_GAP_PROBABILITY],
            "rules": RULES_VERSION,
        },
    }
    return {
        arm: hashlib.sha256(canonical(payload).encode()).hexdigest()[:8]
        for arm, payload in payloads.items()
    }


def results_path(arm: str, version: str) -> Path:
    return OUT_DIR / f"{arm}-{version}.jsonl"


def load_arms(versions: dict[str, str]) -> dict[tuple[str, str], dict]:
    """Finished records of every arm, each from its own version's file."""
    records: dict[tuple[str, str], dict] = {}
    for arm, version in versions.items():
        records |= load_records(results_path(arm, version))
    return records


def load_records(path: Path) -> dict[tuple[str, str], dict]:
    """The last record per (arm, item). A transient failure counts as not done."""
    records: dict[tuple[str, str], dict] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                records[(r["arm"], r["item_id"])] = r
    return {k: r for k, r in records.items() if r.get("error") not in TRANSIENT_ERRORS}


# ── Estimates ─────────────────────────────────────────────────────────────────


def measured_output_tokens(records: Iterable[dict]) -> dict[str, int]:
    """Average output tokens per call from earlier records, falling back to the defaults."""
    found: dict[str, list[int]] = {"combined": [], "writing": []}
    for r in records:
        if r.get("error"):
            continue
        if r["arm"] == "combined":
            found["combined"].append(r["tokens_out"]["combined"])
        elif r["tokens_out"].get("writing"):
            found["writing"].append(r["tokens_out"]["writing"])
    return {k: round(mean(v)) if v else OUTPUT_TOKENS[k] for k, v in found.items()}


def estimate_unit(
    arm: str, item: Item, prices: dict[str, dict], out_tokens: dict[str, int], writes: bool = True
) -> float:
    """Cost of one arm on one item, counted locally. Jev's billing for several questions over
    one state is unconfirmed, so the state is counted once per question (conservative)."""
    row = item.row
    if arm == "combined":
        user = chunk_matching.format_user_template_vector(
            candidate_header=row["candidate_header"],
            job_requirement=row["job_requirement"],
            grouped_context=row["grouped_context"],
            k=len(item.claims),
        )
        tokens_in = count_tokens(chunk_matching.SYSTEM) + count_tokens(user) + 10
        return cost_usd(prices[GENERATIVE_MODEL], tokens_in, out_tokens["combined"])

    state = requirement_classification.render_match_state(
        {
            "candidate_header": row["candidate_header"],
            "section": row["section"],
            "job_requirement": row["job_requirement"],
            "grouped_context": row["grouped_context"],
        }
    )
    questions = build_questions(forced=False, ask_type=True, ask_show=True)
    per_request = count_tokens(state) + JEV_OVERHEAD_TOKENS
    jev_tokens = sum(per_request + count_tokens(json.dumps(q)) for q in questions.values())
    cost = cost_usd(prices[JEV_MODEL], jev_tokens, 0)
    if writes:
        user = requirement_writing.USER_TEMPLATE.format(
            candidate_header=row["candidate_header"],
            job_requirement=row["job_requirement"],
            labeled_context=_build_grouped_context(item.claims, label_all=True),
            semantic_type="job_requirement",
            score_name="partial match",
        )
        tokens_in = count_tokens(requirement_writing.SYSTEM) + count_tokens(user) + 10
        cost += cost_usd(prices[GENERATIVE_MODEL], tokens_in, out_tokens["writing"])
    return cost


# ── One call ──────────────────────────────────────────────────────────────────


def usage(stats: ScoringStats, prices: dict[str, dict]) -> dict:
    def total(calls, field):
        return sum(getattr(c, field) for c in calls)

    gen = prices[GENERATIVE_MODEL]
    cost = (
        cost_usd(prices[JEV_MODEL], total(stats.classification, "input_tokens"), 0)
        + cost_usd(gen, total(stats.writing, "input_tokens"), total(stats.writing, "output_tokens"))
        + cost_usd(
            gen, total(stats.combined, "input_tokens"), total(stats.combined, "output_tokens")
        )
    )
    return {
        "cost_usd": cost,
        "tokens_in": {
            "classification": total(stats.classification, "input_tokens"),
            "writing": total(stats.writing, "input_tokens"),
            "combined": total(stats.combined, "input_tokens"),
        },
        "tokens_out": {
            "writing": total(stats.writing, "output_tokens"),
            "combined": total(stats.combined, "output_tokens"),
        },
        "calls": {
            "classification": len(stats.classification),
            "writing": len(stats.writing),
            "combined": len(stats.combined),
        },
        "jev_ms": total(stats.classification, "latency_ms"),
        "write_ms": total(stats.writing, "latency_ms") + total(stats.combined, "latency_ms"),
    }


def run_one(arm: str, item: Item, prices: dict[str, dict], version: str) -> dict:
    """One paid unit: score the requirement with the app's code and describe what came out."""
    row = item.row
    stats = ScoringStats()
    record: dict = {"arm": arm, "item_id": item.id, "version": version}
    started = time.perf_counter()
    try:
        result = resolve_chunk_flags(
            score_with_claims(
                item.claims,
                pipeline=arm,
                candidate_header=row["candidate_header"],
                chunk_content=row["content"],
                chunk_type=row["chunk_type"],
                chunk_section=row["section"],
                stats=stats,
            )
        )
        record["output"] = {
            "score": result.score,
            "semantic_type": result.semantic_type,
            "include_in_scoring": result.include_in_scoring,
            "should_render": result.should_render,
            "rationale": result.rationale,
            "advocacy_blurb": result.advocacy_blurb,
            "experience_sources": result.experience_sources,
        }
        record["available_sources"] = sorted({c.source_type for c in item.claims} | {"resume"})
        if arm == "split":
            record["classification"] = result.classification
    except Exception as exc:  # a failed requirement is a measured outcome, not a crash
        record["error"] = type(exc).__name__
        record["detail"] = str(exc)[:300]
    record |= usage(stats, prices)
    record["latency_ms"] = int((time.perf_counter() - started) * 1000)
    return record


# ── Running under a cap ───────────────────────────────────────────────────────


def execute(
    units: list[tuple[str, Item, float]],
    call: Callable[[str, Item], dict],
    on_record: Callable[[dict], None],
    max_spend: float,
    concurrency: int = DEFAULT_CONCURRENCY,
) -> dict:
    """Run (arm, item, estimate) units. A unit is only started if the money spent, plus the
    estimates of those in flight, plus its own estimate still fit under the cap, so the cap is
    passed only if a call costs more than estimated. Returns what happened."""
    lock = threading.Lock()
    state = {"spent": 0.0, "reserved": 0.0, "done": 0}
    in_flight: dict[Future, float] = {}

    def finish(future: Future) -> None:
        record = future.result()
        with lock:
            state["spent"] += record["cost_usd"]
            state["reserved"] -= in_flight.pop(future)
            state["done"] += 1
        on_record(record)

    stopped = False
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        for arm, item, estimate in units:
            while len(in_flight) >= concurrency:
                done, _ = wait(list(in_flight), return_when=FIRST_COMPLETED)
                for future in done:
                    finish(future)
            with lock:
                if state["spent"] + state["reserved"] + estimate > max_spend:
                    stopped = True
                    break
                state["reserved"] += estimate
            future = pool.submit(call, arm, item)
            in_flight[future] = estimate
        while in_flight:
            done, _ = wait(list(in_flight), return_when=FIRST_COMPLETED)
            for future in done:
                finish(future)
    return {"spent": state["spent"], "done": state["done"], "stopped_at_cap": stopped}


def run(kind: str, limit: int | None, max_spend: float | None, concurrency: int) -> None:
    routed = route_models()
    versions = versions_of(routed)
    rows = read_artifact(RETRIEVAL_PATH)[1]
    types = {r.item_id: r.label for r in read_labels(adjudicated_path("semantic_type"))}
    items = build_items(select(rows, types, kind, limit))
    prices = {m: price_for(m) for m in (GENERATIVE_MODEL, JEV_MODEL)}
    if None in prices.values():
        raise SystemExit("a model has no pricing, so a spend cap cannot be enforced")

    done = load_arms(versions)
    out_tokens = measured_output_tokens(done.values())
    stored_jev = stored_single_question_scores()
    units = []
    for item in items:  # arms interleaved, item by item
        for arm in ARMS:
            if (arm, item.id) in done:
                continue
            writes = stored_jev.get(item.id, "0") != "-1"  # the earlier Jev answer, as a guide
            units.append((arm, item, estimate_unit(arm, item, prices, out_tokens, writes)))

    print(f"models: {routed}  versions: {versions}")
    print(f"items: {len(items)} ({kind}); {len(units)} units to run, {len(done)} already done")
    for arm in ARMS:
        arm_units = [u for u in units if u[0] == arm]
        print(f"  {arm}: {len(arm_units)} units, estimate ${sum(u[2] for u in arm_units):.4f}")
    total = sum(u[2] for u in units)
    print(f"total estimate ${total:.4f} (no prompt-cache discount; output tokens {out_tokens})")
    if max_spend is None:
        print(f"dry run, nothing called. Suggested cap: ${total * CAP_PADDING:.2f}")
        return

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    write_lock = threading.Lock()

    def save(record: dict) -> None:
        path = results_path(record["arm"], record["version"])
        with write_lock, path.open("a", encoding="utf-8") as f:
            f.write(canonical(record) + "\n")

    outcome = execute(
        units,
        lambda arm, item: run_one(arm, item, prices, versions[arm]),
        save,
        max_spend,
        concurrency,
    )
    print(f"done {outcome['done']} units; ${outcome['spent']:.4f} spent")
    if outcome["stopped_at_cap"]:
        print("stopped at the cap. Re-run with a higher --max-spend to resume.")


# ── Reading results ───────────────────────────────────────────────────────────


def adjudicated_path(task: str) -> Path:
    from evals.labeling import labels_path

    return labels_path(task, "adjudicated")


def stored_single_question_scores() -> dict[str, str]:
    """Jev's earlier answer to the score question asked alone, by item id."""
    from evals.runner import ResultStore

    return {
        item_id: r["prediction"]
        for (item_id, run), r in ResultStore("match_score", JEV_MODEL).load().items()
        if run == 0 and not r.get("error")
    }


def stored_single_question_types() -> dict[str, str]:
    from evals.runner import ResultStore

    return {
        item_id: r["prediction"]
        for (item_id, run), r in ResultStore("semantic_type", JEV_MODEL).load().items()
        if run == 0 and not r.get("error")
    }


def load_truth() -> dict[str, dict]:
    """The adjudicated score and type per item. An introduction scored as a gap counts as
    not scored, as in the benchmarks (evals/tasks/match_score.normalize)."""
    from evals.tasks.match_score import MATCH_SCORE, load_items

    items = {i.id: i for i in load_items()}
    scores = {r.item_id: str(r.label) for r in read_labels(adjudicated_path("match_score"))}
    types = {r.item_id: r.label for r in read_labels(adjudicated_path("semantic_type"))}
    rows = {r["id"]: r for r in read_artifact(RETRIEVAL_PATH)[1]}
    return {
        item_id: {
            "score": MATCH_SCORE.normalize(items[item_id], label),
            "type": types[rows[item_id]["chunk_id"]],
        }
        for item_id, label in scores.items()
        if item_id in items
    }


def chunk_of(item_id: str) -> str:
    """The posting chunk an item id belongs to (item ids end with the profile id)."""
    return item_id.rsplit(":", 1)[0]


def _pct(n: int, d: int) -> str:
    return f"{n}/{d} ({100 * n / d:.0f}%)" if d else "n/a"


def summarize(
    records: dict[tuple[str, str], dict],
    truth: dict[str, dict],
    single_scores: dict[str, str],
    single_types: dict[str, str],
) -> str:
    """The comparison as markdown. Only items finished by both arms are compared."""
    ids = sorted(
        {i for a, i in records if a == "combined"} & {i for a, i in records if a == "split"}
    )
    if not ids:
        return "No item has finished in both arms yet."
    rec = {arm: {i: records[(arm, i)] for i in ids} for arm in ARMS}
    ok = {arm: [i for i in ids if "error" not in rec[arm][i]] for arm in ARMS}
    out = {arm: {i: rec[arm][i]["output"] for i in ok[arm]} for arm in ARMS}
    both = [i for i in ids if i in out["combined"] and i in out["split"]]
    lines = [f"Items finished by both arms: {len(ids)} (compared on score: {len(both)})", ""]

    def table(header: list[str], rows: list[list]) -> None:
        lines.append("| " + " | ".join(header) + " |")
        lines.append("|" + "|".join("---" for _ in header) + "|")
        lines.extend("| " + " | ".join(str(c) for c in r) + " |" for r in rows)
        lines.append("")

    # Reliability
    lines.append("## Failures")
    errors = {
        arm: Counter(rec[arm][i]["error"] for i in ids if "error" in rec[arm][i]) for arm in ARMS
    }
    table(
        ["arm", "failed requirements", "by error"],
        [
            [arm, _pct(sum(errors[arm].values()), len(ids)), dict(errors[arm]) or "-"]
            for arm in ARMS
        ],
    )

    # Score and type against the adjudicated labels
    lines.append("## Against the adjudicated labels")
    rows_ = []
    for arm in ARMS:
        scored = [i for i in ok[arm] if i in truth]
        hit = sum(str(out[arm][i]["score"]) == truth[i]["score"] for i in scored)
        typed = sum(out[arm][i]["semantic_type"] == truth[i]["type"] for i in scored)
        rows_.append([arm, _pct(hit, len(scored)), _pct(typed, len(scored))])
    jev_hit = [i for i in single_scores if i in truth and i in ids]
    rows_.append(
        [
            "jev asked one question at a time (earlier run)",
            _pct(sum(single_scores[i] == truth[i]["score"] for i in jev_hit), len(jev_hit)),
            _pct(
                sum(single_types.get(chunk_of(i)) == truth[i]["type"] for i in jev_hit),
                len(jev_hit),
            ),
        ]
    )
    table(["arm", "score matches label", "type matches label"], rows_)
    lines.append("Scores are after the rules; the single-question row has no rules.\n")

    # Jev's three questions together against its earlier single questions
    raw = {
        i: {q: a["choice"] for q, a in rec["split"][i]["classification"]["answers"].items()}
        for i in ok["split"]
    }
    same_score = [i for i in raw if i in single_scores]
    same_type = [i for i in raw if chunk_of(i) in single_types]
    lines.append("## Jev: three questions together vs one at a time")
    table(
        ["question", "same answer as before"],
        [
            [
                "match_score",
                _pct(
                    sum(raw[i]["match_score"] == single_scores[i] for i in same_score),
                    len(same_score),
                ),
            ],
            [
                "semantic_type (now sees the candidate's experience)",
                _pct(
                    sum(raw[i]["semantic_type"] == single_types[chunk_of(i)] for i in same_type),
                    len(same_type),
                ),
            ],
        ],
    )

    # The two arms against each other
    lines.append("## Combined vs split scores")
    same = sum(out["combined"][i]["score"] == out["split"][i]["score"] for i in both)
    lines.append(f"Same score on {_pct(same, len(both))}. Rows are combined, columns split.\n")
    labels = [-1, 0, 1, 2]
    grid = Counter((out["combined"][i]["score"], out["split"][i]["score"]) for i in both)
    table(
        ["combined \\ split", *map(str, labels)],
        [[a, *[grid[(a, b)] for b in labels]] for a in labels],
    )

    # The rules: types that never take a score
    lines.append("## Requirements that should not be scored")
    never = sorted(NEVER_SCORED_TYPES | {"company_description"})
    rows_ = []
    for arm in ARMS:
        by = Counter()
        for i in ok[arm]:
            if i in truth and truth[i]["type"] in never:
                by["labelled"] += 1
                by["scored"] += out[arm][i]["score"] != -1
                by["gap"] += out[arm][i]["score"] == 0
        own = [i for i in ok[arm] if out[arm][i]["semantic_type"] in NEVER_SCORED_TYPES]
        rows_.append(
            [
                arm,
                by["labelled"],
                by["scored"],
                by["gap"],
                sum(out[arm][i]["score"] != -1 for i in own),
            ]
        )
    table(
        [
            "arm",
            "items labelled pay/location/apply/legal/company",
            "of those, given a score",
            "of those, given a gap",
            "items the arm itself typed pay/location/apply/legal that it scored",
        ],
        rows_,
    )

    # Flags against what the type rules give for the adjudicated type
    lines.append("## Show and count flags vs the rules for the labelled type")
    rows_ = []
    for arm in ARMS:
        checked = wrong_render = wrong_include = 0
        for i in ok[arm]:
            if i not in truth or truth[i]["type"] == "other":
                continue
            include, render = SEMANTIC_TYPE_RULES[truth[i]["type"]]
            checked += 1
            wrong_render += out[arm][i]["should_render"] != render
            wrong_include += out[arm][i]["include_in_scoring"] != include
        rows_.append([arm, checked, wrong_render, wrong_include])
    table(["arm", "items checked", "show flag differs", "count flag differs"], rows_)
    lines.append(
        "The split pipeline counts company descriptions and 'other' items that are scored, on "
        "purpose, so some count-flag differences are expected there.\n"
    )

    # Text and sources
    lines.append("## Text and sources")
    rows_ = []
    for arm in ARMS:
        invalid = no_blurb = gap_text = no_source = 0
        for i in ok[arm]:
            o, avail = out[arm][i], set(rec[arm][i]["available_sources"])
            invalid += bool(set(o["experience_sources"]) - avail)
            if o["score"] in (1, 2):
                no_blurb += not o["advocacy_blurb"]
                no_source += not o["experience_sources"]
            elif o["advocacy_blurb"] or o["experience_sources"]:
                gap_text += 1
        rows_.append([arm, invalid, no_blurb, no_source, gap_text])
    table(
        [
            "arm",
            "cites a source not in the context",
            "strong/partial without blurb",
            "strong/partial without source",
            "gap or unscored with blurb/source",
        ],
        rows_,
    )

    # Cost and time
    lines.append("## Cost and time")
    rows_ = []
    for arm in ARMS:
        cost = sum(rec[arm][i]["cost_usd"] for i in ids)
        walls = [rec[arm][i]["latency_ms"] for i in ok[arm]]
        rows_.append(
            [
                arm,
                f"${cost:.4f}",
                f"${cost / len(ids):.5f}",
                f"{median(walls):.0f}",
                f"{mean(walls):.0f}",
            ]
        )
    table(["arm", "total", "per requirement", "median ms to finish", "mean ms to finish"], rows_)
    jev_ms = [rec["split"][i]["jev_ms"] for i in ok["split"]]
    write_ms = [
        rec["split"][i]["write_ms"] for i in ok["split"] if rec["split"][i]["calls"]["writing"]
    ]
    wrote = sum(rec["split"][i]["calls"]["writing"] > 0 for i in ok["split"])
    lines.append(
        f"Split: median {median(jev_ms):.0f} ms until Jev has the score, then a writing call on "
        f"{_pct(wrote, len(ok['split']))} of requirements"
        + (f" (median {median(write_ms):.0f} ms)." if write_ms else ".")
        + "\n"
    )
    return "\n".join(lines)


def current_records(overrides: dict[str, str] | None = None) -> tuple[dict, dict[str, str]]:
    """The records of the current code's versions (or of the given ones), and those versions."""
    versions = versions_of(route_models()) | (overrides or {})
    records = load_arms(versions)
    if not records:
        raise SystemExit(f"no results for versions {versions}")
    return records, versions


def report(write: bool, overrides: dict[str, str] | None = None) -> None:
    records, versions = current_records(overrides)
    text = summarize(
        records, load_truth(), stored_single_question_scores(), stored_single_question_types()
    )
    heading = (
        "# Pipelines: combined vs split\n\n"
        f"Versions: combined `{versions['combined']}`, split `{versions['split']}`.\n\n"
    )
    print(text)
    if write:
        REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
        REPORT_PATH.write_text(heading + text + "\n", encoding="utf-8")
        print(f"wrote {REPORT_PATH}")


# ── Blind writing review ──────────────────────────────────────────────────────


def review(size: int = REVIEW_SIZE, overrides: dict[str, str] | None = None) -> None:
    """Write a review file with both arms' text for a sample, arms hidden and order shuffled."""
    records, _ = current_records(overrides)
    rows = {r["id"]: r for r in read_artifact(RETRIEVAL_PATH)[1]}
    ids = sorted(
        i
        for a, i in records
        if a == "split"
        and ("combined", i) in records
        and not records[("split", i)].get("error")
        and not records[("combined", i)].get("error")
        and records[("split", i)]["output"]["score"] != -1
        and records[("combined", i)]["output"]["score"] != -1
    )
    rng = random.Random(REVIEW_SEED)
    picked = sorted(rng.sample(ids, min(size, len(ids))))
    key, parts = {}, []
    for n, i in enumerate(picked, 1):
        order = list(ARMS)
        rng.shuffle(order)
        key[str(n)] = {"item": i, "Text 1": order[0], "Text 2": order[1]}
        row = rows[i]
        parts.append(f"## {n}. {row['job_requirement']}\n\n{row['candidate_header']}\n")
        parts.append(f"Experience shown to the writers:\n\n{row['grouped_context']}\n")
        for label, arm in zip(("Text 1", "Text 2"), order):
            o = records[(arm, i)]["output"]
            parts.append(
                f"**{label}** — score {o['score']}, sources {o['experience_sources']}\n\n"
                f"- Rationale: {o['rationale']}\n- Blurb: {o['advocacy_blurb']}\n"
            )
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "review.md").write_text("\n".join(parts), encoding="utf-8")
    (OUT_DIR / "review-key.json").write_text(json.dumps(key, indent=1), encoding="utf-8")
    print(f"wrote {len(picked)} items to {OUT_DIR / 'review.md'} (key: review-key.json)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("command", nargs="?", choices=["run", "report", "review"], default="run")
    ap.add_argument("--items", choices=["sample", "full"], default="sample")
    ap.add_argument("--limit", type=int, help="only the first N items (a small trial)")
    ap.add_argument("--max-spend", type=float, help="USD cap; omit for a dry run")
    ap.add_argument("--concurrency", type=int, default=DEFAULT_CONCURRENCY)
    ap.add_argument("--write", action="store_true", help="report: save to planning/results")
    ap.add_argument("--combined-version", help="report/review: read this version's results")
    ap.add_argument("--split-version", help="report/review: read this version's results")
    args = ap.parse_args()
    overrides = {
        arm: v
        for arm, v in (("combined", args.combined_version), ("split", args.split_version))
        if v
    }
    if args.command == "report":
        report(args.write, overrides)
    elif args.command == "review":
        review(overrides=overrides)
    else:
        run(args.items, args.limit, args.max_spend, args.concurrency)


if __name__ == "__main__":
    main()
