"""The routing committed for production and local development (planning/results/model-comparison.md)."""

import pytest

from app.clients.llm_registry import DEV_REGISTRY_PATH, PROD_REGISTRY_PATH, load_registry
from app.core.llm_tasks import TaskKind, TaskName, task_kind

GENERATIVE = [t for t in TaskName if task_kind(t) == TaskKind.GENERATIVE]


@pytest.mark.parametrize("task", GENERATIVE)
def test_production_runs_terra_with_more_effort_for_job_bounds(task, monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "https://example.invalid/openai/v1/")
    spec = load_registry(PROD_REGISTRY_PATH).spec_for(task)
    expected = "medium" if task == TaskName.JOB_BOUNDS else "none"
    assert (spec.model, spec.reasoning_effort) == ("gpt-6.1-terra", expected)
    # With reasoning on, the model refuses temperature.
    assert spec.temperature == (expected == "none")


@pytest.mark.parametrize("task", GENERATIVE)
def test_local_development_defaults_to_luna(task):
    spec = load_registry(DEV_REGISTRY_PATH).spec_for(task)
    assert (spec.model, spec.reasoning_effort, spec.temperature) == ("gpt-6-luna", "low", False)
