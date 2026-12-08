import os
from pathlib import Path

from dotenv import load_dotenv
from groq import Groq

from backend.app.services.agent.prompt_builder import build_messages
from backend.app.services.agent.tokenization import count_tokens

ROOT = Path(__file__).resolve().parents[2]

load_dotenv(ROOT / "backend" / ".env", override=True)

client = Groq(api_key=os.environ["GROQ_API_KEY"])

MODEL = os.environ["GROQ_MODEL"]
ENCODING = "o200k_harmony"

sample_evidence = (
    "[S1]\n"
    "Title: Synthetic test paper\n"
    "Abstract: This is synthetic evidence for token measurement."
)

cases = [
    (
        "Short question, no evidence",
        "What are diffusion policies?",
        "",
    ),
    (
        "Long question, no evidence",
        (
            "What are the limitations of diffusion policies "
            "in robotic manipulation, particularly regarding "
            "generalization, computational efficiency and fine-tuning?"
        ),
        "",
    ),
    (
        "Short evidence",
        "What are diffusion policies?",
        sample_evidence,
    ),
    (
        "Long evidence",
        "What are diffusion policies?",
        "\n\n".join([sample_evidence] * 20),
    ),
]

print("Model:", MODEL)
print("Encoding:", ENCODING)

for name, query, evidence in cases:
    messages = build_messages(query, evidence)

    local_tokens = sum(
        count_tokens(message["content"], ENCODING) for message in messages
    )

    response = client.chat.completions.create(
        model=MODEL,
        messages=messages,
        reasoning_effort="low",
        temperature=0.2,
        max_completion_tokens=512,
    )

    api_tokens = response.usage.prompt_tokens

    print(f"\n--- {name} ---")
    print("Local tokens:", local_tokens)
    print("API tokens:", api_tokens)
    print("Overhead:", api_tokens - local_tokens)
    print("Finish reason:", response.choices[0].finish_reason)

    if not evidence:
        print("Answer:", response.choices[0].message.content)
