"""Split scoring probe: Jev scores then a generative model writes, vs one combined call.

A ("combined") is production's single-requirement vector scoring call. B ("split") takes the
stored Jev match_score result for the same item and asks a generative model only for the text
that goes with that score; unscored (-1) items need no second call. Both arms read the same
frozen retrieval item. B reuses stored Jev results, so run the `match` suite first.

    uv run python -m evals.probes.split_scoring                    # dry run: estimate only
    uv run python -m evals.probes.split_scoring --max-spend 0.50   # paid run under a cap
    uv run python -m evals.probes.split_scoring summarize
    uv run python -m evals.probes.split_scoring rewrite [--max-spend X]

`rewrite` reruns only the writing call, with the current writer instructions, on the sample
whose text was reviewed. Results are kept per version of the instructions.
"""

import argparse
import hashlib
import json
import random
import time
from pathlib import Path
from statistics import mean, median

from pydantic import BaseModel

from app.clients.llm_client import resolve_model
from app.core.llm_utils import LLMCallStats, llm_parse_with_retry
from app.prompts import chunk_matching
from app.schemas.matching import ChunkMatchBatch
from app.services.chunk_matcher import _validate_single_chunk
from evals.retrieval import RETRIEVAL_PATH
from evals.runner import RESULTS_DIR, ResultStore, cost_usd, input_hash, price_for
from evals.store import canonical, read_artifact
from evals.tasks.match_score import MATCH_SCORE, load_items
from evals.tokens import count_tokens

WRITER = "gpt-5.4-mini"
SCORER = "jev-1.14.0"
SAMPLE_SIZE = 100
SEED = 7
REVIEW_SIZE = 40
REVIEW_SEED = 5
OUTPUT_TOKENS = {"combined": 200, "split": 130}  # guesses, for the estimate only
OUT_PATH = RESULTS_DIR / "split_scoring" / f"{WRITER}.jsonl"

SCORE_NAMES = {"2": "strong match", "1": "partial match", "0": "gap"}

WRITER_SYSTEM = """You write the text that accompanies a score already given to one job \
requirement. The score is final: do not re-score it.

Return JSON: {"rationale": "...", "advocacy_blurb": "..." or null, "disputes_score": true|false}

rationale: 1-2 analytical sentences explaining the score from the evidence shown.
- gap: state specifically what evidence is missing.
- partial match: state what evidence exists and what is missing to make it strong.
- strong match: state the evidence that satisfies the requirement.

advocacy_blurb: for a strong or partial match, 1-2 sentences in the third person advocating
for the candidate, using their first name and pronouns. Make the best case their real history
supports:
- Name the real experience from the evidence that the case rests on.
- Highlight related experience, even when it is not exactly what is asked. You may draw a
  connection a person could reasonably argue from it, including that it gives them a
  foundation for picking up something closely related.
- Never say or imply they have done something the evidence does not show.
- Do not stretch where nothing in the evidence is related.
For a partial match, lead with the strengths. The blurb need not list what is missing (the
rationale does that), but it must not read as meeting the whole requirement.
For a gap, null.

Use only the evidence shown. Never invent experience, tools or numbers.
disputes_score: true only if the evidence clearly cannot support the given score. Still write
the text for the given score, honestly."""


class ScoreText(BaseModel):
    rationale: str
    advocacy_blurb: str | None = None
    disputes_score: bool = False


def _check_text(score: str):
    def check(result: ScoreText) -> None:
        if not result.rationale.strip():
            raise ValueError("rationale is empty")
        if score in ("1", "2") and not (result.advocacy_blurb or "").strip():
            raise ValueError(f"advocacy_blurb is required for a {SCORE_NAMES[score]}")

    return check


def writer_messages(row: dict, score: str) -> list[dict]:
    user = (
        f"{row['candidate_header']}\n\nJOB REQUIREMENT:\n{row['job_requirement']}\n\n"
        f"RELEVANT EXPERIENCE:\n{row['grouped_context']}\n\nSCORE: {SCORE_NAMES[score]}"
    )
    return [{"role": "system", "content": WRITER_SYSTEM}, {"role": "user", "content": user}]


def combined_messages(row: dict) -> list[dict]:
    return [
        {"role": "system", "content": chunk_matching.SYSTEM},
        {"role": "user", "content": row["user_prompt"]},
    ]


def jev_results() -> dict[str, dict]:
    """Current, successful Jev match_score results by item id."""
    items = {i.id: i for i in load_items()}
    return {
        item_id: r
        for (item_id, run), r in ResultStore("match_score", SCORER).load().items()
        if run == 0
        and item_id in items
        and not r.get("error")
        and r["input_hash"] == input_hash(MATCH_SCORE, items[item_id])
    }


def sample_ids(ids: list[str]) -> list[str]:
    return sorted(random.Random(SEED).sample(sorted(ids), min(SAMPLE_SIZE, len(ids))))


def plan_units(rows: dict[str, dict], jev: dict[str, dict]) -> list[tuple[str, str, list[dict]]]:
    """(arm, item id, messages) for every paid call, arms interleaved item by item."""
    units = []
    for item_id in sample_ids(list(jev)):
        units.append(("combined", item_id, combined_messages(rows[item_id])))
        score = jev[item_id]["prediction"]
        if score != "-1":
            units.append(("split", item_id, writer_messages(rows[item_id], score)))
    return units


def review_ids(ids: list[str]) -> list[str]:
    """The part of the 100-item sample whose text was reviewed by hand."""
    sample = sample_ids(ids)
    picked = random.Random(REVIEW_SEED).sample(range(len(sample)), min(REVIEW_SIZE, len(sample)))
    return [sample[i] for i in sorted(picked)]


def rewrite_units(rows: dict[str, dict], jev: dict[str, dict]) -> list[tuple[str, str, list[dict]]]:
    return [
        ("split", i, writer_messages(rows[i], jev[i]["prediction"]))
        for i in review_ids(list(jev))
        if jev[i]["prediction"] != "-1"
    ]


def rewrite_path() -> Path:
    version = hashlib.sha256(WRITER_SYSTEM.encode()).hexdigest()[:8]
    return OUT_PATH.with_name(f"{WRITER}.writer-{version}.jsonl")


def estimate(arm: str, messages: list[dict]) -> float:
    tokens_in = sum(count_tokens(m["content"]) for m in messages) + 10
    cost = cost_usd(price_for(WRITER), tokens_in, OUTPUT_TOKENS[arm])
    if cost is None:
        raise SystemExit(f"{WRITER} has no pricing, so a spend cap cannot be enforced")
    return cost


def load_records(path: Path = OUT_PATH) -> dict[tuple[str, str], dict]:
    if not path.exists():
        return {}
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    return {(r["arm"], r["item_id"]): r for r in records}


def run(max_spend: float | None, rewrite: bool = False) -> None:
    rows = {r["id"]: r for r in read_artifact(RETRIEVAL_PATH)[1]}
    jev = jev_results()
    if not jev:
        raise SystemExit("no current Jev results: run the `match` suite first")
    path = rewrite_path() if rewrite else OUT_PATH
    done = load_records(path)
    planned = (rewrite_units if rewrite else plan_units)(rows, jev)
    units = [u for u in planned if (u[0], u[1]) not in done]
    for arm in ("split",) if rewrite else ("combined", "split"):
        arm_units = [u for u in units if u[0] == arm]
        total = sum(estimate(arm, u[2]) for u in arm_units)
        print(f"{arm}: {len(arm_units)} calls, estimate ${total:.4f}")
    total = sum(estimate(arm, messages) for arm, _, messages in units)
    print(f"total estimate ${total:.4f} ({WRITER}; assumes no prompt-cache discount)")
    if max_spend is None:
        print(f"dry run, nothing called. Suggested cap: ${total * 1.5:.4f}")
        return

    resolved = resolve_model(WRITER)
    path.parent.mkdir(parents=True, exist_ok=True)
    spent = 0.0
    for arm, item_id, messages in units:
        # Sequential, so the cap can only be passed by one call costing more than estimated.
        if spent + estimate(arm, messages) > max_spend:
            print(f"stopped at the cap; ${spent:.4f} spent. Re-run to resume.")
            return
        score = jev[item_id]["prediction"]
        combined = arm == "combined"
        sink: list[LLMCallStats] = []
        started = time.perf_counter()
        parsed = llm_parse_with_retry(
            resolved.client,
            resolved.model,
            messages,
            response_model=ChunkMatchBatch if combined else ScoreText,
            temperature=chunk_matching.TEMPERATURE,
            validate_fn=_validate_single_chunk if combined else _check_text(score),
            prompt_name=f"eval_split_{arm}",
            stats_sink=sink,
        )
        tokens_in = sum(c.input_tokens for c in sink)
        tokens_out = sum(c.output_tokens for c in sink)
        cost = cost_usd(price_for(WRITER), tokens_in, tokens_out)
        spent += cost
        record = {
            "arm": arm,
            "item_id": item_id,
            "jev_score": score,
            "output": parsed.results[0].model_dump() if combined else parsed.model_dump(),
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "cached_tokens": sum(c.cached_tokens for c in sink),
            "cost_usd": cost,
            "latency_ms": int((time.perf_counter() - started) * 1000),
        }
        with path.open("a", encoding="utf-8") as f:
            f.write(canonical(record) + "\n")
    print(f"done; ${spent:.4f} spent")


def summarize() -> None:
    records, jev = load_records(), jev_results()
    ids = sorted({i for arm, i in records if arm == "combined"})
    ids = [i for i in ids if jev[i]["prediction"] == "-1" or ("split", i) in records]
    if not ids:
        raise SystemExit("no complete items yet")
    combined = [records[("combined", i)] for i in ids]
    writes = [records[("split", i)] for i in ids if ("split", i) in records]
    split_cost = sum(r["cost_usd"] for r in writes) + sum(jev[i]["cost_usd"] for i in ids)
    split_total = [
        jev[i]["latency_ms"] + records.get(("split", i), {}).get("latency_ms", 0) for i in ids
    ]
    print(f"items: {len(ids)}; split needed a writing call for {len(writes)}")
    print(f"cost: combined ${sum(r['cost_usd'] for r in combined):.4f}, split ${split_cost:.4f}")
    print(
        f"median ms to score: combined {median(r['latency_ms'] for r in combined):.0f}, "
        f"split {median(jev[i]['latency_ms'] for i in ids):.0f}"
    )
    print(
        f"mean ms to score and text: combined {mean(r['latency_ms'] for r in combined):.0f}, "
        f"split {mean(split_total):.0f}"
    )
    same = sum(
        str(records[("combined", i)]["output"]["score"]) == jev[i]["prediction"] for i in ids
    )
    print(f"combined and Jev gave the same score on {same}/{len(ids)}")
    print(f"writer disputed Jev's score on {sum(r['output']['disputes_score'] for r in writes)}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("command", nargs="?", choices=["run", "rewrite", "summarize"], default="run")
    ap.add_argument("--max-spend", type=float, help="USD cap; omit for a dry run")
    args = ap.parse_args()
    if args.command == "summarize":
        summarize()
    else:
        run(args.max_spend, rewrite=args.command == "rewrite")


if __name__ == "__main__":
    main()
