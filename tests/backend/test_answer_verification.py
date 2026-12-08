from dataclasses import replace
from unittest.mock import Mock, patch

import pytest

from backend.app.services.agent.answer_verification import (
    aggregate_verification_usage,
    build_verification_cases,
    validate_verification_budget,
    verify_answer,
)
from backend.app.services.agent.claim_verification import (
    ClaimVerdict,
    ClaimVerificationError,
)
from backend.app.services.agent.model_config import (
    GROQ_GPT_OSS_120B,
)
from backend.app.services.agent.response_schema import (
    ResearchAnswer,
    ResearchClaim,
)

MODULE = "backend.app.services.agent.answer_verification"


@pytest.fixture
def papers():
    return [
        {
            "source_id": "S1",
            "paper_id": "paper-1",
            "abstract": "Method A achieved 80% accuracy.",
        },
        {
            "source_id": "S2",
            "paper_id": "paper-2",
            "abstract": "Method B reduced inference cost.",
        },
        {
            "source_id": "S3",
            "paper_id": "paper-3",
            "abstract": "Unrelated research evidence.",
        },
    ]


@pytest.fixture
def answer():
    return ResearchAnswer(
        status="answered",
        claims=[
            ResearchClaim(
                text="Method A achieved 80% accuracy.",
                citations=["S1"],
            ),
            ResearchClaim(
                text="Method B reduced inference cost.",
                citations=["S2"],
            ),
        ],
        limitations=[],
    )


@pytest.fixture
def empty_answer():
    return ResearchAnswer(
        status="insufficient_evidence",
        claims=[],
        limitations=["No relevant evidence."],
    )


@pytest.fixture
def client():
    return Mock()


def mock_batch_result(
    cases,
    **kwargs,
):
    return (
        [
            ClaimVerdict(
                claim_id=case["id"],
                label="entailment",
                explanation="Supported by evidence.",
            )
            for case in cases
        ],
        {
            "latency_seconds": 0.1,
            "claim_count": len(cases),
            "prompt_tokens": 100,
            "completion_tokens": 50,
            "total_tokens": 150,
        },
    )


# --------------------------------------------------
# Case construction
# --------------------------------------------------


def test_build_cases_count(answer, papers):

    cases = build_verification_cases(
        answer,
        papers,
    )

    assert len(cases) == 2


def test_claim_ids_are_deterministic(answer, papers):

    cases = build_verification_cases(
        answer,
        papers,
    )

    assert [case["id"] for case in cases] == ["C1", "C2"]


def test_claim_text_is_preserved(answer, papers):

    cases = build_verification_cases(
        answer,
        papers,
    )

    assert cases[0]["claim"] == answer.claims[0].text


def test_only_cited_evidence_is_included(
    answer,
    papers,
):

    cases = build_verification_cases(
        answer,
        papers,
    )

    assert cases[0]["evidence"] == [
        {
            "source_id": "S1",
            "abstract": papers[0]["abstract"],
        }
    ]

    assert cases[1]["evidence"] == [
        {
            "source_id": "S2",
            "abstract": papers[1]["abstract"],
        }
    ]


def test_multiple_citations(answer, papers):

    answer.claims[0].citations = ["S2", "S1"]

    cases = build_verification_cases(
        answer,
        papers,
    )

    assert [source["source_id"] for source in cases[0]["evidence"]] == ["S2", "S1"]


def test_unknown_citation_raises(answer, papers):

    answer.claims[0].citations = ["S99"]

    with pytest.raises(
        ValueError,
        match="Unknown evidence source",
    ):
        build_verification_cases(
            answer,
            papers,
        )


def test_duplicate_source_id_raises(answer, papers):

    papers.append(papers[0].copy())

    with pytest.raises(
        ValueError,
        match="Duplicate evidence source ID",
    ):
        build_verification_cases(
            answer,
            papers,
        )


@pytest.mark.parametrize(
    "abstract",
    ["", " ", "\n\t"],
)
def test_blank_abstract_raises(
    answer,
    papers,
    abstract,
):

    papers[0]["abstract"] = abstract

    with pytest.raises(
        ValueError,
        match="Empty abstract",
    ):
        build_verification_cases(
            answer,
            papers,
        )


def test_empty_answer_returns_no_cases(
    empty_answer,
    papers,
):

    assert (
        build_verification_cases(
            empty_answer,
            papers,
        )
        == []
    )


# --------------------------------------------------
# Context budget
# --------------------------------------------------


def test_verification_budget_valid(answer, papers):

    cases = build_verification_cases(
        answer,
        papers,
    )

    validate_verification_budget(
        cases=cases,
        config=GROQ_GPT_OSS_120B,
        prompt_version="v1",
    )


def test_verification_budget_exceeded(answer, papers):

    cases = build_verification_cases(
        answer,
        papers,
    )

    config = replace(
        GROQ_GPT_OSS_120B,
        context_window=100,
    )

    with pytest.raises(
        ClaimVerificationError,
        match="context window budget",
    ):
        validate_verification_budget(
            cases=cases,
            config=config,
            prompt_version="v1",
        )


# --------------------------------------------------
# Token usage
# --------------------------------------------------


def test_aggregate_usage():

    batches = [
        {
            "prompt_tokens": 100,
            "completion_tokens": 50,
            "total_tokens": 150,
        },
        {
            "prompt_tokens": 200,
            "completion_tokens": 75,
            "total_tokens": 275,
        },
    ]

    assert aggregate_verification_usage(batches) == {
        "prompt_tokens": 300,
        "completion_tokens": 125,
        "total_tokens": 425,
    }


def test_missing_usage_remains_unknown():

    batches = [
        {
            "prompt_tokens": 100,
            "completion_tokens": 50,
            "total_tokens": 150,
        },
        {
            "prompt_tokens": None,
            "completion_tokens": None,
            "total_tokens": None,
        },
    ]

    assert aggregate_verification_usage(batches) == {
        "prompt_tokens": None,
        "completion_tokens": None,
        "total_tokens": None,
    }


def test_empty_usage():

    assert aggregate_verification_usage([]) == {
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
    }


# --------------------------------------------------
# Answer verification
# --------------------------------------------------


def test_completed_verification(
    answer,
    papers,
    client,
):

    with patch(
        f"{MODULE}.verify_claims",
        side_effect=mock_batch_result,
    ) as verifier:
        report = verify_answer(
            answer=answer,
            included_papers=papers,
            config=GROQ_GPT_OSS_120B,
            client=client,
        )

    verifier.assert_called_once()

    assert report["status"] == "completed"
    assert report["mode"] == "observation"
    assert report["claim_count"] == 2
    assert report["evaluated_claim_count"] == 2
    assert report["unevaluated_claim_count"] == 0

    assert report["label_counts"] == {
        "entailment": 2,
        "neutral": 0,
        "contradiction": 0,
        "unverified": 0,
    }


def test_default_verification_configuration(
    answer,
    papers,
    client,
):

    with patch(
        f"{MODULE}.verify_claims",
        side_effect=mock_batch_result,
    ) as verifier:
        report = verify_answer(
            answer,
            papers,
            GROQ_GPT_OSS_120B,
            client,
        )

    assert report["batch_size"] == 5
    assert report["prompt_version"] == "v1"

    assert verifier.call_args.kwargs["prompt_version"] == "v1"

    assert (
        verifier.call_args.kwargs["max_completion_tokens"]
        == GROQ_GPT_OSS_120B.max_completion_tokens
    )


def test_multiple_batches(
    answer,
    papers,
    client,
):

    with patch(
        f"{MODULE}.verify_claims",
        side_effect=mock_batch_result,
    ) as verifier:
        report = verify_answer(
            answer,
            papers,
            GROQ_GPT_OSS_120B,
            client,
            batch_size=1,
        )

    assert verifier.call_count == 2

    assert report["performance"]["successful_batches"] == 2

    assert report["performance"]["successful_batch_token_usage"] == {
        "prompt_tokens": 200,
        "completion_tokens": 100,
        "total_tokens": 300,
    }


def test_default_batch_size_splits_six_claims(
    papers,
    client,
):

    answer = ResearchAnswer(
        status="answered",
        claims=[
            ResearchClaim(
                text=f"Claim {index}",
                citations=["S1"],
            )
            for index in range(6)
        ],
        limitations=[],
    )

    with patch(
        f"{MODULE}.verify_claims",
        side_effect=mock_batch_result,
    ) as verifier:
        report = verify_answer(
            answer,
            papers,
            GROQ_GPT_OSS_120B,
            client,
        )

    assert verifier.call_count == 2

    batch_sizes = [len(call.kwargs["cases"]) for call in verifier.call_args_list]

    assert batch_sizes == [5, 1]

    assert report["evaluated_claim_count"] == 6


def test_mixed_verdicts(
    answer,
    papers,
    client,
):

    verdicts = [
        ClaimVerdict(
            claim_id="C1",
            label="neutral",
            explanation="Insufficient evidence.",
        ),
        ClaimVerdict(
            claim_id="C2",
            label="contradiction",
            explanation="Conflicting evidence.",
        ),
    ]

    with patch(
        f"{MODULE}.verify_claims",
        return_value=(verdicts, {}),
    ):
        report = verify_answer(
            answer,
            papers,
            GROQ_GPT_OSS_120B,
            client,
        )

    assert report["status"] == "completed"

    assert report["label_counts"] == {
        "entailment": 0,
        "neutral": 1,
        "contradiction": 1,
        "unverified": 0,
    }


def test_original_answer_is_not_modified(
    answer,
    papers,
    client,
):

    original = answer.model_dump()

    with patch(
        f"{MODULE}.verify_claims",
        side_effect=mock_batch_result,
    ):
        verify_answer(
            answer,
            papers,
            GROQ_GPT_OSS_120B,
            client,
        )

    assert answer.model_dump() == original


def test_claim_order_and_citations_preserved(
    answer,
    papers,
    client,
):

    with patch(
        f"{MODULE}.verify_claims",
        side_effect=mock_batch_result,
    ):
        report = verify_answer(
            answer,
            papers,
            GROQ_GPT_OSS_120B,
            client,
        )

    assert [claim["claim_index"] for claim in report["claims"]] == [0, 1]

    assert report["claims"][0]["citations"] == ["S1"]
    assert report["claims"][1]["citations"] == ["S2"]


def test_empty_answer_skips_verifier(
    empty_answer,
    papers,
    client,
):

    with patch(
        f"{MODULE}.verify_claims",
    ) as verifier:
        report = verify_answer(
            empty_answer,
            papers,
            GROQ_GPT_OSS_120B,
            client,
        )

    verifier.assert_not_called()

    assert report["status"] == "not_applicable"
    assert report["claim_count"] == 0
    assert report["claims"] == []


# --------------------------------------------------
# Failure handling
# --------------------------------------------------


def test_complete_verification_failure(
    answer,
    papers,
    client,
):

    with patch(
        f"{MODULE}.verify_claims",
        side_effect=ClaimVerificationError("Invalid provider response."),
    ):
        report = verify_answer(
            answer,
            papers,
            GROQ_GPT_OSS_120B,
            client,
        )

    assert report["status"] == "failed"
    assert report["evaluated_claim_count"] == 0
    assert report["unevaluated_claim_count"] == 2
    assert report["label_counts"]["unverified"] == 2

    assert all(claim["explanation"] is None for claim in report["claims"])


def test_partial_verification_failure(
    answer,
    papers,
    client,
):

    first_batch = (
        [
            ClaimVerdict(
                claim_id="C1",
                label="entailment",
                explanation="Supported.",
            )
        ],
        {
            "prompt_tokens": 100,
            "completion_tokens": 50,
            "total_tokens": 150,
        },
    )

    with patch(
        f"{MODULE}.verify_claims",
        side_effect=[
            first_batch,
            ClaimVerificationError("Batch failed."),
        ],
    ):
        report = verify_answer(
            answer,
            papers,
            GROQ_GPT_OSS_120B,
            client,
            batch_size=1,
        )

    assert report["status"] == "partial"
    assert report["evaluated_claim_count"] == 1
    assert report["unevaluated_claim_count"] == 1

    assert report["claims"][0]["label"] == "entailment"
    assert report["claims"][1]["label"] == "unverified"

    assert report["failures"][0]["claim_ids"] == ["C2"]


def test_stops_after_failed_batch(
    answer,
    papers,
    client,
):

    with patch(
        f"{MODULE}.verify_claims",
        side_effect=ClaimVerificationError("Provider unavailable."),
    ) as verifier:
        report = verify_answer(
            answer,
            papers,
            GROQ_GPT_OSS_120B,
            client,
            batch_size=1,
        )

    assert verifier.call_count == 1
    assert report["label_counts"]["unverified"] == 2


def test_budget_failure_skips_api(
    answer,
    papers,
    client,
):

    config = replace(
        GROQ_GPT_OSS_120B,
        context_window=100,
    )

    with patch(
        f"{MODULE}.verify_claims",
    ) as verifier:
        report = verify_answer(
            answer,
            papers,
            config,
            client,
        )

    verifier.assert_not_called()

    assert report["status"] == "failed"
    assert report["label_counts"]["unverified"] == 2


def test_programming_errors_are_not_swallowed(
    answer,
    papers,
    client,
):

    with (
        patch(
            f"{MODULE}.verify_claims",
            side_effect=TypeError("Unexpected bug."),
        ),
        pytest.raises(TypeError),
    ):
        verify_answer(
            answer,
            papers,
            GROQ_GPT_OSS_120B,
            client,
        )


@pytest.mark.parametrize(
    "batch_size",
    [0, -1, -10],
)
def test_invalid_batch_size(
    answer,
    papers,
    client,
    batch_size,
):

    with pytest.raises(
        ValueError,
        match="batch size must be positive",
    ):
        verify_answer(
            answer,
            papers,
            GROQ_GPT_OSS_120B,
            client,
            batch_size=batch_size,
        )


def test_invalid_prompt_version(
    answer,
    papers,
    client,
):

    with pytest.raises(
        ValueError,
        match="Unknown verification prompt",
    ):
        verify_answer(
            answer,
            papers,
            GROQ_GPT_OSS_120B,
            client,
            prompt_version="v99",
        )
