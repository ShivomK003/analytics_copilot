from unittest.mock import Mock

import pytest

from backend.app.services.agent import research_service
from backend.app.services.agent.model_config import (
    GROQ_GPT_OSS_120B,
)
from backend.app.services.agent.response_schema import (
    ResearchAnswer,
    ResearchClaim,
)
from backend.app.services.agent.response_validation import (
    ResponseValidationError,
)


@pytest.fixture
def pipeline(monkeypatch):

    papers = [
        {
            "source_id": "S1",
            "paper_id": "paper-1",
            "title": "Example research paper",
            "abstract": "Method A reduces inference cost.",
        }
    ]

    answer = ResearchAnswer(
        status="answered",
        claims=[
            ResearchClaim(
                text="Method A reduces inference cost.",
                citations=["S1"],
            )
        ],
        limitations=[],
    )

    evidence_result = {
        "primary": {
            "context": ("[S1]\nMethod A reduces inference cost."),
            "included_papers": papers,
            "tokens_used": 100,
            "unused_budget": 1000,
        },
        "source_registry": {
            "S1": {
                "paper_id": "paper-1",
                "title": "Example research paper",
            }
        },
        "recommendations": [],
    }

    verification_report = {
        "status": "completed",
        "mode": "observation",
        "label_counts": {
            "entailment": 0,
            "neutral": 1,
            "contradiction": 0,
            "unverified": 0,
        },
    }

    assembly = Mock(return_value={})

    packing = Mock(return_value=evidence_result)

    synthesis = Mock(return_value=answer)

    verification = Mock(return_value=verification_report)

    monkeypatch.setattr(
        research_service,
        "assemble_evidence",
        assembly,
    )

    monkeypatch.setattr(
        research_service,
        "build_evidence_context",
        packing,
    )

    monkeypatch.setattr(
        research_service,
        "synthesize_answer",
        synthesis,
    )

    monkeypatch.setattr(
        research_service,
        "verify_answer",
        verification,
    )

    return {
        "papers": papers,
        "answer": answer,
        "evidence_result": evidence_result,
        "verification_report": verification_report,
        "assembly": assembly,
        "packing": packing,
        "synthesis": synthesis,
        "verification": verification,
        "client": Mock(),
    }


def run_research(pipeline, **kwargs):

    return research_service.research(
        query="How can inference costs be reduced?",
        config=GROQ_GPT_OSS_120B,
        client=pipeline["client"],
        **kwargs,
    )


def test_verification_disabled_by_default(pipeline):

    result = run_research(pipeline)

    pipeline["verification"].assert_not_called()

    assert "verification" not in result


def test_verification_enabled(pipeline):

    result = run_research(
        pipeline,
        enable_verification=True,
    )

    pipeline["verification"].assert_called_once()

    assert result["verification"] == pipeline["verification_report"]


def test_verifier_receives_original_evidence(pipeline):

    run_research(
        pipeline,
        enable_verification=True,
    )

    pipeline["verification"].assert_called_once_with(
        answer=pipeline["answer"],
        included_papers=pipeline["papers"],
        config=GROQ_GPT_OSS_120B,
        client=pipeline["client"],
    )


def test_verification_preserves_original_answer(pipeline):

    original = pipeline["answer"].model_dump()

    result = run_research(
        pipeline,
        enable_verification=True,
    )

    assert result["answer"].model_dump() == original

    assert result["answer"].status == "answered"

    assert len(result["answer"].claims) == 1


def test_invalid_citations_prevent_verification(pipeline):

    pipeline["answer"].claims[0].citations = ["S99"]

    with pytest.raises(ResponseValidationError):
        run_research(
            pipeline,
            enable_verification=True,
        )

    pipeline["verification"].assert_not_called()


def test_no_evidence_skips_synthesis(
    pipeline,
    monkeypatch,
):

    from backend.app.services.agent.answer_verification import (
        verify_answer,
    )

    pipeline["evidence_result"]["primary"] = {
        "context": "",
        "included_papers": [],
        "tokens_used": 0,
        "unused_budget": 1000,
    }

    pipeline["evidence_result"]["source_registry"] = {}

    monkeypatch.setattr(
        research_service,
        "verify_answer",
        verify_answer,
    )

    result = run_research(
        pipeline,
        enable_verification=True,
    )

    pipeline["synthesis"].assert_not_called()

    assert result["answer"].status == "insufficient_evidence"

    assert result["verification"]["status"] == "not_applicable"

    assert result["verification"]["claim_count"] == 0

    pipeline["client"].chat.completions.create.assert_not_called()


@pytest.mark.parametrize(
    "status",
    ["failed", "partial"],
)
def test_verification_failure_preserves_answer(
    pipeline,
    status,
):

    pipeline["verification"].return_value = {
        "status": status,
        "mode": "observation",
    }

    original = pipeline["answer"].model_dump()

    result = run_research(
        pipeline,
        enable_verification=True,
    )

    assert result["verification"]["status"] == status

    assert result["answer"].model_dump() == original


def test_verification_does_not_repeat_retrieval(pipeline):

    run_research(
        pipeline,
        enable_verification=True,
    )

    pipeline["assembly"].assert_called_once()

    pipeline["packing"].assert_called_once()

    pipeline["synthesis"].assert_called_once()

    pipeline["verification"].assert_called_once()
