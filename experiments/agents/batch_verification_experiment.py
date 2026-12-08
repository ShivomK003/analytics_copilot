import argparse
import os
from pathlib import Path
from time import perf_counter, sleep

import numpy as np
from dotenv import load_dotenv
from groq import Groq

from backend.app.services.agent.claim_verification import (
    verify_claims,
)
from backend.app.services.agent.model_config import (
    GROQ_GPT_OSS_120B,
)
from experiments.agents.nli_experiment import (
    DATASET_PATH,
    RESULTS_DIR,
    ROOT,
    build_prediction_records,
    calculate_category_metrics,
    calculate_classification_metrics,
    calculate_verification_metrics,
    collect_misclassifications,
    load_dataset,
    print_results,
    save_results,
    validate_labels,
)

CONFIG = GROQ_GPT_OSS_120B


def calculate_latency_statistics(
    latencies: list[float],
) -> dict:
    if not latencies:
        raise ValueError("Latency list cannot be empty.")

    return {
        "mean_seconds": float(np.mean(latencies)),
        "median_seconds": float(np.median(latencies)),
        "p95_seconds": float(np.percentile(latencies, 95)),
        "max_seconds": float(np.max(latencies)),
        "min_seconds": float(np.min(latencies)),
    }


def aggregate_token_usage(
    batch_metadata: list[dict],
) -> dict:
    totals = {}

    for key in (
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
    ):
        values = [metadata[key] for metadata in batch_metadata]

        totals[key] = (
            sum(values)
            if values and all(value is not None for value in values)
            else None
        )

    return totals


def evaluate_batched_llm(
    dataset: list[dict],
    client: Groq,
    batch_size: int = 5,
    request_delay: float = 3,
    max_completion_tokens: int = 2048,
) -> dict:
    if not dataset:
        raise ValueError("Dataset cannot be empty.")

    if batch_size <= 0:
        raise ValueError("Batch size must be positive.")

    if request_delay < 0:
        raise ValueError("Request delay cannot be negative.")

    if max_completion_tokens <= 0:
        raise ValueError("Completion token budget must be positive.")

    expected_labels = [row["expected_label"] for row in dataset]

    validate_labels(expected_labels, expected_labels)

    ids = [row["id"] for row in dataset]

    if len(ids) != len(set(ids)):
        raise ValueError("Dataset contains duplicate IDs.")

    predictions = []
    explanations = {}
    batch_metadata = []

    start = perf_counter()

    for offset in range(0, len(dataset), batch_size):
        batch = dataset[offset : offset + batch_size]

        cases = [
            {
                "id": row["id"],
                "claim": row["claim"],
                "evidence": row["evidence"],
            }
            for row in batch
        ]

        verdicts, metadata = verify_claims(
            cases=cases,
            config=CONFIG,
            client=client,
            max_completion_tokens=max_completion_tokens,
        )

        batch_number = len(batch_metadata) + 1

        batch_metadata.append(
            {
                "batch_number": batch_number,
                "claim_ids": [row["id"] for row in batch],
                **metadata,
            }
        )

        for verdict in verdicts:
            predictions.append(
                {
                    "predicted_label": verdict.label,
                    "confidence": None,
                    "probabilities": None,
                }
            )

            explanations[verdict.claim_id] = {
                "explanation": verdict.explanation,
                "batch_number": batch_number,
            }

        print(
            f"Batch {batch_number} | "
            f"{min(offset + batch_size, len(dataset))}"
            f"/{len(dataset)} claims | "
            f"{metadata['latency_seconds']:.2f}s | "
            f"{metadata['total_tokens']} tokens",
            flush=True,
        )

        if offset + batch_size < len(dataset):
            sleep(request_delay)

    wall_time = perf_counter() - start

    records = build_prediction_records(
        dataset,
        predictions,
    )

    for record in records:
        record.update(explanations[record["id"]])

    predicted_labels = [record["predicted_label"] for record in records]

    latencies = [metadata["latency_seconds"] for metadata in batch_metadata]

    inference_time = sum(latencies)
    token_usage = aggregate_token_usage(batch_metadata)

    return {
        "model": {
            "name": CONFIG.model_name,
            "provider": CONFIG.provider,
            "reasoning_effort": CONFIG.reasoning_effort,
            "temperature": 0.0,
            "batch_size": batch_size,
            "max_completion_tokens": max_completion_tokens,
            "request_delay_seconds": request_delay,
        },
        "performance": {
            "api_requests": len(batch_metadata),
            "inference_seconds": inference_time,
            "wall_time_seconds": wall_time,
            "seconds_per_example": (inference_time / len(dataset)),
            "examples_per_second": (
                len(dataset) / inference_time if inference_time > 0 else None
            ),
            "request_latency": (calculate_latency_statistics(latencies)),
            "token_usage": token_usage,
            "tokens_per_example": (
                token_usage["total_tokens"] / len(dataset)
                if token_usage["total_tokens"] is not None
                else None
            ),
        },
        "classification_metrics": (
            calculate_classification_metrics(
                expected_labels,
                predicted_labels,
            )
        ),
        "verification_metrics": (
            calculate_verification_metrics(
                expected_labels,
                predicted_labels,
            )
        ),
        "category_metrics": calculate_category_metrics(
            dataset,
            predicted_labels,
        ),
        "misclassifications": collect_misclassifications(records),
        "predictions": records,
        "batches": batch_metadata,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate batched LLM verification.")

    parser.add_argument(
        "--dataset",
        type=Path,
        default=DATASET_PATH,
    )

    parser.add_argument(
        "--batch-size",
        type=int,
        default=5,
    )

    parser.add_argument(
        "--request-delay",
        type=float,
        default=3,
    )

    parser.add_argument(
        "--max-completion-tokens",
        type=int,
        default=2048,
    )

    parser.add_argument(
        "--limit",
        type=int,
        default=None,
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=None,
    )

    args = parser.parse_args()

    if args.limit is not None and args.limit <= 0:
        parser.error("--limit must be positive.")

    load_dotenv(
        ROOT / "backend" / ".env",
        override=True,
    )

    client = Groq(api_key=os.environ["GROQ_API_KEY"])

    dataset = load_dataset(args.dataset)

    if args.limit is not None:
        dataset = dataset[: args.limit]

    results = evaluate_batched_llm(
        dataset=dataset,
        client=client,
        batch_size=args.batch_size,
        request_delay=args.request_delay,
        max_completion_tokens=args.max_completion_tokens,
    )

    results["dataset"] = {
        "name": args.dataset.name,
        "total_examples": len(dataset),
        "limit": args.limit,
    }

    suffix = f"__limit_{args.limit}" if args.limit is not None else ""

    output_path = args.output or (
        RESULTS_DIR
        / (
            args.dataset.stem
            + "__"
            + CONFIG.model_name.replace("/", "__")
            + f"__batch_{args.batch_size}"
            + suffix
            + ".json"
        )
    )

    save_results(results, output_path)
    print_results(results)

    print(f"\nResults saved to: {output_path}")


if __name__ == "__main__":
    main()
