import json
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from backend.app.services.agent.claim_verification import (
    BatchVerificationResult,
    ClaimVerdict,
    ClaimVerificationError,
    build_batch_verification_messages,
    build_verification_payload,
    validate_batch_verdicts,
    verify_claims,
)
from backend.app.services.agent.model_config import (
    GROQ_GPT_OSS_120B,
)


@pytest.fixture
def cases():
    return [
        {
            "id": "C1",
            "claim": "Accuracy was 90%.",
            "evidence": [{"source_id": "S1", "abstract": "Accuracy was 90%."}],
        },
        {
            "id": "C2",
            "claim": "Accuracy was 80%.",
            "evidence": [
                {"source_id": "S1", "abstract": "Accuracy was 90%."},
                {"source_id": "S2", "abstract": "Recall was 70%."},
            ],
        },
    ]


@pytest.fixture
def verdicts():
    return [
        ClaimVerdict(
            claim_id="C1",
            label="entailment",
            explanation="The value matches.",
        ),
        ClaimVerdict(
            claim_id="C2",
            label="contradiction",
            explanation="The reported value differs.",
        ),
    ]


@pytest.fixture
def client(verdicts):
    client = Mock()
    response = client.chat.completions.create.return_value

    choice = Mock()
    choice.finish_reason = "stop"
    choice.message.content = BatchVerificationResult(
        verdicts=verdicts
    ).model_dump_json()

    response.choices = [choice]

    response.usage = Mock(
        prompt_tokens=600,
        completion_tokens=120,
        total_tokens=720,
        queue_time=0.1,
        prompt_time=0.2,
        completion_time=0.3,
        total_time=0.6,
    )

    return client


# Payload construction


def test_payload_deduplicates_abstracts(cases):
    payload = build_verification_payload(cases)

    assert payload["evidence_registry"] == {
        "E1": "Accuracy was 90%.",
        "E2": "Recall was 70%.",
    }


def test_payload_preserves_evidence_assignments(cases):
    payload = build_verification_payload(cases)

    assert payload["claims"][0]["evidence_ids"] == ["E1"]
    assert payload["claims"][1]["evidence_ids"] == ["E1", "E2"]


def test_payload_preserves_claims(cases):
    payload = build_verification_payload(cases)

    assert payload["claims"][0]["claim_id"] == "C1"
    assert payload["claims"][0]["claim"] == cases[0]["claim"]


def test_payload_deduplicates_within_claim(cases):
    cases[0]["evidence"].append(cases[0]["evidence"][0])

    payload = build_verification_payload(cases)

    assert payload["claims"][0]["evidence_ids"] == ["E1"]


def test_payload_same_source_id_different_abstracts(cases):
    cases[1]["evidence"] = [{"source_id": "S1", "abstract": "Different evidence."}]

    payload = build_verification_payload(cases)

    assert len(payload["evidence_registry"]) == 2
    assert payload["claims"][1]["evidence_ids"] == ["E2"]


def test_payload_no_expected_label_leakage(cases):
    cases[0]["expected_label"] = "entailment"
    cases[0]["category"] = "factual_accuracy"

    payload = build_verification_payload(cases)

    assert set(payload["claims"][0]) == {
        "claim_id",
        "claim",
        "evidence_ids",
    }


def test_payload_empty_cases():
    with pytest.raises(ValueError):
        build_verification_payload([])


@pytest.mark.parametrize(
    "field,value",
    [
        ("id", ""),
        ("id", "  "),
        ("claim", ""),
        ("claim", "  "),
        ("evidence", []),
        ("evidence", [{"abstract": ""}]),
        ("evidence", [{"abstract": "  "}]),
    ],
)
def test_payload_invalid_case(cases, field, value):
    cases[0][field] = value

    with pytest.raises(ValueError):
        build_verification_payload(cases)


def test_payload_duplicate_claim_ids(cases):
    cases[1]["id"] = cases[0]["id"]

    with pytest.raises(ValueError, match="Duplicate"):
        build_verification_payload(cases)


def test_messages(cases):
    messages = build_batch_verification_messages(cases)

    assert len(messages) == 2
    assert messages[0]["role"] == "system"
    assert messages[1]["role"] == "user"

    assert json.loads(messages[1]["content"]) == (build_verification_payload(cases))


# Verdict validation


def test_valid_verdicts(verdicts):
    result = BatchVerificationResult(verdicts=verdicts)

    assert validate_batch_verdicts(result, ["C1", "C2"]) == verdicts


def test_verdicts_reordered(verdicts):
    result = BatchVerificationResult(verdicts=list(reversed(verdicts)))

    assert validate_batch_verdicts(result, ["C1", "C2"]) == verdicts


def test_missing_verdict(verdicts):
    result = BatchVerificationResult(verdicts=verdicts[:1])

    with pytest.raises(ClaimVerificationError, match="Missing"):
        validate_batch_verdicts(result, ["C1", "C2"])


def test_unexpected_verdict(verdicts):
    verdicts[1].claim_id = "C99"

    result = BatchVerificationResult(verdicts=verdicts)

    with pytest.raises(ClaimVerificationError, match="Unexpected"):
        validate_batch_verdicts(result, ["C1", "C2"])


def test_duplicate_verdict(verdicts):
    result = BatchVerificationResult(verdicts=[verdicts[0], verdicts[0]])

    with pytest.raises(ClaimVerificationError, match="Duplicate"):
        validate_batch_verdicts(result, ["C1", "C2"])


def test_blank_explanation(verdicts):
    verdicts[0].explanation = "  "

    result = BatchVerificationResult(verdicts=verdicts)

    with pytest.raises(ClaimVerificationError, match="Blank"):
        validate_batch_verdicts(result, ["C1", "C2"])


def test_empty_verdicts():
    with pytest.raises(ValidationError):
        BatchVerificationResult(verdicts=[])


def test_invalid_label():
    with pytest.raises(ValidationError):
        ClaimVerdict(
            claim_id="C1",
            label="unknown",
            explanation="Test",
        )


# API integration


def test_verify_claims(client, cases):
    verdicts, metadata = verify_claims(cases, GROQ_GPT_OSS_120B, client)

    assert len(verdicts) == 2
    assert verdicts[0].label == "entailment"
    assert verdicts[1].label == "contradiction"

    assert metadata["claim_count"] == 2
    assert metadata["total_tokens"] == 720
    assert metadata["latency_seconds"] >= 0


def test_verify_claims_single_request(client, cases):
    verify_claims(cases, GROQ_GPT_OSS_120B, client)

    client.chat.completions.create.assert_called_once()


def test_verify_claims_configuration(client, cases):
    verify_claims(
        cases,
        GROQ_GPT_OSS_120B,
        client,
        max_completion_tokens=1024,
    )

    kwargs = client.chat.completions.create.call_args.kwargs

    assert kwargs["model"] == GROQ_GPT_OSS_120B.model_name
    assert kwargs["temperature"] == 0.0
    assert kwargs["max_completion_tokens"] == 1024
    assert kwargs["response_format"]["json_schema"]["strict"]


def test_provider_timings(client, cases):
    _, metadata = verify_claims(cases, GROQ_GPT_OSS_120B, client)

    assert metadata["provider_timings"] == {
        "queue_time": 0.1,
        "prompt_time": 0.2,
        "completion_time": 0.3,
        "total_time": 0.6,
    }


def test_missing_usage(client, cases):
    client.chat.completions.create.return_value.usage = None

    _, metadata = verify_claims(cases, GROQ_GPT_OSS_120B, client)

    assert metadata["total_tokens"] is None
    assert metadata["provider_timings"] is None


def test_no_choices(client, cases):
    client.chat.completions.create.return_value.choices = []

    with pytest.raises(ClaimVerificationError):
        verify_claims(cases, GROQ_GPT_OSS_120B, client)


@pytest.mark.parametrize(
    "reason",
    ["length", "content_filter", "tool_calls"],
)
def test_invalid_finish_reason(client, cases, reason):
    response = client.chat.completions.create.return_value
    response.choices[0].finish_reason = reason

    with pytest.raises(ClaimVerificationError):
        verify_claims(cases, GROQ_GPT_OSS_120B, client)


@pytest.mark.parametrize("content", [None, "", "  "])
def test_empty_response(client, cases, content):
    response = client.chat.completions.create.return_value
    response.choices[0].message.content = content

    with pytest.raises(ClaimVerificationError):
        verify_claims(cases, GROQ_GPT_OSS_120B, client)


def test_invalid_json(client, cases):
    response = client.chat.completions.create.return_value
    response.choices[0].message.content = "invalid JSON"

    with pytest.raises(ValidationError):
        verify_claims(cases, GROQ_GPT_OSS_120B, client)


def test_invalid_token_budget(client, cases):
    with pytest.raises(ValueError):
        verify_claims(
            cases,
            GROQ_GPT_OSS_120B,
            client,
            max_completion_tokens=0,
        )

    client.chat.completions.create.assert_not_called()


def test_api_failure(client, cases):
    client.chat.completions.create.side_effect = RuntimeError("Provider unavailable")

    with pytest.raises(RuntimeError, match="Provider unavailable"):
        verify_claims(cases, GROQ_GPT_OSS_120B, client)
