import argparse
import json
from collections import defaultdict
from pathlib import Path
from time import perf_counter

import numpy as np
from sentence_transformers import CrossEncoder
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
)

ROOT = Path(__file__).resolve().parents[2]

DATASET_PATH = ROOT / "evaluation" / "verification" / "synthetic_nli_v1.jsonl"

MODEL_NAME = "cross-encoder/nli-deberta-v3-small"

NLI_LABELS = [
    "entailment",
    "contradiction",
    "neutral",
]

RESULTS_DIR = ROOT / "evaluation" / "verification" / "results"


def load_dataset(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8") as file:
        return [json.loads(line) for line in file if line.strip()]


def build_premise(evidence: list[dict]) -> str:
    if not evidence:
        raise ValueError("Evidence cannot be an empty list.")

    entry_abstracts = []

    for entry_no, entry in enumerate(evidence, start=1):
        abstract = entry["abstract"]

        if not abstract.strip():
            raise ValueError(f"Evidence entry {entry_no} has an empty abstract.")

        entry_abstracts.append(abstract)

    return "\n\n".join(entry_abstracts)


def prepare_pairs(
    dataset: list[dict],
) -> list[tuple[str, str]]:
    pairs = []

    for row_no, row in enumerate(dataset, start=1):
        claim = row["claim"]

        if not claim.strip():
            raise ValueError(f"Dataset entry {row_no} has an empty claim.")

        premise = build_premise(row["evidence"])
        pairs.append((premise, claim))

    return pairs


def run_inference(
    model: CrossEncoder,
    pairs: list[tuple[str, str]],
    batch_size: int = 16,
) -> tuple[np.ndarray, float]:

    if batch_size <= 0:
        raise ValueError("Batch size has to be greater than 0")

    if not pairs:
        raise ValueError("Atleast one pair of abstracts and claim needs to be provided")

    start_time = perf_counter()
    preds = model.predict(
        pairs, batch_size=batch_size, show_progress_bar=True, apply_softmax=True
    )

    inference_time = perf_counter() - start_time

    preds = np.asarray(preds)

    return (preds, inference_time)


def decode_predictions(
    scores: np.ndarray,
    id2label: dict[int, str],
) -> list[dict]:

    predictions = []

    if scores.ndim != 2:
        raise ValueError(
            "Dimensional error. Scores should be a two dimensional numpy array"
        )

    if scores.shape[1] != len(id2label):
        raise ValueError("Score columns must match the number of labels.")

    for score in scores:
        index = score.argmax()
        label = id2label[index]
        max_score = float(score[index])

        predictions.append(
            {
                "predicted_label": label,
                "confidence": max_score,
                "probabilities": {
                    id2label[idx]: float(conf) for idx, conf in enumerate(score)
                },
            }
        )

    return predictions


def validate_labels(
    expected_labels: list[str],
    predicted_labels: list[str],
) -> None:
    if not expected_labels or not predicted_labels:
        raise ValueError("Label lists cannot be empty.")

    if len(expected_labels) != len(predicted_labels):
        raise ValueError("Label lists must have equal lengths.")

    invalid_labels = (set(expected_labels) | set(predicted_labels)) - set(NLI_LABELS)

    if invalid_labels:
        raise ValueError(f"Invalid NLI labels: {sorted(invalid_labels)}")


def calculate_classification_metrics(
    expected_labels: list[str],
    predicted_labels: list[str],
) -> dict:
    validate_labels(expected_labels, predicted_labels)

    report = classification_report(
        expected_labels,
        predicted_labels,
        labels=NLI_LABELS,
        output_dict=True,
        zero_division=0,
    )

    matrix = confusion_matrix(
        expected_labels,
        predicted_labels,
        labels=NLI_LABELS,
    )

    correct = sum(
        expected == predicted
        for expected, predicted in zip(expected_labels, predicted_labels)
    )

    return {
        "total_examples": len(expected_labels),
        "correct_predictions": correct,
        "accuracy": float(accuracy_score(expected_labels, predicted_labels)),
        "macro_f1": float(
            f1_score(
                expected_labels,
                predicted_labels,
                labels=NLI_LABELS,
                average="macro",
                zero_division=0,
            )
        ),
        "per_class": {
            label: {
                "precision": float(report[label]["precision"]),
                "recall": float(report[label]["recall"]),
                "f1-score": float(report[label]["f1-score"]),
                "support": int(report[label]["support"]),
            }
            for label in NLI_LABELS
        },
        "confusion_matrix": {
            "labels": NLI_LABELS.copy(),
            "matrix": matrix.tolist(),
        },
    }


def calculate_verification_metrics(
    expected_labels: list[str],
    predicted_labels: list[str],
) -> dict:
    validate_labels(expected_labels, predicted_labels)

    supported = 0
    unsupported = 0
    false_acceptances = 0
    false_rejections = 0

    for expected, predicted in zip(expected_labels, predicted_labels):
        if expected == "entailment":
            supported += 1

            if predicted != "entailment":
                false_rejections += 1

        else:
            unsupported += 1

            if predicted == "entailment":
                false_acceptances += 1

    total = len(expected_labels)

    return {
        "supported_claims": supported,
        "unsupported_claims": unsupported,
        "false_acceptances": false_acceptances,
        "false_rejections": false_rejections,
        "false_acceptance_rate": (
            false_acceptances / unsupported if unsupported else None
        ),
        "false_rejection_rate": (false_rejections / supported if supported else None),
        "verification_accuracy": (total - false_acceptances - false_rejections) / total,
    }


def calculate_category_metrics(
    dataset: list[dict],
    predicted_labels: list[str],
) -> dict:
    expected_labels = [row["expected_label"] for row in dataset]

    validate_labels(expected_labels, predicted_labels)

    categories = defaultdict(lambda: {"total": 0, "correct": 0})

    for row, predicted in zip(dataset, predicted_labels):
        category = row["category"]

        categories[category]["total"] += 1

        if row["expected_label"] == predicted:
            categories[category]["correct"] += 1

    return {
        category: {
            "total": counts["total"],
            "correct": counts["correct"],
            "incorrect": (counts["total"] - counts["correct"]),
            "accuracy": (counts["correct"] / counts["total"]),
        }
        for category, counts in categories.items()
    }


def build_prediction_records(
    dataset: list[dict],
    predictions: list[dict],
) -> list[dict]:
    expected_labels = [row["expected_label"] for row in dataset]

    predicted_labels = [prediction["predicted_label"] for prediction in predictions]

    validate_labels(expected_labels, predicted_labels)

    records = []

    for row, prediction in zip(dataset, predictions):
        expected = row["expected_label"]
        predicted = prediction["predicted_label"]

        records.append(
            {
                "id": row["id"],
                "category": row["category"],
                "evidence": row["evidence"],
                "claim": row["claim"],
                "expected_label": expected,
                "predicted_label": predicted,
                "confidence": prediction["confidence"],
                "probabilities": prediction["probabilities"],
                "correct": expected == predicted,
                "false_acceptance": (
                    expected != "entailment" and predicted == "entailment"
                ),
                "false_rejection": (
                    expected == "entailment" and predicted != "entailment"
                ),
            }
        )

    return records


def collect_misclassifications(
    records: list[dict],
) -> list[dict]:
    return [record for record in records if not record["correct"]]


def save_results(
    results: dict,
    output_path: Path,
) -> None:
    output_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with output_path.open("w", encoding="utf-8") as file:
        json.dump(
            results,
            file,
            indent=2,
            ensure_ascii=False,
            allow_nan=False,
        )


def print_results(results: dict) -> None:
    print("\nMODEL")
    print(json.dumps(results["model"], indent=2))

    print("\nPERFORMANCE")
    print(json.dumps(results["performance"], indent=2))

    print("\nCLASSIFICATION METRICS")
    print(
        json.dumps(
            results["classification_metrics"],
            indent=2,
        )
    )

    print("\nVERIFICATION METRICS")
    print(
        json.dumps(
            results["verification_metrics"],
            indent=2,
        )
    )

    print("\nCATEGORY METRICS")
    print(
        json.dumps(
            results["category_metrics"],
            indent=2,
        )
    )

    print("\nMISCLASSIFICATIONS")

    for record in results["misclassifications"]:
        print(f"\n{record['id']} | {record['category']}")
        print(f"Claim: {record['claim']}")
        print(f"Expected: {record['expected_label']}")
        print(f"Predicted: {record['predicted_label']}")
        if record["confidence"] is not None:
            print(f"Confidence: {record['confidence']:.4f}")
        if "explanation" in record:
            print(f"Explanation: {record['explanation']}")

        if record["false_acceptance"]:
            print("WARNING: False acceptance")

        if record["false_rejection"]:
            print("WARNING: False rejection")

    print(
        "\nTotal misclassifications:",
        len(results["misclassifications"]),
    )


def evaluate_model(
    model_name: str,
    dataset: list[dict],
    batch_size: int = 16,
    device: str | None = None,
) -> dict:
    pairs = prepare_pairs(dataset)

    if not pairs:
        raise ValueError("Dataset cannot be empty.")

    start = perf_counter()

    model = CrossEncoder(
        model_name,
        device=device,
    )

    loading_time = perf_counter() - start

    id2label = {
        int(idx): label.lower() for idx, label in model.model.config.id2label.items()
    }

    if set(id2label) != set(range(len(NLI_LABELS))) or set(id2label.values()) != set(
        NLI_LABELS
    ):
        raise ValueError(f"Unsupported model label mapping: {id2label}")

    scores, inference_time = run_inference(
        model=model,
        pairs=pairs,
        batch_size=batch_size,
    )

    predictions = decode_predictions(scores, id2label)

    records = build_prediction_records(
        dataset,
        predictions,
    )

    expected_labels = [record["expected_label"] for record in records]

    predicted_labels = [record["predicted_label"] for record in records]

    return {
        "model": {
            "name": model_name,
            "device": str(model.device),
            "batch_size": batch_size,
            "label_mapping": id2label,
            "max_length": model.max_length,
        },
        "performance": {
            "model_loading_seconds": loading_time,
            "inference_seconds": inference_time,
            "seconds_per_example": (inference_time / len(dataset)),
            "examples_per_second": (
                len(dataset) / inference_time if inference_time > 0 else None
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
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate an NLI cross-encoder.")

    parser.add_argument(
        "--model",
        default=MODEL_NAME,
    )

    parser.add_argument(
        "--batch-size",
        type=int,
        default=16,
    )

    parser.add_argument(
        "--device",
        default=None,
    )

    parser.add_argument(
        "--dataset",
        type=Path,
        default=DATASET_PATH,
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=None,
    )

    args = parser.parse_args()

    dataset = load_dataset(args.dataset)

    results = evaluate_model(
        model_name=args.model,
        dataset=dataset,
        batch_size=args.batch_size,
        device=args.device,
    )

    results["dataset"] = {
        "name": args.dataset.name,
        "total_examples": len(dataset),
    }

    print_results(results)

    output_path = args.output or (
        RESULTS_DIR
        / (args.dataset.stem + "__" + args.model.replace("/", "__") + ".json")
    )

    save_results(results, output_path)

    print(f"\nResults saved to: {output_path}")


if __name__ == "__main__":
    main()
