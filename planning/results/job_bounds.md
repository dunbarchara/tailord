# job_bounds: where the posting starts and ends

30 mock pages, scored on non-blank lines against the `agreed` labels (Claude silver passes).
Probe: `backend/evals/probes/job_bounds.py`. Spent $0.1300 (estimate $0.2049, cap $0.31).

| approach | exact | content lines lost | junk lines kept | mean IoU | cost per 1k pages | median ms |
|---|---|---|---|---|---|---|
| keep everything (app fallback) | 0/30 | 0 | 249 | 0.786 | - | - |
| anchors, gpt-5.4-mini | 13/30 | 16 (5 pages) | 20 | 0.936 | $0.89 | 865 |
| anchors, gpt-5.4 | 14/30 | 72 (15 pages) | 6 | 0.884 | $3.04 | 1226 |
| jev-lines (contiguous span) | 8/30 | 20 (6 pages) | 29 | 0.907 | $0.32 | 128 |
| jev-edges | 4/30 | 9 (3 pages) | 75 | 0.906 | $0.08 | 120 |

Against the Sonnet labels alone the ordering of exact matches is the same.

## Where the lost lines are
| approach | lost above the kept text | lost below it |
|---|---|---|
| anchors, gpt-5.4-mini | 16 | 0 |
| anchors, gpt-5.4 | 72 | 0 |
| jev-lines | 8 | 12 (4 pages) |
| jev-edges | 9 | 0 |

- No line lost above the kept text is longer than 150 characters. The ones inspected are headings,
  the title and location block, and apply links. `gpt-5.4` tends to start at the first prose
  paragraph, which accounts for much of its count. Whether the app needs those lines was not checked.
- `jev-lines` lost real content: pay information that follows legal text (`amzn-01`, `gh-08`,
  `site-03`) and a role description (`rok-01`). Jev had answered "keep" for those lines
  (0.84 to 0.88). The contiguous-span rule, fixed before the run, cut them.
- One anchor from `gpt-5.4-mini` was not found on its page.

## After the fact: Jev's per-line answers without the span rule
Chosen after seeing the results, on the same data, so treat it as a lead to confirm.

| rule | content lines lost (by labels) | junk lines kept | end exact |
|---|---|---|---|
| keep each line with p > 0.5, gaps allowed | 24 (16 pages) | 35 | 29/30 |
| first to last line with p > 0.5 | 0 | 157 | 29/30 |

With gaps allowed, the lines dropped after the first kept line were legal text, their headings,
apply buttons and one "Posted 19 days ago" line. The labels count them as content only because a
labeled span must be contiguous. The pay and role text above was kept. Exact matches are 0/30,
and page title and logo lines at the top are commonly kept. The app currently splits a page into
three contiguous parts, so using gaps needs an app change.

## Limits
Mock pages only; labels from Claude models following the app's own rules; 30 pages is small.
`jev-edges` cannot handle more than 255 non-blank lines. Long real pages were not tested.

## Chunk mode (2026-12-03)
The page is split into chunks first and the model picks the first and last chunk, so a boundary
cannot fall inside a paragraph. Same 30 pages, `agreed` labels.

| approach | exact | content lines lost | junk lines kept | mean IoU | cost per 1k pages | median ms |
|---|---|---|---|---|---|---|
| anchors, gpt-5.4 (before) | 14/30 | 72 (15 pages) | 6 | 0.884 | $3.04 | 1226 |
| chunks, gpt-5.4, first prompt | 13/30 | 10 (3 pages) | 30 | 0.949 | $2.71 | 2368 |
| **chunks, gpt-5.4, revised prompt** | **19/30** | **46 (7 pages)** | **5** | **0.939** | $2.88 | 936 |
| chunks, gpt-5.4-mini, first prompt | 16/30 | 4 (2 pages) | 80 | 0.934 | $0.81 | 1148 |
| Jev, first and last chunk | 6/30 | 15 (6 pages) | 39 | 0.932 | $0.07 | 73 |

- The first prompt cut pay ranges that follow legal text on two pages. The revision says losing
  content is worse than keeping extra, and that the page's own title line is not the posting.
- With it, every pay and work-policy line checked is kept. The 46 lines still lost are page header
  blocks (title, location, employment type, apply buttons).
- **The revision was made after seeing the results, on the same pages**, so its numbers are
  likely optimistic. Spent about $0.19 in all, within the $0.22 cap.
- `chunks` is now the default (`job_bounds_mode`). The `chunks:gpt-5.4-mini` and Jev rows were
  not re-run with the revised prompt. Mock pages only; real pages not benchmarked.
