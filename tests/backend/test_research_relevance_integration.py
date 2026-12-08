from copy import deepcopy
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


@pytest.fixture
def pipeline(monkeypatch):
    paper = {
        "paper_id": "P1",
        "title": "Example research paper",
        "abstract": "The proposed method improves accuracy.",
        "similarity": 0.65,
    }

    relevance_report = {
        "status": "completed",
        "mode": "observation",
        "candidate_count": 1,
        "scored_candidate_count": 1,
        "selected_evidence_count": 1,
    }

    def assemble(**kwargs):
        result = {
            "query": kwargs["query"],
            "selected_evidence": [paper],
            "remaining_candidates": [],
        }

        if kwargs.get("enable_relevance_diagnostics"):
            result["relevance"] = deepcopy(relevance_report)

        return result

    assembly = Mock(side_effect=assemble)

    context = Mock(
        return_value={
            "primary": {
                "context": ("[S1]\nThe proposed method improves accuracy."),
                "included_papers": [paper],
                "tokens_used": 20,
                "unused_budget": 980,
            },
            "source_registry": {
                "S1": paper,
            },
            "recommendations": [],
        }
    )

    synthesis = Mock(
        return_value=ResearchAnswer(
            status="answered",
            claims=[
                ResearchClaim(
                    text="The proposed method improves accuracy.",
                    citations=["S1"],
                )
            ],
            limitations=[],
        )
    )

    verification = Mock(
        return_value={
            "status": "completed",
            "mode": "observation",
        }
    )

    monkeypatch.setattr(
        research_service,
        "assemble_evidence",
        assembly,
    )

    monkeypatch.setattr(
        research_service,
        "build_evidence_context",
        context,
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
        "assembly": assembly,
        "context": context,
        "synthesis": synthesis,
        "verification": verification,
        "relevance_report": relevance_report,
        "client": Mock(),
    }


def run_research(pipeline, **kwargs):
    return research_service.research(
        query="How does the method improve accuracy?",
        config=GROQ_GPT_OSS_120B,
        client=pipeline["client"],
        **kwargs,
    )


def test_relevance_disabled_by_default(pipeline):
    result = run_research(pipeline)

    assert "relevance" not in result

    kwargs = pipeline["assembly"].call_args.kwargs

    assert not kwargs.get("enable_relevance_diagnostics", False)


def test_relevance_enabled(pipeline):
    result = run_research(
        pipeline,
        enable_relevance_diagnostics=True,
    )

    assert result["relevance"] == pipeline["relevance_report"]

    kwargs = pipeline["assembly"].call_args.kwargs

    assert kwargs["enable_relevance_diagnostics"] is True


def test_relevance_preserves_research_response(pipeline):
    baseline = run_research(pipeline)

    observed = run_research(
        pipeline,
        enable_relevance_diagnostics=True,
    )

    observed.pop("relevance")

    assert baseline == observed


def test_relevance_does_not_repeat_pipeline_calls(pipeline):
    run_research(
        pipeline,
        enable_relevance_diagnostics=True,
    )

    pipeline["assembly"].assert_called_once()
    pipeline["context"].assert_called_once()
    pipeline["synthesis"].assert_called_once()
    pipeline["verification"].assert_not_called()


def test_relevance_and_verification_can_coexist(pipeline):
    result = run_research(
        pipeline,
        enable_relevance_diagnostics=True,
        enable_verification=True,
    )

    assert "relevance" in result
    assert "verification" in result

    assert result["relevance"]["mode"] == "observation"
    assert result["verification"]["mode"] == "observation"

    pipeline["assembly"].assert_called_once()
    pipeline["synthesis"].assert_called_once()
    pipeline["verification"].assert_called_once()


def test_verification_without_relevance(pipeline):
    result = run_research(
        pipeline,
        enable_verification=True,
    )

    assert "verification" in result
    assert "relevance" not in result


def test_relevance_preserves_abstention(pipeline):
    pipeline["synthesis"].return_value = ResearchAnswer(
        status="insufficient_evidence",
        claims=[],
        limitations=["The evidence does not answer the question."],
    )

    result = run_research(
        pipeline,
        enable_relevance_diagnostics=True,
    )

    assert result["answer"].status == "insufficient_evidence"
    assert result["answer"].claims == []
    assert "relevance" in result


def test_relevance_with_empty_evidence(pipeline):
    pipeline["assembly"].side_effect = None

    pipeline["assembly"].return_value = {
        "query": "How does the method improve accuracy?",
        "selected_evidence": [],
        "remaining_candidates": [],
        "relevance": {
            "status": "no_candidates",
            "mode": "observation",
            "candidate_count": 0,
        },
    }

    pipeline["context"].return_value = {
        "primary": {
            "context": "",
            "included_papers": [],
            "tokens_used": 0,
            "unused_budget": 1000,
        },
        "source_registry": {},
        "recommendations": [],
    }

    result = run_research(
        pipeline,
        enable_relevance_diagnostics=True,
    )

    assert result["answer"].status == "insufficient_evidence"
    assert result["answer"].claims == []
    assert result["relevance"]["status"] == "no_candidates"

    pipeline["synthesis"].assert_not_called()
    pipeline["verification"].assert_not_called()
