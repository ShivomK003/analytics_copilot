import json
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from experiments.agents.llm_verification_experiment import (
    CONFIG,
    SYSTEM_PROMPT,
    VerificationResult,
    build_verification_messages,
    evaluate_llm,
    verify_claim,
)

MODULE = "experiments.agents.llm_verification_experiment"


@pytest.fixture
def evidence():
    return [
        {
            "source_id": "S1",
            "abstract": "The model achieved 90% accuracy.",
        }
    ]


@pytest.fixture
def client():
    client = Mock()

    response = client.chat.completions.create.return_value

    choice = Mock()
    choice.finish_reason = "stop"
    choice.message.content = json.dumps(
        {
            "label": "entailment",
            "explanation": "The evidence supports the claim.",
        }
    )

    response.choices = [choice]

    response.usage.prompt_tokens = 400
    response.usage.completion_tokens = 100
    response.usage.total_tokens = 500

    return client


# Message construction


def test_verification_messages(evidence):
    messages = build_verification_messages(
        evidence,
        "The model achieved 90% accuracy.",
    )

    assert len(messages) == 2

    assert messages[0] == {
        "role": "system",
        "content": SYSTEM_PROMPT,
    }

    assert messages[1]["role"] == "user"

    payload = json.loads(messages[1]["content"])

    assert payload == {
        "evidence": evidence,
        "claim": "The model achieved 90% accuracy.",
    }


@pytest.mark.parametrize(
    "evidence,claim",
    [
        ([], "A valid claim."),
        ([{"abstract": "Valid abstract."}], ""),
        ([{"abstract": "Valid abstract."}], "  "),
        ([{"abstract": ""}], "A valid claim."),
        ([{"abstract": "\n\t"}], "A valid claim."),
    ],
)
def test_invalid_messages(evidence, claim):
    with pytest.raises(ValueError):
        build_verification_messages(evidence, claim)


# Structured output validation


@pytest.mark.parametrize(
    "label",
    ["entailment", "contradiction", "neutral"],
)
def test_valid_verification_labels(label):
    result = VerificationResult(
        label=label,
        explanation="Valid explanation.",
    )

    assert result.label == label


@pytest.mark.parametrize(
    "payload",
    [
        {"label": "unknown", "explanation": "Test"},
        {"label": "entailment", "explanation": ""},
        {"label": "entailment"},
        {"explanation": "Test"},
        {
            "label": "neutral",
            "explanation": "Test",
            "extra": True,
        },
    ],
)
def test_invalid_verification_schema(payload):
    with pytest.raises(ValidationError):
        VerificationResult.model_validate(payload)


# API integration


def test_verify_claim(client, evidence):
    result, metadata = verify_claim(
        evidence,
        "The model achieved 90% accuracy.",
        client,
    )

    assert isinstance(result, VerificationResult)
    assert result.label == "entailment"
    assert metadata["latency_seconds"] >= 0
    assert metadata["prompt_tokens"] == 400
    assert metadata["completion_tokens"] == 100
    assert metadata["total_tokens"] == 500


def test_verify_claim_api_configuration(client, evidence):
    verify_claim(evidence, "Test claim.", client)

    create = client.chat.completions.create

    create.assert_called_once()

    kwargs = create.call_args.kwargs

    assert kwargs["model"] == CONFIG.model_name
    assert kwargs["temperature"] == 0.0
    assert kwargs["reasoning_effort"] == CONFIG.reasoning_effort
    assert kwargs["max_completion_tokens"] == 512

    response_format = kwargs["response_format"]

    assert response_format["type"] == "json_schema"
    assert response_format["json_schema"]["strict"] is True


def test_verify_claim_missing_usage(client, evidence):
    client.chat.completions.create.return_value.usage = None

    _, metadata = verify_claim(
        evidence,
        "Test claim.",
        client,
    )

    assert metadata["prompt_tokens"] is None
    assert metadata["completion_tokens"] is None
    assert metadata["total_tokens"] is None


def test_verify_claim_no_choices(client, evidence):
    client.chat.completions.create.return_value.choices = []

    with pytest.raises(RuntimeError, match="No verification"):
        verify_claim(evidence, "Test claim.", client)


@pytest.mark.parametrize(
    "finish_reason",
    ["length", "content_filter", "tool_calls"],
)
def test_verify_claim_invalid_finish_reason(client, evidence, finish_reason):
    response = client.chat.completions.create.return_value

    response.choices[0].finish_reason = finish_reason

    with pytest.raises(RuntimeError, match="finish reason"):
        verify_claim(evidence, "Test claim.", client)


@pytest.mark.parametrize("content", [None, "", "  "])
def test_verify_claim_empty_response(client, evidence, content):
    response = client.chat.completions.create.return_value

    response.choices[0].message.content = content

    with pytest.raises(RuntimeError, match="Empty verification"):
        verify_claim(evidence, "Test claim.", client)


@pytest.mark.parametrize(
    "content",
    [
        "not valid JSON",
        '{"label": "invalid", "explanation": "Test"}',
    ],
)
def test_verify_claim_invalid_response(client, evidence, content):
    response = client.chat.completions.create.return_value

    response.choices[0].message.content = content

    with pytest.raises(ValidationError):
        verify_claim(evidence, "Test claim.", client)


def test_verify_claim_blank_explanation(client, evidence):
    response = client.chat.completions.create.return_value

    response.choices[0].message.content = json.dumps(
        {
            "label": "neutral",
            "explanation": "   ",
        }
    )

    with pytest.raises(ValueError, match="blank"):
        verify_claim(evidence, "Test claim.", client)


def test_verify_claim_api_failure(client, evidence):
    client.chat.completions.create.side_effect = RuntimeError("API unavailable")

    with pytest.raises(RuntimeError, match="API unavailable"):
        verify_claim(evidence, "Test claim.", client)


# Evaluation orchestration


@pytest.fixture
def dataset(evidence):
    return [
        {
            "id": "nli_001",
            "category": "factual_accuracy",
            "evidence": evidence,
            "claim": "The model achieved 90% accuracy.",
            "expected_label": "entailment",
        },
        {
            "id": "nli_002",
            "category": "numerical_accuracy",
            "evidence": evidence,
            "claim": "The model achieved 80% accuracy.",
            "expected_label": "contradiction",
        },
    ]


@pytest.fixture
def mocked_verifier(monkeypatch):
    metadata = {
        "latency_seconds": 0.5,
        "prompt_tokens": 400,
        "completion_tokens": 100,
        "total_tokens": 500,
    }

    verifier = Mock(
        side_effect=[
            (
                VerificationResult(
                    label="entailment",
                    explanation="Supported by evidence.",
                ),
                metadata.copy(),
            ),
            (
                VerificationResult(
                    label="entailment",
                    explanation="Incorrect verification.",
                ),
                metadata.copy(),
            ),
        ]
    )

    sleeper = Mock()

    monkeypatch.setattr(f"{MODULE}.verify_claim", verifier)
    monkeypatch.setattr(f"{MODULE}.sleep", sleeper)

    return verifier, sleeper


def test_evaluate_llm(dataset, client, mocked_verifier):
    result = evaluate_llm(dataset, client)

    assert result["classification_metrics"]["accuracy"] == 0.5

    assert result["verification_metrics"]["false_acceptances"] == 1

    assert len(result["predictions"]) == 2
    assert len(result["misclassifications"]) == 1

    assert result["misclassifications"][0]["id"] == "nli_002"


def test_evaluate_llm_token_aggregation(dataset, client, mocked_verifier):
    result = evaluate_llm(dataset, client)

    assert result["performance"]["token_usage"] == {
        "prompt_tokens": 800,
        "completion_tokens": 200,
        "total_tokens": 1000,
    }

    assert result["performance"]["inference_seconds"] == 1.0


def test_evaluate_llm_no_label_leakage(dataset, client, mocked_verifier):
    verifier, _ = mocked_verifier

    evaluate_llm(dataset, client)

    assert verifier.call_count == 2

    for call, row in zip(verifier.call_args_list, dataset):
        assert call.kwargs == {
            "evidence": row["evidence"],
            "claim": row["claim"],
            "client": client,
        }


def test_evaluate_llm_request_delay(dataset, client, mocked_verifier):
    _, sleeper = mocked_verifier

    evaluate_llm(dataset, client, request_delay=2)

    sleeper.assert_called_once_with(2)


def test_evaluate_llm_prediction_metadata(dataset, client, mocked_verifier):
    result = evaluate_llm(dataset, client)

    prediction = result["predictions"][0]

    assert prediction["confidence"] is None
    assert prediction["probabilities"] is None
    assert prediction["explanation"] == "Supported by evidence."
    assert prediction["latency_seconds"] == 0.5
    assert prediction["total_tokens"] == 500


def test_evaluate_llm_serializable(dataset, client, mocked_verifier):
    result = evaluate_llm(dataset, client)

    json.dumps(result, allow_nan=False)


def test_evaluate_llm_empty_dataset(client):
    with pytest.raises(ValueError):
        evaluate_llm([], client)

    client.chat.completions.create.assert_not_called()


def test_evaluate_llm_invalid_delay(dataset, client):
    with pytest.raises(ValueError):
        evaluate_llm(dataset, client, request_delay=-1)

    client.chat.completions.create.assert_not_called()
