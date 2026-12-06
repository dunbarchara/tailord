import re

import structlog
from pydantic import BaseModel

import app.prompts.job_bounds as prompt
from app.clients.llm_client import resolve_llm
from app.config import settings
from app.core.llm_tasks import TaskName
from app.core.llm_utils import llm_parse_with_retry
from app.services.chunk_extractor import RawChunk, extract_chunks

logger = structlog.get_logger(__name__)


class JobContentBounds(BaseModel):
    start_anchor: str | None = None
    end_anchor: str | None = None


def detect_job_content_bounds(markdown: str) -> JobContentBounds:
    """
    One focused LLM call to identify where job description content starts and ends.

    Returns semantic anchor substrings (verbatim text, not line numbers) that can
    be located in the markdown via str.find() / str.rfind(). Falls back to
    JobContentBounds() (both anchors null — use full markdown) on any failure.
    """
    llm = resolve_llm(TaskName.JOB_BOUNDS)
    messages = [
        {"role": "system", "content": prompt.SYSTEM},
        {"role": "user", "content": prompt.USER_TEMPLATE.format(markdown=markdown)},
    ]
    try:
        bounds = llm_parse_with_retry(
            llm.client,
            llm.model,
            messages,
            response_model=JobContentBounds,
            temperature=prompt.TEMPERATURE,
            max_retries=1,
            prompt_name=prompt.PROMPT_NAME,
        )
        logger.info(
            "job_bounds_detected",
            has_start=bounds.start_anchor is not None,
            has_end=bounds.end_anchor is not None,
        )
        return bounds
    except Exception:
        logger.warning("job_bounds_detection_failed — using full markdown")
        return JobContentBounds()


def _anchor_pattern(anchor: str) -> re.Pattern[str]:
    """
    Build a regex that matches anchor text regardless of whitespace variation.

    The LLM sometimes collapses newlines and multi-space runs to a single space
    when copying anchor text from the markdown (e.g. "About Nominal Nominal is…"
    instead of "About Nominal\nNominal is…"). We escape the individual words and
    join them with \\s+ so any whitespace sequence matches.
    """
    words = anchor.split()
    return re.compile(r"\s+".join(re.escape(w) for w in words))


def apply_bounds(markdown: str, bounds: JobContentBounds) -> tuple[str, str, str]:
    """
    Split markdown into (pre_content, core_content, post_content) using anchor substrings.

    Matching is whitespace-normalized: the LLM may collapse newlines in the anchor,
    so each whitespace run in the anchor matches any whitespace in the markdown.

    - start_anchor: first match → everything before is pre_content.
    - end_anchor: last match in remaining text → everything after is post_content.
    - If an anchor is not found, logs a warning and skips that split.

    Returns ("", markdown, "") when both anchors are absent or not found.
    """
    remaining = markdown
    pre = ""

    if bounds.start_anchor:
        pattern = _anchor_pattern(bounds.start_anchor)
        m = pattern.search(remaining)
        if m:
            pre = remaining[: m.start()]
            remaining = remaining[m.start() :]
        else:
            logger.warning(
                "job_bounds_start_anchor_not_found",
                anchor_preview=bounds.start_anchor[:60],
            )

    if bounds.end_anchor:
        pattern = _anchor_pattern(bounds.end_anchor)
        matches = list(pattern.finditer(remaining))
        if matches:
            last = matches[-1]
            core = remaining[: last.end()]
            post = remaining[last.end() :]
        else:
            logger.warning(
                "job_bounds_end_anchor_not_found",
                anchor_preview=bounds.end_anchor[:60],
            )
            core = remaining
            post = ""
    else:
        core = remaining
        post = ""

    return pre, core, post


# ── Chunk mode ───────────────────────────────────────────────────────────────
# The page is split first and the model names the first and last chunk of the posting, so a
# boundary can never fall inside a paragraph and there is no quoted text to find.


class ChunkBounds(BaseModel):
    first_chunk: int | None = None  # 1-based; None = from the start
    last_chunk: int | None = None  # 1-based, inclusive; None = to the end


def numbered_chunks(chunks: list[RawChunk]) -> str:
    return "\n".join(f"[{n}] ({c.chunk_type}) {c.content}" for n, c in enumerate(chunks, 1))


def _check_range(count: int):
    def check(bounds: ChunkBounds) -> None:
        for value in (bounds.first_chunk, bounds.last_chunk):
            if value is not None and not 1 <= value <= count:
                raise ValueError(f"chunk numbers run from 1 to {count}")
        if bounds.first_chunk and bounds.last_chunk and bounds.first_chunk > bounds.last_chunk:
            raise ValueError("first_chunk comes after last_chunk")

    return check


def chunk_bounds_messages(chunks: list[RawChunk]) -> list[dict]:
    return [
        {"role": "system", "content": prompt.CHUNK_SYSTEM},
        {
            "role": "user",
            "content": prompt.CHUNK_USER_TEMPLATE.format(chunks=numbered_chunks(chunks)),
        },
    ]


def detect_chunk_bounds(markdown: str) -> ChunkBounds:
    """Like detect_job_content_bounds, falling back to the whole page on any failure."""
    chunks = extract_chunks(markdown)
    if not chunks:
        return ChunkBounds()
    llm = resolve_llm(TaskName.JOB_BOUNDS)
    try:
        return llm_parse_with_retry(
            llm.client,
            llm.model,
            chunk_bounds_messages(chunks),
            response_model=ChunkBounds,
            temperature=prompt.TEMPERATURE,
            validate_fn=_check_range(len(chunks)),
            max_retries=1,
            prompt_name=prompt.CHUNK_PROMPT_NAME,
        )
    except Exception:
        logger.warning("job_bounds_detection_failed — using full markdown")
        return ChunkBounds()


def detect_bounds(markdown: str) -> JobContentBounds | ChunkBounds:
    """Bounds by the configured mode (settings.job_bounds_mode)."""
    if settings.job_bounds_mode == "chunks":
        return detect_chunk_bounds(markdown)
    return detect_job_content_bounds(markdown)


def split_chunks(
    chunks: list[RawChunk], bounds: ChunkBounds
) -> tuple[list[RawChunk], list[RawChunk], list[RawChunk]]:
    """(pre, core, post). A part starts with no section until it has a heading of its own, as
    when each part's text is chunked separately: a page heading before the posting must not
    become the section of the posting's first lines."""
    count = len(chunks)
    first = bounds.first_chunk if bounds.first_chunk and 1 <= bounds.first_chunk <= count else 1
    last = bounds.last_chunk if bounds.last_chunk and 1 <= bounds.last_chunk <= count else count
    if first > last:
        first, last = 1, count
    parts = (chunks[: first - 1], chunks[first - 1 : last], chunks[last:])
    for part in parts:
        for chunk in part:
            if chunk.chunk_type == "header":
                break
            chunk.section = None
    return parts
