from dataclasses import dataclass


@dataclass(frozen=True)
class ModelConfig:
    provider: str
    model_name: str
    encoding_name: str
    context_window: int
    max_completion_tokens: int
    formatting_allowance: int
    reasoning_effort: str
    temperature: float
    evidence_cap: int | None


GROQ_GPT_OSS_120B = ModelConfig(
    provider="groq",
    model_name="openai/gpt-oss-120b",
    encoding_name="o200k_harmony",
    context_window=131072,
    max_completion_tokens=2048,
    formatting_allowance=300,
    reasoning_effort="low",
    temperature=0.2,
    evidence_cap=None,
)
