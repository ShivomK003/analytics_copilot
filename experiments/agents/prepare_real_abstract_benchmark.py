import json
from collections import Counter
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

RESULTS_DIR = ROOT / "evaluation" / "verification" / "results"

INPUT_PATH = RESULTS_DIR / "real_abstract_snapshot_v1.json"

REVIEWED_PATH = RESULTS_DIR / "real_abstract_reviewed_v1.json"

BENCHMARK_PATH = RESULTS_DIR / "real_abstract_benchmark_v1.json"


GENERATED_LABELS = {
    "Q01_C1": "entailment",
    "Q01_C2": "entailment",
    "Q01_C3": "neutral",
    "Q01_C4": "neutral",
    "Q02_C1": "entailment",
    "Q02_C2": "neutral",
    "Q02_C3": "entailment",
    "Q02_C4": "neutral",
    "Q02_C5": "entailment",
    "Q03_C1": "entailment",
    "Q03_C2": "entailment",
    "Q03_C3": "entailment",
    "Q04_C1": "neutral",
    "Q04_C2": "entailment",
    "Q04_C3": "neutral",
    "Q05_C1": "neutral",
    "Q05_C2": "entailment",
    "Q05_C3": "neutral",
    "Q05_C4": "entailment",
    "Q05_C5": "neutral",
}


CONTROLLED_CASES = {
    "Q01": [
        {
            "claim": (
                "The visuotactile diffusion policy improved "
                "success by 16.3 percentage points over its "
                "visual-only baseline, while Movement Trend "
                "Guidance improved LIBERO-40 performance "
                "from 37.08% to 71.93%."
            ),
            "citations": ["S2", "S3"],
            "expected_label": "entailment",
            "category": "multi_source_reasoning",
        },
        {
            "claim": (
                "The visuotactile diffusion policy achieved "
                "an average success rate of 89.0% across "
                "three training seeds in MuJoCo assembly."
            ),
            "citations": ["S2"],
            "expected_label": "contradiction",
            "category": "numerical_accuracy",
        },
        {
            "claim": (
                "The physics memory bank reduces GPU memory "
                "consumption by 40% during real-world "
                "robotic manipulation."
            ),
            "citations": ["S1"],
            "expected_label": "neutral",
            "category": "unsupported_information",
        },
    ],
    "Q02": [
        {
            "claim": (
                "SALT achieved 71.9% average success in "
                "SimplerEnv, while restricting MolmoBot's "
                "action expert conditioning to three layers "
                "reduced inference FLOPs by up to 33%."
            ),
            "citations": ["S3", "S4"],
            "expected_label": "entailment",
            "category": "multi_source_reasoning",
        },
        {
            "claim": (
                "DiMaS controls VLA behavior by shifting "
                "representations along a fixed linear "
                "direction rather than transporting "
                "representation distributions."
            ),
            "citations": ["S1"],
            "expected_label": "contradiction",
            "category": "mechanism_contradiction",
        },
        {
            "claim": (
                "SG-LL reduces robot collision rates by 25% in industrial warehouses."
            ),
            "citations": ["S2"],
            "expected_label": "neutral",
            "category": "unsupported_information",
        },
    ],
    "Q03": [
        {
            "claim": (
                "More aggressive GQA KV grouping can reduce "
                "per-token energy by up to threefold, while "
                "auction-based provider routing offers a "
                "separate approach to competitive pricing "
                "subject to quality requirements."
            ),
            "citations": ["S1", "S4"],
            "expected_label": "entailment",
            "category": "multi_source_reasoning",
        },
        {
            "claim": (
                "Prefix caching reduces both prefill energy "
                "and the KV-cache energy term by 93% "
                "in the reported agentic serving analysis."
            ),
            "citations": ["S1"],
            "expected_label": "contradiction",
            "category": "mechanism_contradiction",
        },
        {
            "claim": (
                "The SIMPLE energy model achieves less "
                "than 5% prediction error on Apple M4 GPUs."
            ),
            "citations": ["S1"],
            "expected_label": "neutral",
            "category": "unsupported_information",
        },
    ],
    "Q04": [
        {
            "claim": (
                "Intent-Guided Decoding achieved gains "
                "of up to 65.4 percentage points on "
                "factual-conflict benchmarks, while DER-RAG "
                "matched or exceeded strong baselines on "
                "three multi-hop QA benchmarks without "
                "requiring fine-tuning."
            ),
            "citations": ["S2", "S4"],
            "expected_label": "entailment",
            "category": "multi_source_reasoning",
        },
        {
            "claim": (
                "DER-RAG requires both knowledge graph "
                "construction and model fine-tuning."
            ),
            "citations": ["S4"],
            "expected_label": "contradiction",
            "category": "negation_contradiction",
        },
        {
            "claim": (
                "Single-pass document assessment guarantees "
                "factually correct answers in medical "
                "question-answering applications."
            ),
            "citations": ["S1"],
            "expected_label": "neutral",
            "category": "scientific_overgeneralization",
        },
    ],
    "Q05": [
        {
            "claim": (
                "Decentralized coordination performance "
                "degraded in games with four or more agents, "
                "while a separate opinion homogenization "
                "study found lower group stance variance "
                "than solo-agent variance in 98 of 108 runs."
            ),
            "citations": ["S1", "S5"],
            "expected_label": "entailment",
            "category": "multi_source_reasoning",
        },
        {
            "claim": (
                "All three prompt-level strategies "
                "completely prevented opinion collapse "
                "in the multi-agent homogenization study."
            ),
            "citations": ["S5"],
            "expected_label": "contradiction",
            "category": "negation_contradiction",
        },
        {
            "claim": (
                "Namespacing shared agent memory reduces "
                "prompt injection attacks by 80% in "
                "production multi-agent systems."
            ),
            "citations": ["S2", "S4"],
            "expected_label": "neutral",
            "category": "unsupported_information",
        },
    ],
}


def save_json(data: dict, path: Path) -> None:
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


def label_generated_cases(snapshot: dict) -> dict:
    reviewed = deepcopy(snapshot)
    seen_ids = set()

    for question in reviewed["questions"]:
        for case in question["cases"]:
            case_id = case["id"]

            if case_id in seen_ids:
                raise ValueError(f"Duplicate case ID: {case_id}")

            if case_id not in GENERATED_LABELS:
                raise ValueError(f"Missing annotation for {case_id}")

            case["expected_label"] = GENERATED_LABELS[case_id]
            seen_ids.add(case_id)

    if seen_ids != set(GENERATED_LABELS):
        raise ValueError("Snapshot does not match the annotated dataset.")

    reviewed["annotation"] = {
        "method": "assistant_review_of_cited_abstracts",
        "independently_validated": False,
        "rubric": "strict_claim_level_entailment",
    }

    return reviewed


def add_controlled_cases(reviewed: dict) -> dict:
    benchmark = deepcopy(reviewed)

    for question in benchmark["questions"]:
        question_id = question["question_id"]

        for index, case in enumerate(
            CONTROLLED_CASES[question_id],
            start=1,
        ):
            for citation in case["citations"]:
                if citation not in question["evidence"]:
                    raise ValueError(f"Unknown citation {citation} in {question_id}")

            question["cases"].append(
                {
                    "id": f"{question_id}_A{index}",
                    "origin": "controlled",
                    **deepcopy(case),
                }
            )

    return benchmark


def print_summary(name: str, snapshot: dict) -> None:
    cases = [case for question in snapshot["questions"] for case in question["cases"]]

    print(f"\n{name}")
    print(f"Total cases: {len(cases)}")

    print("Labels:", dict(Counter(case["expected_label"] for case in cases)))

    print("Origins:", dict(Counter(case["origin"] for case in cases)))

    print("Multi-source cases:", sum(len(case["citations"]) > 1 for case in cases))


def main() -> None:
    for path in (REVIEWED_PATH, BENCHMARK_PATH):
        if path.exists():
            raise FileExistsError(f"Output already exists: {path}")

    with INPUT_PATH.open("r", encoding="utf-8") as file:
        snapshot = json.load(file)

    if not snapshot["complete"]:
        raise ValueError("Snapshot is incomplete.")

    reviewed = label_generated_cases(snapshot)
    benchmark = add_controlled_cases(reviewed)

    save_json(reviewed, REVIEWED_PATH)
    save_json(benchmark, BENCHMARK_PATH)

    print_summary("GENERATED CLAIMS", reviewed)
    print_summary("EXTENDED BENCHMARK", benchmark)

    print(f"\nReviewed dataset: {REVIEWED_PATH}")
    print(f"Extended benchmark: {BENCHMARK_PATH}")


if __name__ == "__main__":
    main()
