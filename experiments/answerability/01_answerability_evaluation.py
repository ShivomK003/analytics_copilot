import json
import os
import time
from collections import Counter
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from groq import Groq

from backend.app.services.agent.model_config import GROQ_GPT_OSS_120B
from backend.app.services.agent.prompt_builder import build_messages
from backend.app.services.agent.response_validation import validate_response
from backend.app.services.agent.synthesis import synthesize_answer

DATA_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = DATA_DIR.parents[1]

OUTPUT_PATH = DATA_DIR / "answerability_results.json"

REQUEST_DELAY_SECONDS = 15

STATUSES = [
    "answered",
    "partially_answered",
    "insufficient_evidence",
]

STATUS_LEVELS = {
    "insufficient_evidence": 0,
    "partially_answered": 1,
    "answered": 2,
}


EVIDENCE_GROUPS = [
    {
        "id": "G01",
        "topic": "LLM compression",
        "title": "Input Compression for Language Model Inference",
        "abstract": (
            "We evaluate input compression on a 7-billion-parameter "
            "language model using a question-answering benchmark. "
            "Input compression reduces inference costs by 35% "
            "relative to the uncompressed baseline. "
            "The experiment measures inference expenditure."
        ),
        "questions": [
            (
                "answered",
                (
                    "By how much did input compression reduce "
                    "inference costs in the reported experiment?"
                ),
            ),
            (
                "partially_answered",
                (
                    "By how much did input compression reduce "
                    "inference costs, and how did it affect accuracy?"
                ),
            ),
            (
                "insufficient_evidence",
                ("What was the exact monetary cost of training the language model?"),
            ),
        ],
    },
    {
        "id": "G02",
        "topic": "Robotics",
        "title": "Diffusion Policies for Simulated Robotic Manipulation",
        "abstract": (
            "We train a diffusion policy for simulated robotic "
            "pick-and-place tasks. Across 100 simulation trials, "
            "the policy achieves an 88% task success rate, "
            "compared with 72% for the baseline controller. "
            "All experiments are conducted in simulation."
        ),
        "questions": [
            (
                "answered",
                ("What success rate did the diffusion policy achieve in simulation?"),
            ),
            (
                "partially_answered",
                (
                    "What success rate did the diffusion policy achieve "
                    "in simulation, and how much did the robot hardware cost?"
                ),
            ),
            (
                "insufficient_evidence",
                (
                    "What success rate did the diffusion policy achieve "
                    "when deployed on physical robots?"
                ),
            ),
        ],
    },
    {
        "id": "G03",
        "topic": "RAG",
        "title": "Evidence Retrieval for Hallucination Reduction",
        "abstract": (
            "We evaluate retrieval-augmented generation using "
            "Model A on a factual question-answering dataset. "
            "The hallucination rate decreases from 20% to 12% "
            "when retrieved evidence is supplied. "
            "The evaluation is restricted to Model A."
        ),
        "questions": [
            (
                "answered",
                (
                    "How did retrieval augmentation affect the "
                    "hallucination rate of Model A?"
                ),
            ),
            (
                "partially_answered",
                (
                    "How did retrieval augmentation affect Model A's "
                    "hallucination rate and inference latency?"
                ),
            ),
            (
                "insufficient_evidence",
                (
                    "What hallucination rate did Model B achieve "
                    "with retrieval augmentation?"
                ),
            ),
        ],
    },
    {
        "id": "G04",
        "topic": "Federated learning",
        "title": "Secure Aggregation in Federated Learning",
        "abstract": (
            "We implement secure aggregation in a federated "
            "learning system involving 50 participating clients. "
            "Individual client updates are masked before transmission, "
            "allowing the server to recover the aggregate update "
            "without directly observing individual updates. "
            "The study evaluates functional correctness."
        ),
        "questions": [
            (
                "answered",
                (
                    "What mechanism is used to prevent the server "
                    "from directly observing individual client updates?"
                ),
            ),
            (
                "partially_answered",
                (
                    "What privacy mechanism is used, and how much "
                    "network bandwidth does it require?"
                ),
            ),
            (
                "insufficient_evidence",
                (
                    "What formal differential privacy epsilon "
                    "guarantee does the system provide?"
                ),
            ),
        ],
    },
    {
        "id": "G05",
        "topic": "Computer vision",
        "title": "Image Classification with Lightweight Transformers",
        "abstract": (
            "We evaluate a lightweight vision transformer "
            "on Dataset A. The proposed model achieves "
            "92.4% classification accuracy, compared with "
            "89.1% for the convolutional baseline. "
            "The evaluation uses a fixed test split of Dataset A."
        ),
        "questions": [
            (
                "answered",
                (
                    "What classification accuracy did the proposed "
                    "vision transformer achieve on Dataset A?"
                ),
            ),
            (
                "partially_answered",
                (
                    "What classification accuracy and inference "
                    "speed did the transformer achieve on Dataset A?"
                ),
            ),
            (
                "insufficient_evidence",
                (
                    "What classification accuracy did the transformer "
                    "achieve on Dataset B?"
                ),
            ),
        ],
    },
    {
        "id": "G06",
        "topic": "Reinforcement learning",
        "title": "Reward Shaping for Autonomous Navigation",
        "abstract": (
            "We evaluate reward shaping in a simulated "
            "autonomous navigation environment. "
            "The proposed method increases mean episodic reward "
            "from 120 to 156 over 500 evaluation episodes. "
            "The study reports empirical performance "
            "in the evaluated environment."
        ),
        "questions": [
            (
                "answered",
                "How did reward shaping affect mean episodic reward?",
            ),
            (
                "partially_answered",
                (
                    "How did reward shaping affect mean episodic "
                    "reward and training convergence time?"
                ),
            ),
            (
                "insufficient_evidence",
                (
                    "What mathematical proof establishes that "
                    "the learned policy is globally optimal?"
                ),
            ),
        ],
    },
]


def build_cases():
    cases = []

    for group in EVIDENCE_GROUPS:
        for index, (expected, query) in enumerate(group["questions"], start=1):
            cases.append(
                {
                    "case_id": f"{group['id']}_Q{index}",
                    "group_id": group["id"],
                    "topic": group["topic"],
                    "query": query,
                    "expected_status": expected,
                    "title": group["title"],
                    "abstract": group["abstract"],
                }
            )

    return cases


def format_evidence(case):
    return f"[S1]\nTitle: {case['title']}\nAbstract: {case['abstract']}"


def evaluate_case(case, config, client):
    messages = build_messages(
        query=case["query"],
        evidence_context=format_evidence(case),
    )

    source_registry = {
        "S1": {
            "paper_id": case["group_id"],
            "title": case["title"],
        }
    }

    start = time.perf_counter()

    answer = synthesize_answer(
        messages=messages,
        config=config,
        client=client,
    )

    latency = time.perf_counter() - start

    validation_errors = validate_response(
        answer=answer,
        source_registry=source_registry,
    )

    expected = case["expected_status"]
    predicted = answer.status

    if validation_errors:
        outcome = "invalid_response"
    elif expected == predicted:
        outcome = "correct"
    elif STATUS_LEVELS[predicted] > STATUS_LEVELS[expected]:
        outcome = "over_answered"
    else:
        outcome = "under_answered"

    return {
        **case,
        "predicted_status": predicted,
        "correct": outcome == "correct",
        "outcome": outcome,
        "validation_errors": validation_errors,
        "claim_count": len(answer.claims),
        "limitation_count": len(answer.limitations),
        "answer": answer.model_dump(mode="json"),
        "latency_seconds": latency,
    }


def safe_divide(numerator, denominator):
    return numerator / denominator if denominator else None


def calculate_metrics(results):
    completed = [result for result in results if result["outcome"] != "execution_error"]

    valid = [result for result in completed if result["outcome"] != "invalid_response"]

    counts = Counter(result["outcome"] for result in results)

    unanswerable_cases = [
        result
        for result in valid
        if result["expected_status"] == "insufficient_evidence"
    ]

    answerable_cases = [
        result
        for result in valid
        if result["expected_status"] != "insufficient_evidence"
    ]

    false_answers = sum(
        result["predicted_status"] != "insufficient_evidence"
        for result in unanswerable_cases
    )

    false_abstentions = sum(
        result["predicted_status"] == "insufficient_evidence"
        for result in answerable_cases
    )

    per_status = {}

    for status in STATUSES:
        expected_cases = [
            result for result in results if result["expected_status"] == status
        ]

        correct = sum(result["correct"] for result in expected_cases)

        per_status[status] = {
            "count": len(expected_cases),
            "correct": correct,
            "accuracy": safe_divide(correct, len(expected_cases)),
        }

    return {
        "total_cases": len(results),
        "completed_cases": len(completed),
        "valid_responses": len(valid),
        "correct": counts["correct"],
        "accuracy": safe_divide(counts["correct"], len(results)),
        "valid_response_accuracy": safe_divide(counts["correct"], len(valid)),
        "over_answered": counts["over_answered"],
        "under_answered": counts["under_answered"],
        "invalid_responses": counts["invalid_response"],
        "execution_errors": counts["execution_error"],
        "false_answers": false_answers,
        "false_answer_rate": safe_divide(false_answers, len(unanswerable_cases)),
        "false_abstentions": false_abstentions,
        "false_abstention_rate": safe_divide(false_abstentions, len(answerable_cases)),
        "per_status": per_status,
        "total_synthesis_seconds": sum(
            result["latency_seconds"] for result in completed
        ),
    }


def build_confusion_matrix(results):
    matrix = {
        expected: {predicted: 0 for predicted in STATUSES} for expected in STATUSES
    }

    for result in results:
        if result["outcome"] in (
            "execution_error",
            "invalid_response",
        ):
            continue

        expected = result["expected_status"]
        predicted = result["predicted_status"]

        matrix[expected][predicted] += 1

    return matrix


def main():
    load_dotenv(PROJECT_ROOT / "backend" / ".env")

    client = Groq(api_key=os.environ["GROQ_API_KEY"])

    config = GROQ_GPT_OSS_120B

    cases = build_cases()
    results = []

    start = time.perf_counter()

    print(f"Model: {config.model_name}")
    print(f"Evaluation cases: {len(cases)}")
    print("=" * 70)

    for index, case in enumerate(cases):
        print(f"\n[{index + 1}/{len(cases)}] {case['case_id']} | {case['topic']}")

        print(f"Query: {case['query']}")
        print(f"Expected: {case['expected_status']}")

        try:
            result = evaluate_case(
                case=case,
                config=config,
                client=client,
            )

            print(f"Predicted: {result['predicted_status']}")
            print(f"Outcome: {result['outcome']}")
            print(f"Latency: {result['latency_seconds']:.2f}s")

            if result["validation_errors"]:
                print(
                    "Validation errors:",
                    result["validation_errors"],
                )

        except Exception as exc:  # noqa: BLE001
            result = {
                **case,
                "predicted_status": None,
                "correct": False,
                "outcome": "execution_error",
                "error": str(exc),
                "latency_seconds": None,
            }

            print(f"Execution error: {exc}")

        results.append(result)

        if index < len(cases) - 1:
            time.sleep(REQUEST_DELAY_SECONDS)

    metrics = calculate_metrics(results)
    confusion_matrix = build_confusion_matrix(results)

    print("\nOVERALL METRICS")
    print("=" * 70)

    for key, value in metrics.items():
        if key != "per_status":
            print(f"{key}: {value}")

    print("\nPER-STATUS PERFORMANCE")
    print("=" * 70)

    print(pd.DataFrame(metrics["per_status"]).T.round(4).to_string())

    print("\nCONFUSION MATRIX")
    print("Rows: expected | Columns: predicted")
    print("=" * 70)

    print(
        pd.DataFrame.from_dict(
            confusion_matrix,
            orient="index",
        ).to_string()
    )

    print("\nFAILED CASES")
    print("=" * 70)

    for result in results:
        if result["correct"]:
            continue

        print(f"\nCase: {result['case_id']}")
        print(f"Query: {result['query']}")
        print(f"Expected: {result['expected_status']}")
        print(f"Predicted: {result['predicted_status']}")
        print(f"Outcome: {result['outcome']}")

        if "answer" in result:
            print(
                json.dumps(
                    result["answer"],
                    indent=2,
                )
            )

    output = {
        "model": config.model_name,
        "dataset_type": "controlled_synthetic",
        "metrics": metrics,
        "confusion_matrix": confusion_matrix,
        "results": results,
        "total_wall_seconds": time.perf_counter() - start,
    }

    with open(OUTPUT_PATH, "w", encoding="utf-8") as file:
        json.dump(
            output,
            file,
            indent=2,
            allow_nan=False,
        )

    print(f"\nResults saved to: {OUTPUT_PATH}")
    print(f"Total experiment time: {output['total_wall_seconds']:.2f}s")


if __name__ == "__main__":
    main()
