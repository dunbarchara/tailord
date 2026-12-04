"""One real structured call per model entry: does each accept its settings and return JSON.

    uv run python -m evals.probes.model_smoke                  # lists what it would call
    uv run python -m evals.probes.model_smoke --max-spend 0.10 # paid, stops at the cap

Uses the requirement writer's own prompt on one mock requirement, so token counts are a real,
if single, sample. Results go to evals/results/model_smoke/ (gitignored).
"""

import argparse
import json
import time

from app.clients.llm_client import resolve_model
from app.core.llm_utils import LLMCallStats, llm_parse
from app.prompts import requirement_writing as prompt
from app.schemas.matching import RequirementWriting
from evals.retrieval import RETRIEVAL_PATH
from evals.runner import RESULTS_DIR, cost_usd, price_for
from evals.store import read_artifact

BASELINES = ("gpt-5.4", "gpt-5.4-mini")
EFFORTS = {
    "gpt-6.2-sol": ("low", "medium"),
    "gpt-6.1-terra": ("none", "low", "medium", "high", "xhigh"),
    "gpt-6-luna": ("low", "medium", "high", "xhigh"),
}
OUT = RESULTS_DIR / "model_smoke" / "smoke.jsonl"
# A bound on one call's cost, for the estimate and the cap: output tokens, reasoning included.
WORST_OUTPUT_TOKENS = 4000


def entries() -> list[str]:
    return [*BASELINES, *(f"{m}-{e}" for m, efforts in EFFORTS.items() for e in efforts)]


def messages() -> list[dict]:
    rows = read_artifact(RETRIEVAL_PATH)[1]
    row = next(r for r in rows if "Python" in r["content"] and r["section"])
    user = prompt.USER_TEMPLATE.format(
        candidate_header=row["candidate_header"],
        job_requirement=row["job_requirement"],
        labeled_context=row["grouped_context"],
        semantic_type="job_requirement",
        score_name="partial match",
    )
    return [{"role": "system", "content": prompt.SYSTEM}, {"role": "user", "content": user}]


def one(name: str) -> dict:
    llm = resolve_model(name)
    sink: list[LLMCallStats] = []
    started = time.perf_counter()
    record: dict = {"entry": name, "model": llm.model, "effort": llm.spec.reasoning_effort}
    try:
        reply = llm_parse(
            llm.client,
            llm.model,
            messages(),
            RequirementWriting,
            prompt.TEMPERATURE,
            prompt_name="model_smoke",
            stats_sink=sink,
        )
        record["blurb"] = reply.advocacy_blurb
    except Exception as exc:
        record["error"] = f"{type(exc).__name__}: {str(exc)[:300]}"
    record["ms"] = int((time.perf_counter() - started) * 1000)
    if sink:
        s = sink[-1]
        price = price_for(name)
        record |= {
            "tokens_in": s.input_tokens,
            "tokens_out": s.output_tokens,
            "reasoning_tokens": s.reasoning_tokens,
            "finish": s.finish_reason,
            "cost_usd": cost_usd(price, s.input_tokens, s.output_tokens),
        }
    return record


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-spend", type=float, help="USD cap; omit to list the entries only")
    ap.add_argument("--entries", help="comma-separated; default: all")
    args = ap.parse_args()
    names = args.entries.split(",") if args.entries else entries()
    if args.max_spend is None:
        print(f"{len(names)} calls: {', '.join(names)}")
        return
    OUT.parent.mkdir(parents=True, exist_ok=True)
    spent = 0.0
    for name in names:
        worst = cost_usd(price_for(name), 1500, WORST_OUTPUT_TOKENS)
        if spent + worst > args.max_spend:
            print(f"skipped {name}: ${spent:.4f} spent, this call could reach the cap")
            continue
        record = one(name)
        spent += record.get("cost_usd") or 0.0
        with OUT.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record) + "\n")
        detail = record.get("error") or (
            f"in {record['tokens_in']} out {record['tokens_out']} "
            f"(reasoning {record['reasoning_tokens']}) ${record['cost_usd']:.5f} {record['finish']}"
        )
        print(f"{name:24s} {record['ms']:6d}ms  {detail}", flush=True)
    print(f"spent ${spent:.4f}")


if __name__ == "__main__":
    main()
