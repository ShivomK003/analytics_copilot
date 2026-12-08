from dataclasses import FrozenInstanceError, replace

import pytest

from backend.app.services.agent.context_budget import (
    calculate_evidence_budget,
)
from backend.app.services.agent.model_config import (
    GROQ_GPT_OSS_120B,
    ModelConfig,
)
from backend.app.services.agent.tokenization import count_tokens


def test_model_config_instance():
    assert isinstance(GROQ_GPT_OSS_120B, ModelConfig)


@pytest.mark.parametrize(
    "field, expected",
    [
        ("provider", "groq"),
        ("model_name", "openai/gpt-oss-120b"),
        ("encoding_name", "o200k_harmony"),
        ("context_window", 131072),
        ("max_completion_tokens", 2048),
        ("formatting_allowance", 300),
        ("reasoning_effort", "low"),
        ("temperature", 0.2),
        ("evidence_cap", None),
    ],
)
def test_default_configuration(field, expected):
    assert getattr(GROQ_GPT_OSS_120B, field) == expected


def test_configuration_is_immutable():
    with pytest.raises(FrozenInstanceError):
        GROQ_GPT_OSS_120B.temperature = 0.5


def test_configuration_can_be_copied():
    modified = replace(
        GROQ_GPT_OSS_120B,
        temperature=0.5,
        evidence_cap=4000,
    )

    assert modified.temperature == 0.5
    assert modified.evidence_cap == 4000

    assert GROQ_GPT_OSS_120B.temperature == 0.2
    assert GROQ_GPT_OSS_120B.evidence_cap is None


def test_tokenizer_compatibility():
    tokens = count_tokens(
        "Diffusion policies for robotic manipulation",
        GROQ_GPT_OSS_120B.encoding_name,
    )

    assert tokens == 6


def test_context_budget_compatibility():
    config = GROQ_GPT_OSS_120B

    budget = calculate_evidence_budget(
        context_window=config.context_window,
        completion_budget=config.max_completion_tokens,
        fixed_prompt_tokens=246,
        formatting_allowance=config.formatting_allowance,
        evidence_cap=config.evidence_cap,
    )

    assert budget == 128478


def test_context_budget_with_evidence_cap():
    config = replace(
        GROQ_GPT_OSS_120B,
        evidence_cap=4000,
    )

    budget = calculate_evidence_budget(
        context_window=config.context_window,
        completion_budget=config.max_completion_tokens,
        fixed_prompt_tokens=246,
        formatting_allowance=config.formatting_allowance,
        evidence_cap=config.evidence_cap,
    )

    assert budget == 4000
