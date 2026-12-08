import argparse
import json
import os
from pathlib import Path
from time import perf_counter, sleep
from types import SimpleNamespace
from unittest.mock import patch

from dotenv import load_dotenv
from groq import Groq

from backend.app.services.agent import research_service
from backend.app.services.agent.claim_verification import (
    VerificationPromptVersion,
    verify_claims,
)
from backend.app.services.agent.model_config import GROQ_GPT_OSS_120B
from experiments.agents.batch_verification_experiment import (
    aggregate_token_usage,
    calculate_latency_statistics,
)
from experiments.agents.nli_experiment import (
    ROOT,
    calculate_classification_metrics,
    calculate_verification_metrics,
)

CONFIG = GROQ_GPT_OSS_120B

RESULTS_DIR = ROOT / "evaluation" / "verification" / "results"

SNAPSHOT_PATH = RESULTS_DIR / "real_abstract_snapshot_v1.json"
VERIFICATION_PATH = RESULTS_DIR / "real_abstract_verification_v1.json"

REQUEST_DELAY = 30
BATCH_SIZE = 5

QUESTIONS = [
    "What are the limitations of diffusion policies in robotic manipulation?",
    "How do vision-language-action models improve robotic manipulation?",
    "What techniques reduce LLM inference costs?",
    "How does retrieval-augmented generation improve factual accuracy?",
    "What are the limitations of multi-agent LLM systems?",
]

VALID_LABELS = {
    "entailment",
    "contradiction",
    "neutral",
}


def save_json(data: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)

    temporary_path = path.with_suffix(".tmp")

    with temporary_path.open("w", encoding="utf-8") as file:
        json.dump(
            data,
            file,
            indent=2,
            ensure_ascii=False,
            allow_nan=False,
        )

    temporary_path.replace(path)


def load_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def extract_usage(response) -> dict:
    usage = response.usage

    if usage is None:
        return {
            "prompt_tokens": None,
            "completion_tokens": None,
            "total_tokens": None,
            "cached_tokens": None,
            "provider_timings": None,
        }

    prompt_details = getattr(usage, "prompt_tokens_details", None)

    return {
        "prompt_tokens": usage.prompt_tokens,
        "completion_tokens": usage.completion_tokens,
        "total_tokens": usage.total_tokens,
        "cached_tokens": getattr(prompt_details, "cached_tokens", None),
        "provider_timings": {
            key: getattr(usage, key, None)
            for key in (
                "queue_time",
                "prompt_time",
                "completion_time",
                "total_time",
            )
        },
    }


def collect_question(
    question_id: str,
    question: str,
    client: Groq,
) -> dict:
    timings = {
        "evidence_assembly_seconds": 0.0,
        "evidence_packing_seconds": 0.0,
        "synthesis_seconds": 0.0,
    }

    captured = {}
    api_calls = []

    original_assemble = research_service.assemble_evidence
    original_pack = research_service.build_evidence_context
    original_synthesize = research_service.synthesize_answer

    def timed_assemble(*args, **kwargs):
        start = perf_counter()

        result = original_assemble(*args, **kwargs)

        timings["evidence_assembly_seconds"] = perf_counter() - start

        return result

    def timed_pack(*args, **kwargs):
        start = perf_counter()

        result = original_pack(*args, **kwargs)

        timings["evidence_packing_seconds"] = perf_counter() - start

        captured["evidence_result"] = result

        return result

    def timed_synthesize(*args, **kwargs):
        start = perf_counter()

        result = original_synthesize(*args, **kwargs)

        timings["synthesis_seconds"] = perf_counter() - start

        return result

    def tracked_create(*args, **kwargs):
        start = perf_counter()

        response = client.chat.completions.create(*args, **kwargs)

        api_calls.append(
            {
                "latency_seconds": perf_counter() - start,
                **extract_usage(response),
            }
        )

        return response

    tracked_client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=tracked_create))
    )

    start = perf_counter()

    with (
        patch.object(
            research_service,
            "assemble_evidence",
            side_effect=timed_assemble,
        ),
        patch.object(
            research_service,
            "build_evidence_context",
            side_effect=timed_pack,
        ),
        patch.object(
            research_service,
            "synthesize_answer",
            side_effect=timed_synthesize,
        ),
    ):
        result = research_service.research(
            query=question,
            config=CONFIG,
            client=tracked_client,
        )

    timings["research_seconds"] = perf_counter() - start

    evidence_result = captured["evidence_result"]

    included_papers = evidence_result["primary"]["included_papers"]

    source_registry = result["source_registry"]

    papers_by_id = {paper["paper_id"]: paper for paper in included_papers}

    evidence = {}

    for source_id, metadata in source_registry.items():
        paper = papers_by_id[metadata["paper_id"]]

        evidence[source_id] = {
            **metadata,
            "abstract": paper["abstract"],
        }

    answer = result["answer"].model_dump(mode="json")

    cases = []

    for index, claim in enumerate(answer["claims"], start=1):
        cases.append(
            {
                "id": f"{question_id}_C{index}",
                "origin": "generated",
                "claim": claim["text"],
                "citations": claim["citations"],
                "expected_label": None,
            }
        )

    return {
        "question_id": question_id,
        "question": question,
        "answer": answer,
        "evidence": evidence,
        "cases": cases,
        "timings": timings,
        "token_budget": result["token_budget"],
        "synthesis_api_calls": api_calls,
    }


def collect_dataset(
    client: Groq,
    output_path: Path,
    request_delay: float,
    limit: int | None = None,
) -> dict:
    questions = QUESTIONS[:limit]

    if output_path.exists():
        raise FileExistsError(f"Snapshot already exists: {output_path}")

    snapshot = {
        "version": "real_abstract_v1",
        "model": CONFIG.model_name,
        "complete": False,
        "questions": [],
    }

    for index, question in enumerate(questions, start=1):
        question_id = f"Q{index:02d}"

        print(
            f"\n[{index}/{len(questions)}] {question}",
            flush=True,
        )

        record = collect_question(
            question_id=question_id,
            question=question,
            client=client,
        )

        snapshot["questions"].append(record)

        save_json(snapshot, output_path)

        print(
            f"Claims: {len(record['cases'])} | "
            f"Sources: {len(record['evidence'])} | "
            f"Research: "
            f"{record['timings']['research_seconds']:.2f}s | "
            f"Synthesis: "
            f"{record['timings']['synthesis_seconds']:.2f}s",
            flush=True,
        )

        if index < len(questions):
            sleep(request_delay)

    snapshot["complete"] = True

    save_json(snapshot, output_path)

    return snapshot


def prepare_cases(question_record: dict) -> list[dict]:
    evidence = question_record["evidence"]

    prepared = []
    seen_ids = set()

    for case in question_record["cases"]:
        case_id = case["id"]

        if case_id in seen_ids:
            raise ValueError(f"Duplicate case ID: {case_id}")

        seen_ids.add(case_id)

        expected = case["expected_label"]

        if expected is not None and expected not in VALID_LABELS:
            raise ValueError(f"Invalid expected label for {case_id}")

        sources = []

        for source_id in case["citations"]:
            if source_id not in evidence:
                raise ValueError(f"Unknown citation {source_id} in {case_id}")

            sources.append(
                {
                    "source_id": source_id,
                    "abstract": evidence[source_id]["abstract"],
                }
            )

        prepared.append(
            {
                "id": case_id,
                "claim": case["claim"],
                "evidence": sources,
            }
        )

    return prepared


def verify_question(
    question_record: dict,
    client: Groq,
    batch_size: int,
    request_delay: float,
    prompt_version: VerificationPromptVersion = "v1",
) -> dict:
    cases = prepare_cases(question_record)

    original_cases = {case["id"]: case for case in question_record["cases"]}

    predictions = []
    batches = []

    for offset in range(0, len(cases), batch_size):
        batch = cases[offset : offset + batch_size]

        verdicts, metadata = verify_claims(
            cases=batch,
            config=CONFIG,
            client=client,
            prompt_version=prompt_version,
        )

        batches.append(
            {
                "batch_number": len(batches) + 1,
                "claim_ids": [case["id"] for case in batch],
                **metadata,
            }
        )

        for verdict in verdicts:
            original = original_cases[verdict.claim_id]

            predictions.append(
                {
                    **original,
                    "predicted_label": verdict.label,
                    "explanation": verdict.explanation,
                }
            )

        print(
            f"  Batch {len(batches)} | "
            f"{len(batch)} claims | "
            f"{metadata['latency_seconds']:.2f}s | "
            f"{metadata['total_tokens']} tokens",
            flush=True,
        )

        if offset + batch_size < len(cases):
            sleep(request_delay)

    verification_seconds = sum(batch["latency_seconds"] for batch in batches)

    research_seconds = question_record["timings"]["research_seconds"]

    return {
        "question_id": question_record["question_id"],
        "question": question_record["question"],
        "claim_count": len(cases),
        "research_seconds": research_seconds,
        "verification_seconds": verification_seconds,
        "combined_seconds_excluding_pacing": (research_seconds + verification_seconds),
        "verification_overhead_percent": (
            verification_seconds / research_seconds * 100
            if research_seconds > 0
            else None
        ),
        "token_usage": aggregate_token_usage(batches),
        "predictions": predictions,
        "batches": batches,
    }


def summarize_results(records: list[dict]) -> dict:
    predictions = [
        prediction for record in records for prediction in record["predictions"]
    ]

    batches = [batch for record in records for batch in record["batches"]]

    reviewed = [
        prediction
        for prediction in predictions
        if prediction["expected_label"] is not None
    ]

    expected = [prediction["expected_label"] for prediction in reviewed]

    predicted = [prediction["predicted_label"] for prediction in reviewed]

    latencies = [batch["latency_seconds"] for batch in batches]

    summary = {
        "questions": len(records),
        "total_claims": len(predictions),
        "reviewed_claims": len(reviewed),
        "unreviewed_claims": (len(predictions) - len(reviewed)),
        "api_requests": len(batches),
        "verification_seconds": sum(latencies),
        "request_latency": (
            calculate_latency_statistics(latencies) if latencies else None
        ),
        "token_usage": aggregate_token_usage(batches),
        "verdict_counts": {
            label: sum(
                prediction["predicted_label"] == label for prediction in predictions
            )
            for label in sorted(VALID_LABELS)
        },
        "classification_metrics": None,
        "verification_metrics": None,
        "misclassifications": [],
    }

    if reviewed:
        summary["classification_metrics"] = calculate_classification_metrics(
            expected, predicted
        )

        summary["verification_metrics"] = calculate_verification_metrics(
            expected, predicted
        )

        summary["misclassifications"] = [
            prediction
            for prediction in reviewed
            if prediction["expected_label"] != prediction["predicted_label"]
        ]

    return summary


def verify_dataset(
    snapshot: dict,
    client: Groq,
    output_path: Path,
    batch_size: int,
    request_delay: float,
    prompt_version: VerificationPromptVersion = "v1",
) -> dict:
    if not snapshot["complete"]:
        raise ValueError("Evidence snapshot is incomplete.")

    if output_path.exists():
        raise FileExistsError(f"Verification results already exist: {output_path}")

    questions = snapshot["questions"]

    results = {
        "model": CONFIG.model_name,
        "prompt_version": prompt_version,
        "batch_size": batch_size,
        "request_delay_seconds": request_delay,
        "complete": False,
        "questions": [],
    }

    start = perf_counter()

    for index, question_record in enumerate(questions, start=1):
        print(
            f"\n[{index}/{len(questions)}] {question_record['question']}",
            flush=True,
        )

        record = verify_question(
            question_record=question_record,
            client=client,
            batch_size=batch_size,
            request_delay=request_delay,
            prompt_version=prompt_version,
        )

        results["questions"].append(record)

        save_json(results, output_path)

        if index < len(questions):
            sleep(request_delay)

    results["wall_time_seconds"] = perf_counter() - start

    results["summary"] = summarize_results(results["questions"])

    results["complete"] = True

    save_json(results, output_path)

    return results


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Real-abstract verification benchmark."
    )

    parser.add_argument(
        "mode",
        choices=["collect", "verify"],
    )

    parser.add_argument(
        "--snapshot",
        type=Path,
        default=SNAPSHOT_PATH,
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=VERIFICATION_PATH,
    )

    parser.add_argument(
        "--batch-size",
        type=int,
        default=BATCH_SIZE,
    )

    parser.add_argument(
        "--request-delay",
        type=float,
        default=REQUEST_DELAY,
    )

    parser.add_argument(
        "--limit",
        type=int,
        default=None,
    )

    parser.add_argument(
        "--prompt-version",
        choices=["v1", "v2"],
        default="v1",
        help="System prompt version used for verification.",
    )

    args = parser.parse_args()

    if args.batch_size <= 0:
        parser.error("--batch-size must be positive.")

    if args.request_delay < 0:
        parser.error("--request-delay cannot be negative.")

    if args.limit is not None:
        if not 1 <= args.limit <= len(QUESTIONS):
            parser.error("--limit is outside the question range.")

        if args.mode != "collect":
            parser.error("--limit applies only to collection.")

    load_dotenv(
        ROOT / "backend" / ".env",
        override=True,
    )

    client = Groq(api_key=os.environ["GROQ_API_KEY"])

    if args.mode == "collect":
        snapshot = collect_dataset(
            client=client,
            output_path=args.snapshot,
            request_delay=args.request_delay,
            limit=args.limit,
        )

        print(f"\nCollected {len(snapshot['questions'])} questions.")

        print(f"Snapshot saved to: {args.snapshot}")

    else:
        snapshot = load_json(args.snapshot)

        results = verify_dataset(
            snapshot=snapshot,
            client=client,
            output_path=args.output,
            batch_size=args.batch_size,
            request_delay=args.request_delay,
            prompt_version=args.prompt_version,
        )

        print("\nSUMMARY")

        print(
            json.dumps(
                results["summary"],
                indent=2,
            )
        )

        print(f"\nResults saved to: {args.output}")


if __name__ == "__main__":
    main()
