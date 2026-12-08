import os
from pathlib import Path

from dotenv import load_dotenv
from groq import Groq

from backend.app.services.agent.model_config import (
    GROQ_GPT_OSS_120B,
)
from backend.app.services.agent.prompt_builder import build_messages
from backend.app.services.agent.response_schema import ResearchAnswer
from backend.app.services.agent.tokenization import count_tokens

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / "backend" / ".env", override=True)

config = GROQ_GPT_OSS_120B
client = Groq(api_key=os.environ["GROQ_API_KEY"])

schema = ResearchAnswer.model_json_schema()

evidence = """
[S1]
Paper ID: synthetic-001
Title: Synthetic tactile feedback experiment
Abstract: In a simulated robotic assembly experiment,
adding tactile feedback increased task success from
42.7% to 59.0%. Training costs were not measured.
""".strip()

cases = [
    (
        "Sufficient evidence",
        "How did tactile feedback affect simulated assembly success?",
        evidence,
    ),
    (
        "Partial evidence",
        ("How did tactile feedback affect assembly success and training costs?"),
        evidence,
    ),
    (
        "No evidence",
        "How did tactile feedback affect assembly success?",
        "",
    ),
]

for name, query, context in cases:
    messages = build_messages(query, context)

    local_tokens = sum(
        count_tokens(
            message["content"],
            config.encoding_name,
        )
        for message in messages
    )

    response = client.chat.completions.create(
        model=config.model_name,
        messages=messages,
        reasoning_effort=config.reasoning_effort,
        temperature=config.temperature,
        max_completion_tokens=config.max_completion_tokens,
        response_format={
            "type": "json_schema",
            "json_schema": {
                "name": "research_answer",
                "strict": True,
                "schema": schema,
            },
        },
    )

    choice = response.choices[0]
    api_tokens = response.usage.prompt_tokens

    print(f"\n--- {name} ---")
    print("Local tokens:", local_tokens)
    print("API tokens:", api_tokens)
    print("Overhead:", api_tokens - local_tokens)
    print("Completion tokens:", response.usage.completion_tokens)
    print("Finish reason:", choice.finish_reason)
    print("Raw response:", choice.message.content)

    if choice.finish_reason != "stop" or not choice.message.content:
        print("Incomplete response")
        continue

    answer = ResearchAnswer.model_validate_json(choice.message.content)

    print("\nValidated response:")
    print(answer.model_dump_json(indent=2))
