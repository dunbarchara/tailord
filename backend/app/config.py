from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # ── Environment ───────────────────────────────────────────────────────────
    environment: str = "local"  # local | staging | production
    log_level: str = "INFO"
    log_dir: str = "logs"

    # ── Auth ──────────────────────────────────────────────────────────────────
    # Shared secret the frontend signs its identity tokens with (Authorization: Bearer).
    api_key: str | None = None

    # ── Database ──────────────────────────────────────────────────────────────
    # Default matches docker-compose (user: app, pass: app, db: app).
    database_url: str = "postgresql+psycopg://app:app@localhost:5432/app"
    db_pool_recycle: int = 300  # seconds; recycle connections before Azure drops them
    # Per replica: at most db_pool_size + db_max_overflow connections. The shared Postgres
    # server allows ~35 for everyone, so each app's total (x replicas) must fit its budget.
    db_pool_size: int = 3
    db_max_overflow: int = 2
    db_statement_timeout_ms: int = 30000  # milliseconds; 0 = disabled

    # ── LLM ───────────────────────────────────────────────────────────────────
    # Which model serves which task is configured in llm_models.json (required; see
    # app/clients/llm_registry.py). llm_base_url / llm_api_key are the Foundry endpoint and
    # key; llm_models.json references them by env var name, and embeddings reuse them.
    # llm_registry_path overrides the default location (backend/llm_models.json).
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_registry_path: str | None = None
    # Retired: parsed only so a leftover .env / Terraform value produces a clear startup
    # warning instead of a settings error. Nothing reads these; use llm_models.json.
    llm_model_deprecated: str | None = Field(default=None, validation_alias="LLM_MODEL")
    llm_api_version_deprecated: str | None = Field(default=None, validation_alias="LLM_API_VERSION")

    # ── Embeddings ────────────────────────────────────────────────────────────
    # embedding_base_url: falls back to llm_base_url if unset, then OpenAI default.
    # Allows embeddings and chat to hit different endpoints (e.g. real OpenAI
    # for embeddings, local model for chat).
    # embedding_api_key: deliberately NOT falling back to llm_api_key. Keeping
    # these keys separate ensures the LLM key is never sent to an embedding
    # endpoint (or vice versa). In staging/production managed identity is used
    # and neither key is set. Locally, set this to a personal OpenAI key.
    embedding_model: str = "text-embedding-3-small"
    embedding_base_url: str | None = None
    embedding_api_key: str | None = None

    # ── Storage ───────────────────────────────────────────────────────────────
    # Switch providers by setting STORAGE_PROVIDER to "azure" or "aws".
    storage_provider: str = "azure"

    # Azure Blob Storage (active in staging and prod)
    # Production: set AZURE_STORAGE_ACCOUNT_NAME — Managed Identity handles auth.
    # Local dev: set AZURE_STORAGE_CONNECTION_STRING (Azurite) — takes priority over MI.
    azure_storage_account_name: str | None = None
    azure_storage_connection_string: str | None = None
    azure_storage_container: str = "uploads"

    # AWS S3 (inactive — kept so the codebase can switch providers without code
    # changes; see storage_aws.py and CLAUDE.md § Cloud Portability)
    aws_access_key_id: str | None = None
    aws_secret_access_key: str | None = None
    aws_region: str = "us-east-2"
    s3_uploads_bucket: str = "uploads"

    # ── Matching ──────────────────────────────────────────────────────────────
    # matching_mode: "vector" = cosine pre-selection → focused grouped context → LLM scores (default)
    #                "llm"    = full formatted profile passed to LLM scorer (legacy fallback)
    # vector_top_k: number of ExperienceClaim rows retrieved per JobChunk in vector mode.
    # chunk_scorer_concurrency: max parallel LLM/embedding calls during chunk scoring.
    matching_mode: str = "vector"
    # scoring_pipeline: how one requirement is scored in vector mode (llm mode is always
    # "combined"). "combined" = one generative call decides and writes; "split" = Jev decides,
    # then a generative model writes. A tailoring can choose its own at creation (debug option),
    # which then applies to all its rescoring.
    scoring_pipeline: Literal["combined", "split"] = "split"
    vector_top_k: int = 8
    chunk_scorer_concurrency: int = 8
    # Gap and partial follow-up questions asked at once. Kept low: they run beside the letter,
    # and the deployment has a tokens-per-minute limit. 1 asks them one at a time.
    gap_question_concurrency: int = 4
    # How the posting is cut out of a scraped page. "chunks" = the page is split first and the
    # model picks the first and last chunk; "anchors" (older) = the model quotes the first and
    # last words, which can cut inside a paragraph. Compared in planning/results/job_bounds.md.
    job_bounds_mode: Literal["anchors", "chunks"] = "chunks"

    # ── Claim deduplication ───────────────────────────────────────────────────
    # Cosine similarity threshold above which an incoming claim is considered a
    # duplicate of an existing active claim. Range [0, 1]; higher = stricter.
    claim_dedup_threshold: float = 0.92

    # ── GitHub App ────────────────────────────────────────────────────────────
    # Authentication uses Installation Access Tokens — not personal PATs.
    # Provide PEM content directly (staging/prod via Key Vault) or a file path (local dev).
    github_app_id: str | None = None
    github_app_private_key: str | None = None  # PEM content
    github_app_private_key_path: str | None = None  # Path to .pem file
    github_app_webhook_secret: str | None = None
    # Public slug used to construct the installation URL shown in the UI:
    # https://github.com/apps/{slug}/installations/new
    github_app_slug: str | None = None

    # ── Azure identity ─────────────────────────────────────────────────────────
    # User-assigned managed identity client ID. Set by Terraform via AZURE_CLIENT_ID.
    # Used by storage, LLM, and metrics clients in staging/production.
    azure_client_id: str | None = None

    # ── Observability / Tracing ───────────────────────────────────────────────
    # otel_endpoint: OTLP gRPC target for local Tempo (docker-compose).
    # applicationinsights_connection_string: injected by Terraform in staging/production.
    # amp_endpoint: OTLP HTTP base URL for Azure Managed Prometheus; OTel SDK appends /v1/metrics.
    otel_endpoint: str = "http://localhost:4317"
    applicationinsights_connection_string: str = ""
    amp_endpoint: str | None = None

    # ── Generation ────────────────────────────────────────────────────────────
    generation_stale_threshold_minutes: int = 30

    # ── Encryption ────────────────────────────────────────────────────────────
    # Fernet key for credentials at rest. Generate with:
    #   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    # Required in production. Unset = plaintext (warns at runtime; local dev only).
    field_encryption_key: str | None = None

    # ── Notion OAuth ──────────────────────────────────────────────────────────
    notion_client_id: str | None = None
    notion_client_secret: str | None = None
    notion_redirect_uri: str = "http://localhost:3000/api/auth/notion/callback"

    class Config:
        env_file = ".env"
        # .env also carries values that llm_models.json references by name (provider API
        # keys such as TYPESAFE_API_KEY, local LLM_TASK_* overrides). They are not Settings
        # fields, so unknown keys must be ignored rather than rejected.
        extra = "ignore"


settings = Settings()


def use_managed_identity() -> bool:
    """True when running in Azure with Managed Identity (no explicit API key set).
    Both LLM and embedding clients use this — the check is intentionally keyed on
    llm_api_key because in staging/production neither key is set and MI handles both.
    """
    return settings.environment in ("staging", "production") and not settings.llm_api_key
