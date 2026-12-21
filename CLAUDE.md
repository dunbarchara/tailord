# CLAUDE.md

## What This Project Is

**Tailord** generates structured, role-specific **Tailorings** — AI-produced documents that map a user's experience to a specific job description. It does not rewrite resumes generically. The core question it answers: *"Why is this candidate a strong fit for this role?"*

---

## Monorepo Structure

```
tailord/
├── frontend/    # Next.js 16 (App Router) — TypeScript
├── backend/     # FastAPI (Python) — LLM pipeline, job parsing
└── infra/       # Terraform — Azure (active) + AWS (inactive/legacy) + Cloudflare IaC
```

---

## Dev Commands

**Everything** (from repo root — start Docker Desktop first):
```
npm ci                 # one-time: installs root dev tooling (concurrently)
npm run dev            # preflight + backend + frontend, prints all service URLs
npm run dev:infra      # preflight only (Docker stack + migrations), no servers
npm run dev:api        # preflight + backend only
npm run dev:web        # preflight + frontend only
npm run dev:down       # stop the Docker stack
npm run dev:reset      # wipe local DB/storage/observability volumes, re-migrate (asks first)
npm run dev:approve    # approve a user locally (backend/dev_approve.py)
```
Preflight (`scripts/dev-preflight.mjs`): checks Docker, env files, port 3000 free, picks the API port → `docker compose up -d --wait` → `npm ci`/`uv sync --frozen` if lockfiles changed → `alembic upgrade head` → creates `app_test` DB → ensures Playwright Chromium → starts the servers.

Locally the API uses :8100 (containers and production stay on 8000), or the next free port if it is taken (`API_PORT=8200 npm run dev` forces one). The choice is saved in `.dev-api-port`; `dev:web` follows it, so start `dev:api` first when running them separately.

Manual equivalents, if needed:

**Frontend** (from `frontend/`):
```
npm run dev      # Next.js dev server on :3000
npm run build
npm run lint
```

**Backend** (from `backend/`):
```
docker compose up -d                                    # infra + full observability stack (required first)
uv run alembic upgrade head                             # apply pending migrations
uv run uvicorn app.main:app --reload --port 8100        # FastAPI dev server on :8100
```

**Local observability** (all running after `docker compose up -d`):
```
Grafana      http://localhost:3001   dashboards (anon admin access)
Prometheus   http://localhost:9090   metrics storage + query
Loki         http://localhost:3100   log storage + query
Tempo        http://localhost:3200   trace storage + query
Alloy UI     http://localhost:12345  pipeline graph (metrics + traces)
```

Signal routing:
- **Logs**: backend writes `logs/app.jsonl` → Docker Alloy (bind-mounts `backend/logs` read-only, tails the file) → Loki
- **Metrics**: Docker Alloy scrapes the API port's `/metrics` every 15s → remote_write → Prometheus
- **Traces**: backend sends OTLP → Docker Alloy `:4317/4318` → Tempo
- **Frontend**: stdout only (terminal) — no structured local observability; in production, Azure Container Apps captures stdout to Azure Monitor

Logs work on WSL and macOS with no native Alloy install — the Docker Alloy tails the bind-mounted file. Explore logs in Grafana → Explore → Loki, query `{job="tailord-backend"}`.

---

**Quality checks** (from repo root — mirrors CI):
```
make check             # all checks
make check-backend     # ruff → bandit → pip-audit → pytest
make check-frontend    # eslint → build → jest → npm audit
make check-infra       # checkov on Terraform
```

**Local Claude Code hooks** (`.claude/settings.local.json` — gitignored, one-time setup):
Post-edit hooks run `tsc --noEmit` after frontend edits and `ruff check` after backend edits.
Script: `.claude/hooks/post-edit.py`. Hook config to add to `settings.local.json`:
```json
"hooks": { "PostToolUse": [{ "matcher": "Edit|Write", "hooks": [{ "type": "command", "command": "bash -c 'python3 \"$(git rev-parse --show-toplevel)/.claude/hooks/post-edit.py\"'" }] }] }
```

---

## Stack

### Frontend
- **Next.js 16** (App Router), React 19, TypeScript strict
- **Auth**: NextAuth.js 4 — Google OAuth only, JWT sessions
- **Styling**: Tailwind CSS 4 with CSS variable-based design tokens (see Design System)
- **Icons**: Lucide React
- **No SWR/React Query** — native fetch in API routes
- **Deployment**: Cloudflare Workers via OpenNext (`@opennextjs/cloudflare`, config in `frontend/wrangler.jsonc`). The Worker reaches the private backend through the `BACKEND` Workers VPC binding (Cloudflare Tunnel into Azure); locally it is a plain fetch to `API_BASE_URL`. `output: 'standalone'` and `frontend/Dockerfile` remain only as a fallback to Azure Container Apps. Do not add Vercel-specific packages or APIs.

### Backend
- **FastAPI** + Uvicorn, Python 3.14+
- **ORM**: SQLAlchemy + alembic migrations, psycopg driver
- **Database**: PostgreSQL
- **LLM**: OpenAI SDK with configurable `base_url` (currently local LLM at `localhost:1234/v1`)
- **Scraping**: Playwright (async headless Chrome) + BeautifulSoup4
- **Auth**: short-lived HS256 identity token from the frontend in `Authorization: Bearer` (`require_api_key()` dependency verifies it and returns the claims); signed with the shared `API_KEY` secret

---

## Routing Architecture

```
frontend/src/app/
├── (marketing)/                   # Public landing page
├── (auth)/login                   # Google sign-in
├── (auth)/register                # Server component — redirects authenticated users
├── (dashboard)/dashboard/
│   ├── layout.tsx                 # Sidebar shell — keep stable
│   ├── page.tsx                   # Dashboard home (tailorings list)
│   ├── experience/                # My Experience (upload, GitHub, processing, edit)
│   ├── profile/                   # Profile preview + visibility controls
│   ├── settings/                  # Account settings (username slug, profile visibility)
│   ├── tailorings/new/            # New tailoring form (SSE stream)
│   └── tailorings/[tailoringId]/  # Tailoring detail (generation polling, sharing, Notion)
├── admin/                         # Admin panel — server component, isAdmin gate, user management
├── u/[slug]/                      # Public profile page (server component, OG meta)
├── t/[slug]/                      # Public tailoring page (shared link)
└── api/                                            # Next.js API routes — thin proxies to FastAPI backend
    ├── auth/[...nextauth]/                         # NextAuth Google OAuth
    ├── auth/notion/                                # Notion OAuth initiation
    ├── auth/notion/callback/                       # Notion OAuth callback
    ├── admin/users/                                # → GET /admin/users
    ├── admin/users/[id]/approve/                   # → POST /admin/users/{id}/approve
    ├── admin/users/[id]/revoke/                    # → POST /admin/users/{id}/revoke
    ├── experience/                                 # → GET/DELETE /experience
    ├── experience/upload-url/                      # → POST /experience/upload-url
    ├── experience/process/                         # → POST /experience/process (SSE)
    ├── experience/github/                          # → POST/DELETE /experience/github
    ├── experience/github/[username]/repos/         # → GET /experience/github/{username}/repos
    ├── experience/user-input/                      # → POST /experience/user-input
    ├── experience/user-input/claims/               # → POST /experience/user-input/claims
    ├── experience/user-input/parse/                # → POST /experience/user-input/parse
    ├── experience/claims/                          # → GET /experience/claims
    ├── experience/claims/[id]/                     # → PATCH/DELETE /experience/claims/{id}
    ├── experience/gap-response/                    # → POST /experience/gap-response
    ├── tailorings/                                 # → GET/POST /tailorings
    ├── tailorings/[id]/                            # → GET/POST(regenerate)/DELETE /tailorings/{id}
    ├── tailorings/[id]/chunks/                     # → GET /tailorings/{id}/chunks
    ├── tailorings/[id]/chunks/[chunkId]/           # → GET/PATCH /tailorings/{id}/chunks/{chunkId}
    ├── tailorings/[id]/chunks/[chunkId]/rescore/   # → POST /tailorings/{id}/chunks/{chunkId}/rescore
    ├── tailorings/[id]/chunks/merge/               # → POST /tailorings/{id}/chunks/merge
    ├── tailorings/[id]/chunks/rename-group/        # → POST /tailorings/{id}/chunks/rename-group
    ├── tailorings/[id]/debug/                      # → GET /tailorings/{id}/debug
    ├── tailorings/[id]/gap-answer/                 # → POST /tailorings/{id}/gap-answer
    ├── tailorings/[id]/refresh/                    # → POST /tailorings/{id}/refresh
    ├── tailorings/[id]/share/                      # → POST/DELETE /tailorings/{id}/share
    ├── tailorings/[id]/export/notion/              # → POST /notion/export/{id}
    ├── tailorings/public/[userSlug]/[tailoringSlug]/  # → GET /tailorings/public/{userSlug}/{tailoringSlug}
    ├── users/                                      # → GET/PATCH /users/me
    ├── users/check-username/[slug]/                # → GET /users/check-username/{slug}
    ├── users/public/[slug]/                        # → GET /users/public/{slug}
    ├── notion/                                     # → DELETE /notion/disconnect
    └── health/                                     # → GET /health (liveness probe)
```

`middleware.ts` protects `/dashboard/*` and `/admin/*` via NextAuth `withAuth`. All backend routes require the signed identity token (the frontend signs one per call in `frontend/src/lib/backend.ts`).

---

## Key File Paths

| File | Purpose |
|------|---------|
| `frontend/src/lib/auth.ts` | NextAuth config (Google provider, `session.user.id = token.sub`) |
| `frontend/src/middleware.ts` | Route protection (`/dashboard/*`) |
| `frontend/src/lib/proxy.ts` | `proxyToBackend` (public) + `proxyToBackendWithUser` (signs the user into the identity token). Every backend call goes through `backendFetch` in `src/lib/backend.ts` |
| `frontend/src/types/index.ts` | Domain interfaces: `ExtractedProfile`, `ExperienceRecord`, `TailoringListItem`, etc. |
| `frontend/src/app/(dashboard)/dashboard/layout.tsx` | Dashboard shell |
| `frontend/src/components/ClientWrapper.tsx` | SessionProvider + ThemeProvider |
| `frontend/src/components/profile/ProfileSidebar.tsx` | Shared sidebar for `/dashboard/profile` and `/u/[slug]` |
| `backend/app/main.py` | FastAPI app factory |
| `backend/app/config.py` | Pydantic Settings (env vars) |
| `backend/app/clients/llm_client.py` | OpenAI SDK wrapper (configurable `LLM_BASE_URL`) |
| `backend/app/clients/llm_registry.py` | Per-task model routing from a **required** registry file — `llm_models.dev.json` when `ENVIRONMENT=local`, `llm_models.json` in staging/production (providers → models → defaults/tasks); `resolve_llm(task)`; local-only `LLM_DEFAULT_<KIND>` / `LLM_TASK_<TASK>` overrides via env/.env; validates routing, env vars and pricing at startup. `LLM_MODEL` is retired |
| `backend/app/core/llm_tasks.py` | `TaskName` (one per LLM call site) and `TaskKind` (`generative` / `system_one`) |
| `backend/app/clients/jev_client.py` | The only client for TypeSafe's System One API (Jev): choice/score questions, retries, typed errors. Used by the app (via `resolve_llm`, adapter `jev`) and the eval harness; never duplicate it |
| `backend/evals/` | Eval harness (`uv run python -m evals run|report`; see `backend/evals/README.md`): compares models per task on frozen inputs and label sets, with an opt-in spend cap |
| `backend/app/clients/storage_client.py` | Storage abstraction — `AzureStorageClient` / `S3StorageClient` |
| `backend/app/models/database.py` | SQLAlchemy ORM: `User`, `AuthIdentity`, `UserProfile`, `UserIntegration`, `ExperienceSource`, `Job`, `Tailoring`, `LlmTriggerLog`, `TailoringDebugLog` |
| `backend/app/api/experience.py` | ExperienceSource CRUD, GitHub enrichment, SSE processing stream |
| `backend/app/api/tailorings.py` | Tailoring CRUD, SSE generation stream, sharing, Notion export |
| `backend/app/api/admin.py` | Admin user management — `require_admin()` dependency, approve/revoke |
| `backend/app/services/experience_processor.py` | Text extraction (PDF/DOCX/TXT) + background processing |
| `backend/app/services/letter_generator.py` | LLM letter generation — profile formatting, ranked match rendering (`tailoring_generator.py` is a compat stub) |
| `backend/app/services/requirement_matcher.py` | Scores job requirements against candidate experience (STRONG/PARTIAL) |
| `backend/app/services/profile_extractor.py` | LLM profile extraction, bullet post-processing |
| `backend/app/prompts/profile_extraction.py` | Profile extraction prompt + temperature |
| `backend/app/core/scraper.py` | Playwright job page extraction |
| `backend/app/core/deps_user.py` | `get_current_user` FastAPI dep — upserts User from the verified token's claims (`sub`, `email`, `name`, `picture`) |

---

## Data Models

**SQLAlchemy ORM (`backend/app/models/database.py`):**

- `User` — `id` (UUID), `email` (nullable — cleared on delete tombstone), `name` (nullable), `status` (pending/approved), `is_admin`, `created_at`, `updated_at`, `deleted_at` (nullable — set on account deletion; PII cleared, row kept as tombstone). No auth or profile fields — those live in dedicated tables.

- `AuthIdentity` — `id`, `user_id` (FK → users CASCADE), `provider` (varchar 50 — `"google"` now; future: `"linkedin"`, `"magic_link"`), `subject` (google_sub for google; email for magic_link), `email` (provider-supplied at auth time), `connected_at`, `updated_at`; UNIQUE `(provider, subject)`. Replaces `users.google_sub`.

- `UserProfile` — `id`, `user_id` (FK → users CASCADE, UNIQUE — 1:1), `preferred_first_name`, `preferred_last_name`, `pronouns`, `avatar_url`, `username_slug` (UNIQUE nullable, indexed), `profile_public` (bool, default false), `communication_email` (future: digest email), `created_at`, `updated_at`. Loaded via `lazy="selectin"` — always co-loaded with User.

- `UserIntegration` — `id`, `user_id` (FK → users CASCADE, indexed), `provider` (varchar 50 — `"notion"` now; future: `"github"`, `"jira"`), `credentials` (Text — `{access_token, ...}`, never exposed in API, encrypted at rest via `EncryptedJSON` Fernet; set `FIELD_ENCRYPTION_KEY` in env — see `backend/app/core/crypto.py`), `provider_metadata` (JSONB — `{workspace_id, workspace_name, bot_id, parent_page_id}` for Notion), `connected_at`, `updated_at`; UNIQUE `(user_id, provider)`. Replaces all `notion_*` fields on User. Loaded via `lazy="selectin"`.

- `ExperienceSource` — `id`, `user_id` (FK → users CASCADE, indexed), `source_type` (varchar 30 — `"resume"` | `"github"` | future surfaces), `connection_status` (connected/disconnected/error), `sync_status` (idle/syncing/error), `last_synced_at` (timestamptz, nullable), `last_requested_at` (timestamptz, nullable — cooldown anchor), `error_message` (nullable), `config` (JSONB — surface connection config: `{storage_key, filename}` for resume; `{username}` for github), `source_data` (JSONB — pipeline artifacts: `{extracted, raw_text, corrections}` for resume; `{repos, repo_details, extracted}` for github), `created_at`, `updated_at`; UNIQUE `(user_id, source_type)`. Replaces the monolithic `experiences` table. Profile dict assembled on demand via `sources_to_profile_dict()` in `profile_formatter.py`.

- `Job` — `id`, `user_id` (FK), `job_url`, `extracted_job` (JSON), `created_at`; one-to-many with `JobChunk`

- `Tailoring` — `id`, `user_id` (FK), `job_id` (FK), `model` (LLM model name), `generated_output` (markdown), `generation_status` (pending/generating/ready/error), `generation_stage`, `generation_error`, `generation_started_at`, `generated_at`, `last_regenerated_at`, `enrichment_status` (pending/complete), `profile_snapshot` (formatted profile string passed to LLM — for debug), telemetry (`generation_duration_ms`, `chunk_batch_count`, `chunk_error_count`), sharing (`letter_public`, `posting_public`, `public_slug`), Notion export fields, `created_at`

- `ExperienceGroup` — `id`, `user_id` (FK → users.id, CASCADE on user delete), `group_type` (role/project/repository/education/custom), `name`, `start_date`, `end_date`, `location`, `type_meta` (JSONB, type-specific fields), `source_type`, `source_ref`, `created_at`, `updated_at`

- `ExperienceClaim` — `id`, `user_id` (FK → users.id, CASCADE on user delete), `group_id` (FK → experience_groups, nullable, SET NULL on group delete), `source_type`, `source_ref`, `claim_type` (work_experience/skill/project/education/other), `content`, `group_key` (deprecated — kept until group_id backfill), `date_range`, `technologies` (JSON), `confidence` (high/medium/low), `status` (active/archived), `provenance_url`, `provenance_label`, `tags` (JSON), `chunk_metadata` (JSON), `position`, `embedding` (vector 1536), `embedding_model`, `created_at`, `updated_at`

- `LlmTriggerLog` — tracks LLM events per user for rate limiting; `event_type` (`tailoring_create`, `tailoring_regen`), `user_id`, `created_at`

- `TailoringDebugLog` — schema-only scaffold for future LLM telemetry (Level 3); no data written yet

**Relationships:** `User` → one `UserProfile` (selectin), many `AuthIdentity`, many `UserIntegration` (selectin), many `ExperienceSource` (selectin), many `Tailorings`, many `ExperienceClaim`, many `ExperienceGroup`; `ExperienceGroup` → many `ExperienceClaim`; `Tailoring` → one `Job`; `Job` → many `JobChunk`

**Profile assembly:** `sources_to_profile_dict(user.experience_sources)` assembles the legacy `{resume, github, corrections}` dict used by `format_sourced_profile()` and all LLM calls. Call sites do not need to know which `ExperienceSource` row holds which data.

**Identity lookup pattern:** the token's `sub` claim = google_sub. Backend looks up `AuthIdentity(provider="google", subject=sub)` → loads `user`. Frontend/header contract unchanged.

---

## Domain Concepts

- **Experience**: A user's professional background (resume upload, GitHub, manual input). Reusable across all Tailorings.
- **Experience Claim** (`ExperienceClaim`): The atomic unit of experience — one row per bullet, skill, project, or education entry. Has a `group_id` FK to an `ExperienceGroup` (null = ungrouped/standalone). URL segment: `/claims`.
- **Experience Group** (`ExperienceGroup`): Parent container for related claims. Types: role, project, repository, education, custom. Groups are context only — not embedded; their data is prepended to the LLM prompt when a grouped claim is retrieved.
- **Tailoring**: An AI-generated, role-specific document derived from Experience + a job description. Persisted, viewable, regeneratable.
- **Dashboard** (`/dashboard`): The authenticated workspace. This route is a stable product surface — do not remove or rename it.

---

## Design System

Tailwind uses CSS variable tokens. Use these classes — not arbitrary values:

| Token group | Classes |
|-------------|---------|
| Brand | `brand-primary`, `brand-secondary`, `brand-accent` |
| Surfaces | `surface-base`, `surface-elevated`, `surface-overlay`, `surface-sunken`, `surface-border` |
| Text | `text-primary`, `text-secondary`, `text-tertiary`, `text-disabled`, `text-inverse`, `text-link` |
| Borders | `border-default`, `border-subtle`, `border-strong`, `border-focus` |
| States | `success`, `warning`, `error`, `info` (each has a `-bg` variant) |

The old `shark-*`, `concrete-*`, `gold-*` scales are commented out — do not use them.

Tone: structured, professional, clean. Favor whitespace. Strong typographic hierarchy. Subtle shadows over heavy borders.

---

## Cloud Portability

The app is **currently deployed on Azure** but is designed to switch providers with minimal code changes. Preserve this when making changes.

**What this means in practice:**
- App code must not import Azure or AWS SDKs directly — always go through the abstraction layer
- `StorageClient` (`backend/app/clients/storage_client.py`) is the storage abstraction; `AzureStorageClient` and `S3StorageClient` are the implementations. Add new providers here, not inline.
- Provider is selected at runtime via `STORAGE_PROVIDER` env var (`"azure"` or `"aws"`)
- Both `boto3` and `azure-storage-blob` are kept as dependencies so the same Docker image runs on either cloud
- The LLM client is already cloud-agnostic: OpenAI SDK with configurable `LLM_BASE_URL` works with OpenAI, Azure AI Foundry, Ollama, and any OpenAI-compatible endpoint
- Use **neutral naming** in API contracts and internal code — `storage_key` not `s3_key`, `storage_provider` not `azure_provider`

**What is intentionally provider-specific:**
- `infra/providers/azure/` — Terraform and bootstrap docs are expected to be Azure-specific
- `infra/providers/aws/` — kept for reference if switching back
- Azure-specific env vars (`AZURE_STORAGE_CONNECTION_STRING`, etc.) are implementation details behind the abstraction

**Never do:**
- Delete a storage provider implementation to "clean up" — keep both S3 and Azure clients
- Import `azure.*` or `boto3` directly in app code outside of `clients/storage_*.py`
- Use cloud-specific terminology in shared API contracts or DB fields

---

## Constraints

**Never do:**
- Remove or rename `/dashboard` route
- Move auth checks into client-only logic — session validation belongs in server components/middleware
- Add Prisma — the backend already uses SQLAlchemy
- Introduce new npm/pip packages without necessity
- Flatten the `(marketing)` / `(auth)` / `(dashboard)` route group structure
- Use the old `shark-*` / `concrete-*` / `gold-*` color tokens

**Server vs Client components:**
- Server components are default in the App Router
- Only add `"use client"` for hooks, event handlers, or browser APIs
- Do not use global client-side state for things that can live in server state

**Naming:**
- Keep names domain-aligned: `TailoringCard`, `ExperienceSection`, `GenerateTailoringAction`
- Avoid: `DataItem`, `HelperThing`, `JobStuff`

---

## Infrastructure

Terraform, in two repos. **Never run `terraform apply` or `destroy` in `infra/providers/azure/`** (legacy, kept until the old state is retired).

- **`sic-platform` repo** (sibling checkout, private): the shared platform stack (`platform/`), the reusable `modules/project`, shared `BOOTSTRAP.md`, `scripts/new-project-db.sh`, and the framework docs (`docs/platform-framework.md`: design, naming, capacity, contract).
- **This repo, `infra/project/`**: Tailord's own stack. One `module "project"` call plus Tailord-specific settings (env vars, secret names, alerts). State key `tailord.tfstate` in `sicplatformtfstate`. Project-specific manual steps are in `infra/project/BOOTSTRAP.md`; shared ones in `sic-platform/BOOTSTRAP.md`.

Run from `infra/project/` with `TF_VAR_subscription_id`, `TF_VAR_admin_object_id`, `TF_VAR_ci_principal_object_id` set (never committed): `terraform init && terraform plan`. The user runs `apply`.

Rules: projects only *add* (their own database, role assignments for their own identities); they never change platform-owned resources. Shared resources are found by their fixed names, not remote state. Terraform never holds a secret value (vault contents are set by hand or script). CI owns the app image, revision suffix and traffic split, which the module ignores.

| Resource | Detail |
|----------|--------|
| Frontend | Cloudflare Workers (OpenNext), custom domains `tailord.app` / `staging.tailord.app`; deployed by `wrangler`, not Terraform |
| Backend | Container Apps `tailord-api-prod` / `tailord-api-stg` in `sic-tailord`, internal ingress, reached through a Cloudflare Tunnel (`platform-tunnel-*` in `sic-platform`) |
| Migrations | Container Apps jobs `tailord-migrate-prod` / `-stg`, run by the deploy workflow before each backend deploy |
| Registry | Shared ACR `sicplatformacr` (repo `tailord-api`) |
| Database | Shared Postgres `sic-platform-pg`; databases `tailord_prod`, `tailord_staging` (created by this stack; the role by script) |
| LLM | Shared Foundry `sic-platform-foundry` (deployments owned by the platform stack) |
| Storage | `tailordprod`, `tailordstaging` in `sic-tailord` |
| Secrets | Key Vaults `sic-tailord-kv-prod` / `-stg` (no env prefix on secret names) |
| Identity | `tailord-id-prod` / `-stg` |
| Alerts | Per-app metric and log alerts and a failure-anomalies detector, defined by the module, sent to `platform-alerts` |
| Deploy workflow | `.github/workflows/deploy-azure.yml` |

Backend port: **8000** (internal ingress only). **Legacy: AWS** (`infra/providers/aws/`) is not active, kept for reference.
