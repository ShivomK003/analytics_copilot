import json
import os
from pathlib import Path
from pprint import pprint
from time import perf_counter

from dotenv import load_dotenv
from groq import Groq

from backend.app.services.agent.model_config import GROQ_GPT_OSS_120B
from backend.app.services.agent.research_service import research

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / "backend" / ".env", override=True)

client = Groq(api_key=os.environ["GROQ_API_KEY"])

query = "How can inference costs be reduced for large language models?"

start = perf_counter()

result = research(
    query=query,
    config=GROQ_GPT_OSS_120B,
    client=client,
    enable_verification=True,
)

elapsed = perf_counter() - start

print("\nRESEARCH QUESTION")
print(result["query"])

print("\nGENERATED ANSWER")
print(result["answer"].model_dump_json(indent=2))

print("\nSOURCE REGISTRY")
pprint(result["source_registry"])

print("\nRECOMMENDED PAPERS")
for paper in result["recommendations"]:
    print(f"- {paper['paper_id']}: {paper['title']}")

print("\nTOKEN BUDGET")
pprint(result["token_budget"])

print("\nCLAIM VERIFICATION")
print("-" * 60)

print(
    json.dumps(
        result["verification"],
        indent=2,
        ensure_ascii=False,
    )
)

print(f"\nEnd-to-end latency: {elapsed:.3f}s")
