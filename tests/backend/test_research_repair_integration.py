from unittest.mock import Mock

import pytest

from backend.app.services.agent import research_service
from backend.app.services.agent.model_config import (
    GROQ_GPT_OSS_120B,
)
from backend.app.services.agent.response_repair import (
    REPAIR_INSTRUCTIONS,
    ResponseRepairError,
)
from backend.app.services.agent.response_schema import (
    ResearchAnswer,
    ResearchClaim,
)
from backend.app.services.agent.response_validation import (
    ResponseValidationError,
)
from backend.app.services.agent.synthesis import SynthesisError


@pytest.fixture
def pipeline(monkeypatch):

    paper = {
        "paper_id": "P1",
        "title": "Example Research Paper",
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
            "selected_evidence": [paper],
            "remaining_candidates": [],
        }

        if kwargs.get("enable_relevance_diagnostics"):
            result["relevance"] = relevance_report

        return result

    assembly = Mock(side_effect=assemble)

    context = Mock(
        return_value={
            "primary": {
                "context": (
                    "[S1]\n"
                    "Title: Example Research Paper\n"
                    "Abstract: The proposed method "
                    "improves accuracy."
                ),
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

    valid_answer = ResearchAnswer(
        status="answered",
        claims=[
            ResearchClaim(
                text="The proposed method improves accuracy.",
                citations=["S1"],
            )
        ],
        limitations=[],
    )

    invalid_answer = ResearchAnswer(
        status="answered",
        claims=[
            ResearchClaim(
                text="The proposed method improves accuracy.",
                citations=["S999"],
            )
        ],
        limitations=[],
    )

    synthesis = Mock(return_value=valid_answer)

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
        "paper": paper,
        "assembly": assembly,
        "context": context,
        "synthesis": synthesis,
        "verification": verification,
        "valid_answer": valid_answer,
        "invalid_answer": invalid_answer,
        "relevance_report": relevance_report,
        "client": Mock(),
    }


def run_research(pipeline, **kwargs):
    return research_service.research(
        query="Does the proposed method improve accuracy?",
        config=GROQ_GPT_OSS_120B,
        client=pipeline["client"],
        **kwargs,
    )


def test_repair_disabled_by_default(pipeline):

    result = run_research(pipeline)

    assert "repair" not in result
    assert result["answer"] == pipeline["valid_answer"]
    assert pipeline["synthesis"].call_count == 1


def test_valid_answer_does_not_require_repair(pipeline):

    result = run_research(
        pipeline,
        enable_response_repair=True,
    )

    assert result["answer"] == pipeline["valid_answer"]

    assert result["repair"] == {
        "status": "not_required",
        "synthesis_attempts": 1,
        "repair_attempts": 0,
        "initial_error_type": None,
    }

    assert pipeline["synthesis"].call_count == 1


def test_invalid_citation_is_repaired(pipeline):

    pipeline["synthesis"].side_effect = [
        pipeline["invalid_answer"],
        pipeline["valid_answer"],
    ]

    result = run_research(
        pipeline,
        enable_response_repair=True,
    )

    assert result["answer"] == pipeline["valid_answer"]

    assert result["repair"] == {
        "status": "repaired",
        "synthesis_attempts": 2,
        "repair_attempts": 1,
        "initial_error_type": "ResponseValidationError",
    }

    assert pipeline["synthesis"].call_count == 2


def test_disabled_repair_preserves_validation_failure(
    pipeline,
):

    pipeline["synthesis"].return_value = pipeline["invalid_answer"]

    with pytest.raises(ResponseValidationError):
        run_research(pipeline)

    assert pipeline["synthesis"].call_count == 1


def test_repair_preserves_original_evidence(pipeline):

    pipeline["synthesis"].side_effect = [
        pipeline["invalid_answer"],
        pipeline["valid_answer"],
    ]

    run_research(
        pipeline,
        enable_response_repair=True,
    )

    initial_messages = pipeline["synthesis"].call_args_list[0].args[0]

    repair_messages = pipeline["synthesis"].call_args_list[1].args[0]

    assert "[S1]" in initial_messages[1]["content"]

    assert pipeline["paper"]["abstract"] in initial_messages[1]["content"]

    assert repair_messages[1] == initial_messages[1]

    assert REPAIR_INSTRUCTIONS in repair_messages[0]["content"]

    assert REPAIR_INSTRUCTIONS not in initial_messages[0]["content"]


def test_repair_preserves_config_and_client(pipeline):

    pipeline["synthesis"].side_effect = [
        pipeline["invalid_answer"],
        pipeline["valid_answer"],
    ]

    run_research(
        pipeline,
        enable_response_repair=True,
    )

    for call in pipeline["synthesis"].call_args_list:
        _, config, client = call.args

        assert config is GROQ_GPT_OSS_120B
        assert client is pipeline["client"]


def test_repair_does_not_repeat_retrieval(pipeline):

    pipeline["synthesis"].side_effect = [
        pipeline["invalid_answer"],
        pipeline["valid_answer"],
    ]

    run_research(
        pipeline,
        enable_response_repair=True,
    )

    assert pipeline["assembly"].call_count == 1
    assert pipeline["context"].call_count == 1
    assert pipeline["synthesis"].call_count == 2


def test_synthesis_error_is_repaired(pipeline):

    pipeline["synthesis"].side_effect = [
        SynthesisError("Invalid model output."),
        pipeline["valid_answer"],
    ]

    result = run_research(
        pipeline,
        enable_response_repair=True,
    )

    assert result["answer"] == pipeline["valid_answer"]
    assert result["repair"]["status"] == "repaired"

    assert result["repair"]["initial_error_type"] == "SynthesisError"


def test_failed_repair_prevents_verification(pipeline):

    pipeline["synthesis"].return_value = pipeline["invalid_answer"]

    with pytest.raises(ResponseRepairError):
        run_research(
            pipeline,
            enable_response_repair=True,
            enable_verification=True,
        )

    assert pipeline["synthesis"].call_count == 2
    pipeline["verification"].assert_not_called()


def test_verification_receives_repaired_answer(pipeline):

    pipeline["synthesis"].side_effect = [
        pipeline["invalid_answer"],
        pipeline["valid_answer"],
    ]

    result = run_research(
        pipeline,
        enable_response_repair=True,
        enable_verification=True,
    )

    pipeline["verification"].assert_called_once()

    verification_kwargs = pipeline["verification"].call_args.kwargs

    assert verification_kwargs["answer"] == pipeline["valid_answer"]

    assert verification_kwargs["included_papers"] == [pipeline["paper"]]

    assert result["repair"]["status"] == "repaired"
    assert result["verification"]["status"] == "completed"


def test_all_optional_capabilities_coexist(pipeline):

    pipeline["synthesis"].side_effect = [
        pipeline["invalid_answer"],
        pipeline["valid_answer"],
    ]

    result = run_research(
        pipeline,
        enable_response_repair=True,
        enable_verification=True,
        enable_relevance_diagnostics=True,
    )

    assert result["repair"]["status"] == "repaired"

    assert result["verification"]["status"] == "completed"

    assert result["relevance"] == pipeline["relevance_report"]

    assert pipeline["assembly"].call_count == 1
    assert pipeline["context"].call_count == 1
    assert pipeline["synthesis"].call_count == 2
    assert pipeline["verification"].call_count == 1


def test_empty_evidence_skips_repair(pipeline):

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
        enable_response_repair=True,
    )

    assert result["answer"].status == "insufficient_evidence"

    assert result["repair"] == {
        "status": "not_applicable",
        "synthesis_attempts": 0,
        "repair_attempts": 0,
        "initial_error_type": None,
    }

    pipeline["synthesis"].assert_not_called()


def test_valid_abstention_does_not_trigger_repair(
    pipeline,
):

    pipeline["synthesis"].return_value = ResearchAnswer(
        status="insufficient_evidence",
        claims=[],
        limitations=["The supplied evidence is insufficient."],
    )

    result = run_research(
        pipeline,
        enable_response_repair=True,
    )

    assert result["answer"].status == "insufficient_evidence"

    assert result["repair"]["status"] == "not_required"
    assert pipeline["synthesis"].call_count == 1


def test_repair_preserves_response_contract(pipeline):

    baseline = run_research(pipeline)

    enabled = run_research(
        pipeline,
        enable_response_repair=True,
    )

    assert {key: value for key, value in enabled.items() if key != "repair"} == baseline
