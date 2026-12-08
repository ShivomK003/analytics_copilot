from dataclasses import replace
from unittest.mock import Mock, patch

import pytest

from backend.app.services.agent.model_config import (
    GROQ_GPT_OSS_120B,
)
from backend.app.services.agent.prompt_builder import build_messages
from backend.app.services.agent.research_service import research
from backend.app.services.agent.response_schema import ResearchAnswer
from backend.app.services.agent.response_validation import (
    ResponseValidationError,
)
from backend.app.services.agent.synthesis import SynthesisError
from backend.app.services.agent.tokenization import count_tokens

MODULE = "backend.app.services.agent.research_service"


@pytest.fixture
def config():
    return GROQ_GPT_OSS_120B


@pytest.fixture
def client():
    return Mock()


@pytest.fixture
def query():
    return "What are the limitations of diffusion policies?"


@pytest.fixture
def papers():
    return [
        {
            "paper_id": "synthetic-001",
            "title": "Diffusion Policy Limitations",
            "abstract": (
                "Diffusion policies require multiple denoising "
                "steps, increasing inference latency."
            ),
            "arxiv_url": "https://arxiv.org/abs/synthetic-001",
            "pdf_url": "https://arxiv.org/pdf/synthetic-001",
            "selection_rank": 1,
            "retrieval_rank": 2,
            "chunk_index": 0,
            "similarity": 0.85,
        },
        {
            "paper_id": "synthetic-002",
            "title": "Diffusion Policy Generalization",
            "abstract": (
                "Performance decreases when policies encounter "
                "unseen manipulation environments."
            ),
            "arxiv_url": "https://arxiv.org/abs/synthetic-002",
            "pdf_url": "https://arxiv.org/pdf/synthetic-002",
            "selection_rank": 2,
            "retrieval_rank": 1,
            "chunk_index": 0,
            "similarity": 0.79,
        },
    ]


@pytest.fixture
def recommendations():
    return [
        {
            "paper_id": "synthetic-003",
            "title": "Additional Robotics Research",
            "abstract": "This paper studies robotic manipulation.",
        }
    ]


@pytest.fixture
def assembly_result(query, papers, recommendations):
    return {
        "query": query,
        "selected_evidence": papers,
        "remaining_candidates": recommendations,
    }


@pytest.fixture
def generated_answer():
    return ResearchAnswer(
        status="answered",
        claims=[
            {
                "text": "Multiple denoising steps increase latency.",
                "citations": ["S1"],
            },
            {
                "text": "Generalization to unseen environments is limited.",
                "citations": ["S2"],
            },
        ],
        limitations=[],
    )


@pytest.fixture
def mocked_services(assembly_result, generated_answer):
    with (
        patch(
            f"{MODULE}.assemble_evidence",
            return_value=assembly_result,
        ) as assembly,
        patch(
            f"{MODULE}.synthesize_answer",
            return_value=generated_answer,
        ) as synthesis,
    ):
        yield assembly, synthesis


# Successful orchestration


def test_successful_research(query, config, client, mocked_services, generated_answer):
    result = research(query, config, client)

    assert result["query"] == query
    assert result["answer"] == generated_answer
    assert isinstance(result["answer"], ResearchAnswer)


def test_return_contract(query, config, client, mocked_services):
    result = research(query, config, client)

    assert set(result) == {
        "query",
        "answer",
        "source_registry",
        "recommendations",
        "token_budget",
    }


def test_query_is_stripped(query, config, client, mocked_services):
    assembly, _ = mocked_services

    result = research(f"  {query}\n", config, client)

    assert result["query"] == query
    assert assembly.call_args.kwargs["query"] == query


@pytest.mark.parametrize("query", ["", " ", "\n", "\t", " \n\t "])
def test_invalid_query(query, config, client, mocked_services):
    assembly, synthesis = mocked_services

    with pytest.raises(ValueError):
        research(query, config, client)

    assembly.assert_not_called()
    synthesis.assert_not_called()


# Retrieval configuration


def test_default_retrieval_parameters(query, config, client, mocked_services):
    assembly, _ = mocked_services

    research(query, config, client)

    assembly.assert_called_once_with(
        query=query,
        candidate_limit=20,
        evidence_limit=5,
        relevance_weight=0.7,
    )


def test_custom_retrieval_parameters(query, config, client, mocked_services):
    assembly, _ = mocked_services

    research(
        query,
        config,
        client,
        candidate_limit=40,
        evidence_limit=8,
        relevance_weight=0.5,
    )

    assembly.assert_called_once_with(
        query=query,
        candidate_limit=40,
        evidence_limit=8,
        relevance_weight=0.5,
    )


# Evidence and source registry


def test_source_registry(query, config, client, mocked_services):
    result = research(query, config, client)

    registry = result["source_registry"]

    assert set(registry) == {"S1", "S2"}
    assert registry["S1"]["paper_id"] == "synthetic-001"
    assert registry["S2"]["paper_id"] == "synthetic-002"


def test_source_metadata_preserved(query, config, client, mocked_services, papers):
    result = research(query, config, client)

    for index, paper in enumerate(papers, start=1):
        source = result["source_registry"][f"S{index}"]

        for key in (
            "paper_id",
            "title",
            "arxiv_url",
            "pdf_url",
            "selection_rank",
            "retrieval_rank",
            "chunk_index",
            "similarity",
        ):
            assert source[key] == paper[key]


def test_recommendations_preserved(
    query, config, client, mocked_services, recommendations
):
    result = research(query, config, client)

    assert result["recommendations"] == recommendations


def test_zero_recommendation_limit(query, config, client, mocked_services):
    result = research(query, config, client, recommendation_limit=0)

    assert result["recommendations"] == []


# Prompt construction


def test_evidence_in_final_prompt(query, config, client, mocked_services, papers):
    _, synthesis = mocked_services

    research(query, config, client)

    messages = synthesis.call_args.args[0]
    user_prompt = messages[1]["content"]

    for index, paper in enumerate(papers, start=1):
        assert f"[S{index}]" in user_prompt
        assert paper["paper_id"] in user_prompt
        assert paper["title"] in user_prompt
        assert paper["abstract"] in user_prompt


def test_recommendations_excluded_from_prompt(
    query, config, client, mocked_services, recommendations
):
    _, synthesis = mocked_services

    research(query, config, client)

    messages = synthesis.call_args.args[0]
    prompt = messages[1]["content"]

    for paper in recommendations:
        assert paper["paper_id"] not in prompt
        assert paper["title"] not in prompt
        assert paper["abstract"] not in prompt


def test_synthesis_receives_config_and_client(query, config, client, mocked_services):
    _, synthesis = mocked_services

    research(query, config, client)

    synthesis.assert_called_once()

    _, received_config, received_client = synthesis.call_args.args

    assert received_config is config
    assert received_client is client


# Token budgeting


def test_fixed_prompt_tokens(query, config, client, mocked_services):
    result = research(query, config, client)

    expected = sum(
        count_tokens(message["content"], config.encoding_name)
        for message in build_messages(query, "")
    )

    assert result["token_budget"]["fixed_prompt_tokens"] == expected


def test_evidence_budget_formula(query, config, client, mocked_services):
    result = research(query, config, client)
    budget = result["token_budget"]

    expected = (
        config.context_window
        - config.max_completion_tokens
        - config.formatting_allowance
        - budget["fixed_prompt_tokens"]
    )

    assert budget["evidence_budget"] == expected


def test_evidence_cap(query, config, client, mocked_services):
    modified = replace(config, evidence_cap=500)

    result = research(query, modified, client)

    assert result["token_budget"]["evidence_budget"] == 500


def test_evidence_budget_accounting(query, config, client, mocked_services):
    result = research(query, config, client)
    budget = result["token_budget"]

    assert budget["evidence_tokens_used"] > 0
    assert budget["unused_evidence_budget"] >= 0

    assert (
        budget["evidence_tokens_used"] + budget["unused_evidence_budget"]
        == budget["evidence_budget"]
    )


def test_final_prompt_tokens(query, config, client, mocked_services):
    _, synthesis = mocked_services

    result = research(query, config, client)

    messages = synthesis.call_args.args[0]

    expected = sum(
        count_tokens(message["content"], config.encoding_name) for message in messages
    )

    assert result["token_budget"]["final_prompt_tokens"] == expected


def test_estimated_total_tokens(query, config, client, mocked_services):
    result = research(query, config, client)
    budget = result["token_budget"]

    assert budget["estimated_total_tokens"] == (
        budget["final_prompt_tokens"]
        + config.max_completion_tokens
        + config.formatting_allowance
    )

    assert budget["estimated_total_tokens"] <= config.context_window


def test_impossible_fixed_prompt_budget(query, config, client, mocked_services):
    assembly, synthesis = mocked_services

    modified = replace(config, context_window=100)

    with pytest.raises(ValueError):
        research(query, modified, client)

    assembly.assert_not_called()
    synthesis.assert_not_called()


def test_final_context_window_overflow(query, config, client, mocked_services):
    _, synthesis = mocked_services

    original_builder = build_messages

    def oversized_final_prompt(query, evidence_context):
        messages = original_builder(query, evidence_context)

        if evidence_context:
            messages[1]["content"] += " extra" * 2000

        return messages

    modified = replace(
        config,
        context_window=4000,
    )

    with (
        patch(
            f"{MODULE}.build_messages",
            side_effect=oversized_final_prompt,
        ),
        pytest.raises(ValueError, match="context window"),
    ):
        research(query, modified, client)

    synthesis.assert_not_called()


# Empty evidence and abstention


def test_no_retrieved_papers(query, config, client, mocked_services):
    assembly, synthesis = mocked_services

    assembly.return_value = {
        "query": query,
        "selected_evidence": [],
        "remaining_candidates": [],
    }

    result = research(query, config, client)

    assert result["answer"].status == "insufficient_evidence"
    assert result["answer"].claims == []
    assert result["answer"].limitations
    assert result["source_registry"] == {}
    assert result["recommendations"] == []
    assert result["token_budget"]["evidence_tokens_used"] == 0

    synthesis.assert_not_called()
    client.chat.completions.create.assert_not_called()


def test_no_selected_evidence_with_recommendations(
    query, config, client, mocked_services, recommendations
):
    assembly, synthesis = mocked_services

    assembly.return_value = {
        "query": query,
        "selected_evidence": [],
        "remaining_candidates": recommendations,
    }

    result = research(query, config, client)

    assert result["answer"].status == "insufficient_evidence"
    assert result["source_registry"] == {}
    assert result["recommendations"] == recommendations

    synthesis.assert_not_called()


@pytest.mark.parametrize("evidence_cap", [0, 1])
def test_no_evidence_fits_budget(
    query, config, client, mocked_services, papers, evidence_cap
):
    _, synthesis = mocked_services

    modified = replace(config, evidence_cap=evidence_cap)

    result = research(query, modified, client)

    assert result["answer"].status == "insufficient_evidence"
    assert result["answer"].claims == []
    assert result["source_registry"] == {}
    assert result["token_budget"]["evidence_tokens_used"] == 0

    recommended_ids = [paper["paper_id"] for paper in result["recommendations"]]

    for paper in papers:
        assert paper["paper_id"] in recommended_ids

    synthesis.assert_not_called()


def test_partial_evidence_packing(query, config, client, mocked_services, papers):
    _, synthesis = mocked_services

    first_block = (
        f"[S1]\n"
        f"Paper ID: {papers[0]['paper_id']}\n"
        f"Title: {papers[0]['title']}\n"
        f"Abstract: {papers[0]['abstract']}"
    )

    first_block_tokens = count_tokens(first_block, config.encoding_name)

    modified = replace(
        config,
        evidence_cap=first_block_tokens,
    )

    synthesis.return_value = ResearchAnswer(
        status="answered",
        claims=[
            {
                "text": "A claim supported by the first paper.",
                "citations": ["S1"],
            }
        ],
        limitations=[],
    )

    result = research(query, modified, client)

    assert set(result["source_registry"]) == {"S1"}

    recommended_ids = [paper["paper_id"] for paper in result["recommendations"]]

    assert papers[1]["paper_id"] in recommended_ids

    messages = synthesis.call_args.args[0]

    assert papers[0]["paper_id"] in messages[1]["content"]
    assert papers[1]["paper_id"] not in messages[1]["content"]

    synthesis.assert_called_once()


# Failure propagation


def test_retrieval_failure_propagates(query, config, client, mocked_services):
    assembly, synthesis = mocked_services

    error = RuntimeError("Database unavailable")
    assembly.side_effect = error

    with pytest.raises(RuntimeError) as exc:
        research(query, config, client)

    assert exc.value is error
    synthesis.assert_not_called()


def test_synthesis_failure_propagates(query, config, client, mocked_services):
    _, synthesis = mocked_services

    error = SynthesisError("Incomplete generation")
    synthesis.side_effect = error

    with pytest.raises(SynthesisError) as exc:
        research(query, config, client)

    assert exc.value is error


def test_provider_failure_propagates(query, config, client, mocked_services):
    _, synthesis = mocked_services

    error = RuntimeError("Simulated provider failure")
    synthesis.side_effect = error

    with pytest.raises(RuntimeError) as exc:
        research(query, config, client)

    assert exc.value is error

    synthesis.assert_called_once()


@pytest.mark.parametrize(
    "citations,expected_error",
    [
        (["S99"], "Claim 1: Unknown citation 'S99'"),
        (["S1", "S1"], "Claim 1: Duplicate citation 'S1'"),
        ([""], "Claim 1: Citation 1 is blank"),
    ],
)
def test_rejects_invalid_citations(
    query,
    config,
    client,
    mocked_services,
    citations,
    expected_error,
):
    _, synthesis = mocked_services

    synthesis.return_value = ResearchAnswer(
        status="answered",
        claims=[
            {
                "text": "A scientific claim.",
                "citations": citations,
            }
        ],
        limitations=[],
    )

    with pytest.raises(ResponseValidationError) as exc:
        research(query, config, client)

    assert exc.value.errors == [expected_error]
    synthesis.assert_called_once()


def test_rejects_citation_to_excluded_evidence(
    query, config, client, mocked_services, papers
):
    _, synthesis = mocked_services

    first_block = (
        f"[S1]\n"
        f"Paper ID: {papers[0]['paper_id']}\n"
        f"Title: {papers[0]['title']}\n"
        f"Abstract: {papers[0]['abstract']}"
    )

    modified = replace(
        config,
        evidence_cap=count_tokens(first_block, config.encoding_name),
    )

    synthesis.return_value = ResearchAnswer(
        status="answered",
        claims=[
            {
                "text": "A scientific claim.",
                "citations": ["S2"],
            }
        ],
        limitations=[],
    )

    with pytest.raises(ResponseValidationError) as exc:
        research(query, modified, client)

    assert exc.value.errors == ["Claim 1: Unknown citation 'S2'"]

    synthesis.assert_called_once()


def test_rejects_blank_claim(query, config, client, mocked_services):
    _, synthesis = mocked_services

    synthesis.return_value = ResearchAnswer(
        status="answered",
        claims=[
            {
                "text": " ",
                "citations": ["S1"],
            }
        ],
        limitations=[],
    )

    with pytest.raises(ResponseValidationError) as exc:
        research(query, config, client)

    assert exc.value.errors == ["Claim 1: Claim text is blank"]


@pytest.mark.parametrize(
    "status,claims,limitations,expected_error",
    [
        (
            "answered",
            [],
            [],
            "Status 'answered' requires at least one claim",
        ),
        (
            "partially_answered",
            [{"text": "Valid claim", "citations": ["S1"]}],
            [],
            "Status 'partially_answered' requires at least one limitation",
        ),
        (
            "insufficient_evidence",
            [{"text": "Valid claim", "citations": ["S1"]}],
            ["Evidence gap"],
            "Status 'insufficient_evidence' must not contain claims",
        ),
    ],
)
def test_rejects_inconsistent_status(
    query,
    config,
    client,
    mocked_services,
    status,
    claims,
    limitations,
    expected_error,
):
    _, synthesis = mocked_services

    synthesis.return_value = ResearchAnswer(
        status=status,
        claims=claims,
        limitations=limitations,
    )

    with pytest.raises(ResponseValidationError) as exc:
        research(query, config, client)

    assert exc.value.errors == [expected_error]


def test_preserves_multiple_validation_errors(query, config, client, mocked_services):
    _, synthesis = mocked_services

    synthesis.return_value = ResearchAnswer(
        status="insufficient_evidence",
        claims=[
            {
                "text": " ",
                "citations": ["S99", "S1", "S1"],
            }
        ],
        limitations=[" "],
    )

    with pytest.raises(ResponseValidationError) as exc:
        research(query, config, client)

    assert exc.value.errors == [
        "Claim 1: Unknown citation 'S99'",
        "Claim 1: Duplicate citation 'S1'",
        "Claim 1: Claim text is blank",
        "Limitation 1: Limitation is blank",
        "Status 'insufficient_evidence' must not contain claims",
    ]

    synthesis.assert_called_once()
