"""
Top-level conftest: settings injection and factory helpers only.

Database fixtures live in tests/integration/conftest.py so that unit
tests never touch a database connection.
"""

import os
from pathlib import Path

# Resolve test DB URL before app modules are imported
_TEST_DB_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://app:app@localhost:5432/app_test",
)
os.environ.setdefault("DATABASE_URL", _TEST_DB_URL)

from app.clients import llm_registry  # noqa: E402
from app.config import settings  # noqa: E402

# Inject test secrets into the settings singleton
settings.api_key = "test-key"
# Tests route LLM calls through a fixed registry, never the developer's own llm_models.json.
settings.llm_registry_path = os.path.join(os.path.dirname(__file__), "llm_models.test.json")

# LLM_DEFAULT_* / LLM_TASK_* from a developer's shell or backend/.env name models the test
# registry does not have. Hidden here, not in a fixture: session-scoped fixtures load the
# registry first. A test that sets its own overrides still sees them.
for _var in list(os.environ):
    if _var.startswith(("LLM_DEFAULT_", "LLM_TASK_")):
        del os.environ[_var]
_DEVELOPERS_ENV = Path(__file__).resolve().parents[1] / ".env"
_read_env_file = llm_registry.dotenv_values


def _read_all_but_developers_env(path, *args, **kwargs):
    if Path(path).resolve() == _DEVELOPERS_ENV:
        return {}
    return _read_env_file(path, *args, **kwargs)


llm_registry.dotenv_values = _read_all_but_developers_env
settings.notion_client_id = "test-notion-client-id"
settings.notion_client_secret = "test-notion-client-secret"

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_llm_caches():
    """Registry and client caches are process-global; isolate every test from them."""
    from app.clients.llm_client import reset_llm_caches

    reset_llm_caches()
    yield
    reset_llm_caches()


@pytest.fixture(autouse=True)
def _combined_scoring_unless_asked(monkeypatch):
    """The app defaults to split scoring. Most scoring tests predate it and drive the combined
    path with a mocked model, so tests state "split" themselves where they mean it."""
    monkeypatch.setattr(settings, "scoring_pipeline", "combined")
    # Likewise for job bounds, whose default is "chunks": these tests mock the anchor detector.
    monkeypatch.setattr(settings, "job_bounds_mode", "anchors")


# ---------------------------------------------------------------------------
# Auth header constants (used by both unit and integration tests)
# ---------------------------------------------------------------------------

TEST_GOOGLE_SUB = "test-google-sub"
ADMIN_GOOGLE_SUB = "admin-google-sub"


def make_token(sub=None, email="", name=None, secret="test-key", expires_in=86400, **claims):
    """Signed identity token as the frontend would send it. sub=None makes a public-route token."""
    import time

    import jwt

    from app.auth import TOKEN_AUDIENCE, TOKEN_ISSUER

    now = int(time.time())
    payload = {"iss": TOKEN_ISSUER, "aud": TOKEN_AUDIENCE, "iat": now, "exp": now + expires_in}
    if sub:
        payload["sub"] = sub
    if email:
        payload["email"] = email
    if name:
        payload["name"] = name
    payload.update(claims)
    return jwt.encode(payload, secret, algorithm="HS256")


def auth_headers(sub=None, email="", name=None, **kwargs):
    return {"Authorization": f"Bearer {make_token(sub, email, name, **kwargs)}"}


AUTH_HEADERS = auth_headers(TEST_GOOGLE_SUB, "test@example.com", "Test User")
ADMIN_AUTH_HEADERS = auth_headers(ADMIN_GOOGLE_SUB, "admin@example.com", "Admin User")
API_HEADERS = auth_headers()  # for public endpoints (no user required)


# ---------------------------------------------------------------------------
# Factory helpers (plain functions — call with a db session from a fixture)
# ---------------------------------------------------------------------------


def make_user(db, google_sub=TEST_GOOGLE_SUB, status="approved", username_slug=None, **kwargs):
    from app.models.database import AuthIdentity, User, UserProfile

    user = User(
        email=f"{google_sub}@example.com",
        status=status,
        **kwargs,
    )
    db.add(user)
    db.flush()  # get id before creating dependents

    profile = UserProfile(
        user_id=user.id,
        username_slug=username_slug or google_sub[:20],
    )
    db.add(profile)

    identity = AuthIdentity(
        user_id=user.id,
        provider="google",
        subject=google_sub,
        email=f"{google_sub}@example.com",
    )
    db.add(identity)

    db.commit()
    db.refresh(user)
    return user


def make_job(db, user, extracted_job=None, job_url=None, source_type="url"):
    from app.models.database import Job

    job = Job(
        user_id=user.id,
        job_url=job_url or "https://example.com/job",
        extracted_job=extracted_job or {"title": "Engineer", "company": "Acme"},
        source_type=source_type,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def make_tailoring(db, user, job, **kwargs):
    from app.models.database import Tailoring

    defaults = {
        "generated_output": "# Letter\n\nContent here.",
        "generation_status": "ready",
    }
    defaults.update(kwargs)
    tailoring = Tailoring(user_id=user.id, job_id=job.id, **defaults)
    db.add(tailoring)
    db.commit()
    db.refresh(tailoring)
    return tailoring


def make_chunk(db, job, position=0, **kwargs):
    from app.models.database import JobChunk

    defaults = {
        "chunk_type": "requirement",
        "content": "Experience with Python",
        "position": position,
        "section": "Requirements",
        "should_render": True,
    }
    defaults.update(kwargs)
    chunk = JobChunk(job_id=job.id, **defaults)
    db.add(chunk)
    db.commit()
    db.refresh(chunk)
    return chunk


def make_experience_source(db, user, source_type="resume", **kwargs):
    from datetime import datetime, timezone

    from app.models.database import ExperienceSource

    now = datetime.now(timezone.utc)
    defaults: dict = {
        "connection_status": "connected",
        "sync_status": "idle",
        "created_at": now,
        "updated_at": now,
    }
    if source_type == "resume" and "source_data" not in kwargs:
        defaults["source_data"] = {"extracted": {"work_experience": [{"title": "Engineer"}]}}
    defaults.update(kwargs)
    src = ExperienceSource(user_id=user.id, source_type=source_type, **defaults)
    db.add(src)
    db.commit()
    db.refresh(src)
    return src


# Backward-compat alias used by existing tests
def make_experience(db, user, **kwargs):
    return make_experience_source(db, user, source_type="resume", **kwargs)


def make_llm_usage_log(db, user, n=1, event_type="tailoring_create"):
    from app.models.database import LlmUsageLog

    logs = []
    for _ in range(n):
        log = LlmUsageLog(user_id=user.id, event_type=event_type)
        db.add(log)
        logs.append(log)
    db.commit()
    return logs


make_llm_trigger_log = make_llm_usage_log  # backward compat alias


def make_group(db, user, group_type="role", name="Acme Corp", **kwargs):
    from app.models.database import ExperienceGroup

    group = ExperienceGroup(
        user_id=user.id,
        group_type=group_type,
        name=name,
        source_type="resume",
        **kwargs,
    )
    db.add(group)
    db.commit()
    db.refresh(group)
    return group


def make_claim(
    db,
    user,
    group=None,
    claim_type="work_experience",
    content="Built and shipped a feature end-to-end.",
    **kwargs,
):
    from app.models.database import ExperienceClaim

    claim = ExperienceClaim(
        user_id=user.id,
        group_id=group.id if group else None,
        source_type=kwargs.pop("source_type", "resume"),
        claim_type=claim_type,
        content=content,
        confidence="high",
        status="active",
        position=kwargs.pop("position", 0),
        **kwargs,
    )
    db.add(claim)
    db.commit()
    db.refresh(claim)
    return claim
