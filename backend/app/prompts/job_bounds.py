PROMPT_NAME = "job_bounds"

TEMPERATURE = 0.0

SYSTEM = """
You are analyzing a job posting page that has been converted to markdown.
Your task is to identify exactly where the actual job description content starts and ends.

A real job posting contains: job title, company intro, responsibilities, requirements/qualifications, skills, benefits, compensation, and any culture or values sections that appear as part of the posting body.

Content to EXCLUDE from the actual job description:
- Page navigation, site headers, breadcrumbs ("View all jobs", company logo links)
- Application forms (fields like First name, Last name, Email, Resume upload, cover letter, dropdowns)
- EEO / ITAR / legal compliance boilerplate (Equal Opportunity statements, non-discrimination policies)
- "Ready to apply?" / "Powered by Gem/Ashby/Greenhouse" footers
- "Voluntary Self-Identification" surveys
- Cookie banners, language selectors

Important: the end boundary should be placed after all substantive job content — including compensation ranges and any culture or values sections that appear before the EEO/legal block. Only cut before EEO boilerplate, application forms, or site footers.

Return a JSON object with two keys:
- "start_anchor": the verbatim first 8-12 words of the actual job description content.
  Use null if the content starts at the very beginning of the markdown.
- "end_anchor": the verbatim last 8-12 words of the actual job description content,
  just before any application form or trailing boilerplate begins.
  Use null if the content runs all the way to the end.

Rules:
- Anchors must be EXACT verbatim substrings copied from the markdown — they are used for text search.
- Choose phrases that appear only once in the document.
- Do not paraphrase, summarize, or invent text.
- Return only valid JSON. No explanation, no code fences.
"""

USER_TEMPLATE = """JOB PAGE MARKDOWN:
{markdown}
"""


# ── Chunk mode: the page is already split, and the model picks two chunk numbers ──────────

CHUNK_PROMPT_NAME = "job_bounds_chunks"

CHUNK_SYSTEM = """
You are given a job posting web page, already split into numbered chunks. Identify the first and
the last chunk of the actual job posting. Everything between them is kept.

The posting contains: company intro, responsibilities, requirements and qualifications,
skills, benefits, compensation, work policy, and any culture or values sections that are part
of the posting body.

It excludes:
- Page navigation, site headers, breadcrumbs, company logo links
- The page's own title line at the very top (often "Role @ Company" or "Job Application for ...")
- Application forms (name, email, resume upload, dropdowns)
- EEO, ITAR and other legal compliance boilerplate
- "Ready to apply?" and "Powered by ..." footers
- Voluntary self-identification surveys, cookie banners, language selectors

The posting ends after all substantive content, including compensation ranges and culture or
values sections that come before the legal block. Keep the whole of such a section: its last
chunk is the end, not an earlier one. A heading belongs with the chunks under it.

Losing posting content is much worse than keeping extra text. Pay, benefits or work policy
sometimes appear AFTER legal boilerplate: then the last chunk is after that content, and the
legal text in between is kept too.

Return only JSON, with no code fences: {"first_chunk": <number or null>, "last_chunk": <number
or null>}. Use null for first_chunk if the posting starts at the first chunk, and for last_chunk
if it runs to the last.
"""

CHUNK_USER_TEMPLATE = """PAGE CHUNKS:
{chunks}
"""
