import argparse
import json
from pathlib import Path
from time import perf_counter

import numpy as np
from sentence_transformers import CrossEncoder

from experiments.agents.nli_experiment import (
    ROOT,
    calculate_classification_metrics,
    calculate_verification_metrics,
)

RESULTS_DIR = ROOT / "evaluation" / "verification" / "results"

DEFAULT_DATASET = RESULTS_DIR / "real_abstract_benchmark_v1.json"

DEFAULT_LLM_RESULTS = RESULTS_DIR / "real_abstract_benchmark_results_v1.json"

DEFAULT_OUTPUT = RESULTS_DIR / "real_abstract_hybrid_results_v1.json"

DEFAULT_MODEL = "cross-encoder/nli-deberta-v3-base"

VALID_LABELS = {
    "entailment",
    "neutral",
    "contradiction",
}


def load_json(path: Path) -> dict:
    with path.open(encoding="utf-8") as file:
        return json.load(file)


def save_json(data: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)

    temporary_path = path.with_suffix(".tmp")

    with temporary_path.open(
        "w",
        encoding="utf-8",
    ) as file:
        json.dump(
            data,
            file,
            indent=2,
            ensure_ascii=False,
            allow_nan=False,
        )

    temporary_path.replace(path)


def flatten_dataset(snapshot: dict) -> list[dict]:
    if not snapshot.get("complete"):
        raise ValueError("Dataset snapshot is incomplete.")

    records = []
    seen_ids = set()

    for question in snapshot["questions"]:
        registry = question["evidence"]

        for case in question["cases"]:
            claim_id = case["id"]

            if claim_id in seen_ids:
                raise ValueError(f"Duplicate claim ID: {claim_id}")

            seen_ids.add(claim_id)

            if case["expected_label"] not in VALID_LABELS:
                raise ValueError(f"Invalid expected label: {claim_id}")

            abstracts = [
                registry[source_id]["abstract"] for source_id in case["citations"]
            ]

            if not abstracts or any(not abstract.strip() for abstract in abstracts):
                raise ValueError(f"Missing evidence: {claim_id}")

            records.append(
                {
                    **case,
                    "question_id": question["question_id"],
                    "premise": "\n\n".join(abstracts),
                }
            )

    if not records:
        raise ValueError("Dataset contains no claims.")

    return records


def load_llm_predictions(
    results: dict,
) -> dict[str, dict]:
    if not results.get("complete"):
        raise ValueError("LLM results are incomplete.")

    predictions = {}

    for question in results["questions"]:
        for prediction in question["predictions"]:
            claim_id = prediction["id"]

            if claim_id in predictions:
                raise ValueError(f"Duplicate LLM prediction: {claim_id}")

            if prediction["predicted_label"] not in VALID_LABELS:
                raise ValueError(f"Invalid LLM label: {claim_id}")

            predictions[claim_id] = prediction

    return predictions


def align_llm_predictions(
    records: list[dict],
    predictions: dict[str, dict],
) -> None:
    expected_ids = {record["id"] for record in records}

    received_ids = set(predictions)

    if expected_ids != received_ids:
        raise ValueError(
            "LLM prediction ID mismatch. "
            f"Missing: {expected_ids - received_ids}. "
            f"Unexpected: {received_ids - expected_ids}."
        )

    for record in records:
        prediction = predictions[record["id"]]

        for field in (
            "claim",
            "citations",
            "expected_label",
        ):
            if record[field] != prediction[field]:
                raise ValueError(f"Prediction mismatch for {record['id']}: {field}")

        record["llm_label"] = prediction["predicted_label"]

        record["llm_explanation"] = prediction.get("explanation")


def evaluate_nli(
    records: list[dict],
    model_name: str,
    batch_size: int,
) -> dict:
    load_start = perf_counter()

    model = CrossEncoder(model_name)

    load_seconds = perf_counter() - load_start

    label_map = {
        int(index): str(label).lower()
        for index, label in model.model.config.id2label.items()
    }

    if set(label_map.values()) != VALID_LABELS:
        raise ValueError(f"Unexpected model labels: {label_map}")

    pairs = [(record["premise"], record["claim"]) for record in records]

    # Identify potentially truncated evidence pairs.
    limits = [
        getattr(model, "max_length", None),
        getattr(
            model.tokenizer,
            "model_max_length",
            None,
        ),
        getattr(
            model.model.config,
            "max_position_embeddings",
            None,
        ),
    ]

    valid_limits = [
        limit for limit in limits if isinstance(limit, int) and 0 < limit < 1_000_000
    ]

    effective_limit = min(valid_limits) if valid_limits else None

    potentially_truncated = []

    for record in records:
        encoded = model.tokenizer(
            record["premise"],
            record["claim"],
            truncation=False,
        )

        token_count = len(encoded["input_ids"])

        record["nli_input_tokens"] = token_count

        if effective_limit is not None and token_count > effective_limit:
            potentially_truncated.append(record["id"])

    # Measure inference separately from model loading.
    inference_start = perf_counter()

    probabilities = model.predict(
        pairs,
        batch_size=batch_size,
        show_progress_bar=True,
        apply_softmax=True,
    )

    inference_seconds = perf_counter() - inference_start

    probabilities = np.asarray(probabilities)

    expected_shape = (
        len(records),
        len(label_map),
    )

    if probabilities.shape != expected_shape:
        raise ValueError(f"Unexpected prediction shape: {probabilities.shape}")

    if not np.isfinite(probabilities).all():
        raise ValueError("NLI returned non-finite probabilities.")

    for record, scores in zip(
        records,
        probabilities,
    ):
        predicted_index = int(np.argmax(scores))

        record["nli_label"] = label_map[predicted_index]

        record["nli_confidence"] = float(scores[predicted_index])

        record["nli_probabilities"] = {
            label_map[index]: float(score) for index, score in enumerate(scores)
        }

    return {
        "model": model_name,
        "device": str(model.model.device),
        "batch_size": batch_size,
        "model_load_seconds": load_seconds,
        "inference_seconds": inference_seconds,
        "seconds_per_claim": (inference_seconds / len(records)),
        "effective_input_limit": effective_limit,
        "potentially_truncated_claims": (potentially_truncated),
        "label_map": label_map,
    }


def evaluate_binary_policy(
    records: list[dict],
    decisions: list[bool],
) -> dict:
    if len(records) != len(decisions):
        raise ValueError("Decision count does not match claims.")

    supported = 0
    unsupported = 0
    false_acceptances = []
    false_rejections = []

    for record, accepted in zip(
        records,
        decisions,
    ):
        expected_acceptance = record["expected_label"] == "entailment"

        if expected_acceptance:
            supported += 1

            if not accepted:
                false_rejections.append(record["id"])

        else:
            unsupported += 1

            if accepted:
                false_acceptances.append(record["id"])

    fa = len(false_acceptances)
    fr = len(false_rejections)

    return {
        "total_claims": len(records),
        "supported_claims": supported,
        "unsupported_claims": unsupported,
        "accepted_claims": sum(decisions),
        "false_acceptances": fa,
        "false_rejections": fr,
        "false_acceptance_rate": (fa / unsupported if unsupported else None),
        "false_rejection_rate": (fr / supported if supported else None),
        "verification_accuracy": ((len(records) - fa - fr) / len(records)),
        "false_acceptance_ids": false_acceptances,
        "false_rejection_ids": false_rejections,
    }


def compare_policies(
    records: list[dict],
) -> dict:
    nli_accepts = [record["nli_label"] == "entailment" for record in records]

    llm_accepts = [record["llm_label"] == "entailment" for record in records]

    policies = {
        "nli_only": nli_accepts,
        "llm_only": llm_accepts,
        "strict_consensus": [
            nli and llm
            for nli, llm in zip(
                nli_accepts,
                llm_accepts,
            )
        ],
        "permissive_consensus": [
            nli or llm
            for nli, llm in zip(
                nli_accepts,
                llm_accepts,
            )
        ],
    }

    return {
        name: evaluate_binary_policy(
            records,
            decisions,
        )
        for name, decisions in policies.items()
    }


def analyze_error_overlap(
    records: list[dict],
) -> dict:
    both_wrong = []
    nli_only_wrong = []
    llm_only_wrong = []
    both_correct = []

    nli_catches_llm_false_acceptances = []
    llm_catches_nli_false_acceptances = []

    for record in records:
        expected = record["expected_label"]

        nli_correct = record["nli_label"] == expected

        llm_correct = record["llm_label"] == expected

        claim_id = record["id"]

        if nli_correct and llm_correct:
            both_correct.append(claim_id)

        elif not nli_correct and not llm_correct:
            both_wrong.append(claim_id)

        elif not nli_correct:
            nli_only_wrong.append(claim_id)

        else:
            llm_only_wrong.append(claim_id)

        if expected != "entailment":
            if (
                record["llm_label"] == "entailment"
                and record["nli_label"] != "entailment"
            ):
                nli_catches_llm_false_acceptances.append(claim_id)

            if (
                record["nli_label"] == "entailment"
                and record["llm_label"] != "entailment"
            ):
                llm_catches_nli_false_acceptances.append(claim_id)

    return {
        "both_correct": both_correct,
        "both_wrong": both_wrong,
        "nli_only_wrong": nli_only_wrong,
        "llm_only_wrong": llm_only_wrong,
        "nli_catches_llm_false_acceptances": (nli_catches_llm_false_acceptances),
        "llm_catches_nli_false_acceptances": (llm_catches_nli_false_acceptances),
    }


def summarize_subset(
    records: list[dict],
) -> dict:
    expected = [record["expected_label"] for record in records]

    nli_labels = [record["nli_label"] for record in records]

    llm_labels = [record["llm_label"] for record in records]

    return {
        "claim_count": len(records),
        "nli_classification": (
            calculate_classification_metrics(
                expected,
                nli_labels,
            )
        ),
        "llm_classification": (
            calculate_classification_metrics(
                expected,
                llm_labels,
            )
        ),
        "nli_verification": (
            calculate_verification_metrics(
                expected,
                nli_labels,
            )
        ),
        "llm_verification": (
            calculate_verification_metrics(
                expected,
                llm_labels,
            )
        ),
        "policy_comparison": (compare_policies(records)),
        "error_overlap": (analyze_error_overlap(records)),
    }


def format_rate(value) -> str:
    if value is None:
        return "N/A"

    return f"{value:.2%}"


def print_policy_table(
    name: str,
    summary: dict,
) -> None:
    print(f"\n{name.upper()}")
    print(f"Claims: {summary['claim_count']}")

    print(f"{'Policy':<25}{'Accuracy':>12}{'FAR':>12}{'FRR':>12}{'FA':>6}{'FR':>6}")

    print("-" * 73)

    for policy, metrics in summary["policy_comparison"].items():
        print(
            f"{policy:<25}"
            f"{format_rate(metrics['verification_accuracy']):>12}"
            f"{format_rate(metrics['false_acceptance_rate']):>12}"
            f"{format_rate(metrics['false_rejection_rate']):>12}"
            f"{metrics['false_acceptances']:>6}"
            f"{metrics['false_rejections']:>6}"
        )


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--dataset",
        type=Path,
        default=DEFAULT_DATASET,
    )

    parser.add_argument(
        "--llm-results",
        type=Path,
        default=DEFAULT_LLM_RESULTS,
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
    )

    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
    )

    parser.add_argument(
        "--batch-size",
        type=int,
        default=16,
    )

    args = parser.parse_args()

    if args.batch_size <= 0:
        raise ValueError("Batch size must be positive.")

    if args.output.exists():
        raise FileExistsError(f"Output already exists: {args.output}")

    snapshot = load_json(args.dataset)

    records = flatten_dataset(snapshot)

    llm_results = load_json(args.llm_results)

    llm_predictions = load_llm_predictions(llm_results)

    align_llm_predictions(
        records,
        llm_predictions,
    )

    print(f"Loaded {len(records)} claims.")
    print(f"NLI model: {args.model}")

    performance = evaluate_nli(
        records=records,
        model_name=args.model,
        batch_size=args.batch_size,
    )

    subsets = {
        "all": records,
        "generated": [record for record in records if record["origin"] == "generated"],
        "controlled": [
            record for record in records if record["origin"] == "controlled"
        ],
        "multi_source": [record for record in records if len(record["citations"]) > 1],
    }

    summaries = {
        name: summarize_subset(subset) for name, subset in subsets.items() if subset
    }

    results = {
        "dataset": str(args.dataset),
        "llm_results": str(args.llm_results),
        "llm_model": llm_results.get("model"),
        "llm_prompt_version": llm_results.get(
            "prompt_version",
            "unrecorded",
        ),
        "annotation": snapshot.get("annotation"),
        "nli_performance": performance,
        "summaries": summaries,
        "predictions": records,
        "complete": True,
    }

    print("\nNLI PERFORMANCE")

    print(
        json.dumps(
            performance,
            indent=2,
        )
    )

    for name, summary in summaries.items():
        print_policy_table(name, summary)

    print("\nERROR OVERLAP")

    print(
        json.dumps(
            summaries["all"]["error_overlap"],
            indent=2,
        )
    )

    print("\nDISAGREEMENTS")

    for record in records:
        if record["nli_label"] != record["llm_label"]:
            print(
                f"{record['id']} | "
                f"Expected: {record['expected_label']} | "
                f"NLI: {record['nli_label']} "
                f"({record['nli_confidence']:.2%}) | "
                f"LLM: {record['llm_label']}"
            )

    save_json(results, args.output)

    print(f"\nResults saved to: {args.output}")


if __name__ == "__main__":
    main()
