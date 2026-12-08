from time import perf_counter

from groq import APIError, Groq
from pydantic import ValidationError

from backend.app.services.agent.claim_verification import (
    ClaimVerificationError,
    VerificationPromptVersion,
    build_batch_verification_messages,
    get_verification_prompt,
    verify_claims,
)
from backend.app.services.agent.model_config import ModelConfig
from backend.app.services.agent.response_schema import ResearchAnswer
from backend.app.services.agent.tokenization import count_tokens

DEFAULT_VERIFICATION_BATCH_SIZE = 5


def build_verification_cases(
    answer: ResearchAnswer,
    included_papers: list[dict],
) -> list[dict]:

    if not answer.claims:
        return []

    evidence_registry = {}

    for paper in included_papers:
        source_id = paper["source_id"]

        if source_id in evidence_registry:
            raise ValueError(f"Duplicate evidence source ID: {source_id}")

        evidence_registry[source_id] = paper

    cases = []

    for index, claim in enumerate(
        answer.claims,
        start=1,
    ):
        claim_id = f"C{index}"

        evidence = []

        for source_id in claim.citations:
            if source_id not in evidence_registry:
                raise ValueError(
                    f"Unknown evidence source {source_id} for claim {claim_id}."
                )

            abstract = evidence_registry[source_id]["abstract"]

            if not abstract.strip():
                raise ValueError(f"Empty abstract for source {source_id}.")

            evidence.append(
                {
                    "source_id": source_id,
                    "abstract": abstract,
                }
            )

        if not evidence:
            raise ValueError(f"No evidence for claim {claim_id}.")

        cases.append(
            {
                "id": claim_id,
                "claim": claim.text,
                "evidence": evidence,
            }
        )

    return cases


def validate_verification_budget(
    cases: list[dict],
    config: ModelConfig,
    prompt_version: VerificationPromptVersion,
) -> None:

    messages = build_batch_verification_messages(
        cases=cases,
        prompt_version=prompt_version,
    )

    prompt_tokens = sum(
        count_tokens(
            message["content"],
            encoding_name=config.encoding_name,
        )
        for message in messages
    )

    estimated_total_tokens = (
        prompt_tokens + config.max_completion_tokens + config.formatting_allowance
    )

    if estimated_total_tokens > config.context_window:
        raise ClaimVerificationError(
            "Verification batch exceeds the estimated context window budget."
        )


def aggregate_verification_usage(
    batches: list[dict],
) -> dict:

    usage = {}

    for field in (
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
    ):
        values = [batch.get(field) for batch in batches]

        usage[field] = (
            sum(values) if all(value is not None for value in values) else None
        )

    return usage


def verify_answer(
    answer: ResearchAnswer,
    included_papers: list[dict],
    config: ModelConfig,
    client: Groq,
    batch_size: int = DEFAULT_VERIFICATION_BATCH_SIZE,
    prompt_version: VerificationPromptVersion = "v1",
) -> dict:

    if batch_size <= 0:
        raise ValueError("Verification batch size must be positive.")

    get_verification_prompt(prompt_version)

    start = perf_counter()

    cases = build_verification_cases(
        answer=answer,
        included_papers=included_papers,
    )

    verdicts_by_id = {}
    batch_metadata = []
    failures = []

    for offset in range(
        0,
        len(cases),
        batch_size,
    ):
        batch = cases[offset : offset + batch_size]

        batch_number = offset // batch_size + 1

        claim_ids = [case["id"] for case in batch]

        try:
            validate_verification_budget(
                cases=batch,
                config=config,
                prompt_version=prompt_version,
            )

            verdicts, metadata = verify_claims(
                cases=batch,
                config=config,
                client=client,
                max_completion_tokens=(config.max_completion_tokens),
                prompt_version=prompt_version,
            )

        except (
            APIError,
            ValidationError,
            ClaimVerificationError,
        ) as exc:
            failures.append(
                {
                    "batch_number": batch_number,
                    "claim_ids": claim_ids,
                    "error_type": type(exc).__name__,
                }
            )

            # Stop after the first failed batch.
            # Do not repeatedly call an unavailable
            # or rate-limited provider.
            break

        for verdict in verdicts:
            verdicts_by_id[verdict.claim_id] = verdict

        batch_metadata.append(
            {
                "batch_number": batch_number,
                "claim_ids": claim_ids,
                **metadata,
            }
        )

    claim_results = []

    label_counts = {
        "entailment": 0,
        "neutral": 0,
        "contradiction": 0,
        "unverified": 0,
    }

    for index, case in enumerate(cases):
        claim_id = case["id"]

        verdict = verdicts_by_id.get(claim_id)

        label = verdict.label if verdict is not None else "unverified"

        label_counts[label] += 1

        claim_results.append(
            {
                "claim_id": claim_id,
                "claim_index": index,
                "text": case["claim"],
                "citations": [source["source_id"] for source in case["evidence"]],
                "label": label,
                "explanation": (verdict.explanation if verdict is not None else None),
            }
        )

    claim_count = len(cases)

    evaluated_claim_count = len(verdicts_by_id)

    if claim_count == 0:
        status = "not_applicable"

    elif evaluated_claim_count == claim_count:
        status = "completed"

    elif evaluated_claim_count == 0:
        status = "failed"

    else:
        status = "partial"

    return {
        "status": status,
        "mode": "observation",
        "model": config.model_name,
        "prompt_version": prompt_version,
        "batch_size": batch_size,
        "claim_count": claim_count,
        "evaluated_claim_count": evaluated_claim_count,
        "unevaluated_claim_count": (claim_count - evaluated_claim_count),
        "label_counts": label_counts,
        "claims": claim_results,
        "failures": failures,
        "performance": {
            "latency_seconds": (perf_counter() - start),
            "successful_batches": len(batch_metadata),
            "failed_batches": len(failures),
            "successful_batch_token_usage": (
                aggregate_verification_usage(batch_metadata)
            ),
        },
        "batches": batch_metadata,
    }
