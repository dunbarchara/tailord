import threading
from dataclasses import dataclass
from types import SimpleNamespace

import structlog
from openai import OpenAI

from app.clients.jev_client import JevClient
from app.clients.llm_registry import (
    ModelSpec,
    Registry,
    get_registry,
    reset_registry,
    resolve_spec,
    validate_registry,
)
from app.config import settings
from app.core.llm_tasks import TaskName

logger = structlog.get_logger(__name__)

# Hard ceiling on any single LLM call. Background tasks run in a thread with no
# external cancellation mechanism, so without this they can hang indefinitely if
# the endpoint is slow or unreachable.
LLM_TIMEOUT_SECONDS = 120


@dataclass(frozen=True)
class ResolvedLLM:
    """The client and model id to use for one task, plus the spec it came from."""

    # OpenAI-compatible for adapter "openai_compat"; JevClient for adapter "jev".
    client: OpenAI | JevClient
    model: str
    spec: ModelSpec
    task: TaskName | None = None


def validate_llm_config() -> None:
    """Fail startup unless llm_models.json is present, valid, and fully routable."""
    if settings.llm_model_deprecated or settings.llm_api_version_deprecated:
        logger.warning(
            "llm_legacy_env_ignored",
            detail="LLM_MODEL / LLM_API_VERSION are no longer read; "
            "configure models and providers in llm_models.json",
        )
    errors, warnings = validate_registry(get_registry())
    for warning in warnings:
        logger.warning("llm_registry_warning", detail=warning)
    if errors:
        raise RuntimeError("Invalid LLM model configuration:\n  - " + "\n  - ".join(errors))


def _build_client(spec: ModelSpec) -> OpenAI | JevClient:
    """
    Build the client for a model spec, by adapter.

    Adapter "jev" (TypeSafe System One): JevClient with the provider's API key.

    Adapter "openai_compat": an OpenAI-compatible client. Three modes:

    1. Azure AI Foundry + Managed Identity (auth="managed_identity"):
       Uses DefaultAzureCredential with the ai.azure.com scope — no api_version needed.

    2. OpenAI / Azure AI Foundry with explicit key (auth="api_key"):
       Standard OpenAI client with configurable base_url.

    3. Local model (Ollama, LM Studio, etc.):
       base_url set to a local endpoint, API key omitted or a placeholder.
    """
    if spec.adapter == "jev":
        if not spec.api_key:
            raise RuntimeError(
                f"model '{spec.name}': API key env var {spec.api_key_env} is not set"
            )
        return JevClient(spec.api_key, spec.base_url, timeout=LLM_TIMEOUT_SECONDS)

    if spec.auth == "managed_identity":
        from azure.identity import DefaultAzureCredential, get_bearer_token_provider

        token_provider = get_bearer_token_provider(
            DefaultAzureCredential(),
            "https://ai.azure.com/.default",
        )
        logger.debug(
            "llm_client_built",
            mode="managed_identity",
            model_name=spec.name,
            base_url=spec.base_url,
            model=spec.model,
            timeout=LLM_TIMEOUT_SECONDS,
        )
        return OpenAI(
            api_key=token_provider,
            base_url=spec.base_url,
            timeout=LLM_TIMEOUT_SECONDS,
        )

    logger.debug(
        "llm_client_built",
        mode="api_key",
        model_name=spec.name,
        base_url=spec.base_url or "(openai default)",
        model=spec.model,
        api_version=spec.api_version or "(none)",
        timeout=LLM_TIMEOUT_SECONDS,
    )
    return OpenAI(
        api_key=spec.api_key or "local-dev",
        base_url=spec.base_url or None,
        timeout=LLM_TIMEOUT_SECONDS,
        default_query={"api-version": spec.api_version} if spec.api_version else {},
    )


# One client per distinct connection (adapter + endpoint + auth + key), shared across
# threads and across models served by the same provider. OpenAI clients are thread-safe
# and stateless per call (every request carries its full message list), and sharing one
# reuses the HTTP connection pool and, under managed identity, the cached bearer token.
# Keying on the connection (not the model name) also keeps per-user registries, if they
# are ever added, from colliding. Rotating a key requires a process restart.
_clients: dict[tuple, OpenAI | JevClient] = {}
_clients_lock = threading.Lock()


def _client_for(spec: ModelSpec) -> OpenAI | JevClient:
    key = spec.connection_key()
    client = _clients.get(key)
    if client is None:
        with _clients_lock:
            client = _clients.get(key)
            if client is None:
                client = _build_client(spec)
                _clients[key] = client
    return client


def _with_request_settings(client: OpenAI, spec: ModelSpec):
    """The client as this registry entry uses it: its reasoning effort added to every chat
    request, and temperature removed if it does not take one. Done here so that no call site
    can forget; an entry with neither setting gets the plain client."""
    if spec.reasoning_effort is None and spec.temperature:
        return client

    def adjusted(call):
        def create(**kwargs):
            if not spec.temperature:
                kwargs.pop("temperature", None)
            if spec.reasoning_effort is not None:
                kwargs["reasoning_effort"] = spec.reasoning_effort
            return call(**kwargs)

        return create

    return SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(
                create=lambda **kw: adjusted(client.chat.completions.create)(**kw)
            )
        ),
        beta=SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    parse=lambda **kw: adjusted(client.beta.chat.completions.parse)(**kw)
                )
            )
        ),
    )


def _resolved(spec: ModelSpec, task: TaskName | None) -> ResolvedLLM:
    client = _client_for(spec)
    if spec.adapter != "jev":
        client = _with_request_settings(client, spec)
    return ResolvedLLM(client=client, model=spec.model, spec=spec, task=task)


def resolve_llm(task: TaskName, registry: Registry | None = None) -> ResolvedLLM:
    """Resolve the client and model id for a task via llm_models.json."""
    return _resolved(resolve_spec(task, registry), task)


def resolve_model(name: str, registry: Registry | None = None) -> ResolvedLLM:
    """Resolve a registry model by name, outside any task (the eval harness benchmarks
    models the registry does not route anything to)."""
    spec = (registry or get_registry()).models.get(name)
    if spec is None:
        raise LookupError(f"model '{name}' is not in the registry")
    return _resolved(spec, None)


def reset_llm_caches() -> None:
    """Drop cached registry and clients (tests, or after changing settings)."""
    with _clients_lock:
        _clients.clear()
    reset_registry()
