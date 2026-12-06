"""What a tailoring's model calls used, from the call log, for the debug view."""

import uuid
from datetime import datetime

from sqlalchemy.orm import Session

from app.core.llm_pricing import compute_cost_usd
from app.models.database import LlmCallLog


def summarize_usage(db: Session, tailoring_id: uuid.UUID, generated_at: datetime | None) -> dict:
    """Calls, tokens, cost and time per kind of call.

    `creation_cost_usd` counts calls logged up to the moment the tailoring was generated;
    `total_cost_usd` also counts later work on it (gap answers, rescores) that logged the
    tailoring. Not every later call does, and the log keeps 90 days. `latency_ms` sums the
    calls' own times: many run in parallel, so it is not the time the user waited.
    """
    calls = db.query(LlmCallLog).filter(LlmCallLog.tailoring_id == tailoring_id).all()
    rows: dict[tuple[str, str], dict] = {}
    total = creation = 0.0
    unpriced = False
    for call in calls:
        cost = compute_cost_usd(
            model=call.model,
            input_tokens=call.input_tokens,
            cached_tokens=call.cached_tokens or 0,
            output_tokens=call.output_tokens or 0,
        )
        unpriced = unpriced or cost is None
        cost = cost or 0.0
        total += cost
        if generated_at is None or call.created_at <= generated_at:
            creation += cost
        row = rows.setdefault(
            (call.prompt_name, call.model),
            {
                "prompt_name": call.prompt_name,
                "model": call.model,
                "calls": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cost_usd": 0.0,
                "latency_ms": 0,
            },
        )
        row["calls"] += 1
        row["input_tokens"] += call.input_tokens
        row["output_tokens"] += call.output_tokens or 0
        row["cost_usd"] += cost
        row["latency_ms"] += call.latency_ms
    return {
        "rows": sorted(rows.values(), key=lambda r: -r["cost_usd"]),
        "creation_cost_usd": creation,
        "total_cost_usd": total,
        "has_unpriced_calls": unpriced,
    }
