import json

import pytest
from pydantic import ValidationError

from backend.app.services.agent.response_schema import (
    ResearchAnswer,
    ResearchClaim,
)

# ResearchClaim tests


def test_valid_claim():
    claim = ResearchClaim(
        text="Diffusion policies can be sample-inefficient.",
        citations=["S1"],
    )

    assert claim.text == "Diffusion policies can be sample-inefficient."
    assert claim.citations == ["S1"]


def test_claim_with_multiple_citations():
    claim = ResearchClaim(
        text="Several studies investigate diffusion policies.",
        citations=["S1", "S2", "S3"],
    )

    assert claim.citations == ["S1", "S2", "S3"]


@pytest.mark.parametrize(
    "data",
    [
        {"text": "", "citations": ["S1"]},
        {"text": "Valid claim", "citations": []},
        {"text": None, "citations": ["S1"]},
        {"text": 123, "citations": ["S1"]},
        {"text": "Valid claim", "citations": "S1"},
        {"text": "Valid claim", "citations": None},
        {"text": "Valid claim", "citations": [123]},
        {"text": "Valid claim", "citations": [None]},
        {"text": "Valid claim"},
        {"citations": ["S1"]},
        {},
        {
            "text": "Valid claim",
            "citations": ["S1"],
            "confidence": 0.95,
        },
    ],
)
def test_invalid_claim(data):
    with pytest.raises(ValidationError):
        ResearchClaim.model_validate(data)


# ResearchAnswer tests


@pytest.mark.parametrize(
    "status",
    [
        "answered",
        "partially_answered",
        "insufficient_evidence",
    ],
)
def test_valid_status(status):
    answer = ResearchAnswer(
        status=status,
        claims=[],
        limitations=[],
    )

    assert answer.status == status


def test_answer_with_nested_claims():
    answer = ResearchAnswer(
        status="answered",
        claims=[
            {
                "text": "First claim",
                "citations": ["S1"],
            },
            {
                "text": "Second claim",
                "citations": ["S2", "S3"],
            },
        ],
        limitations=["Abstract-only evidence"],
    )

    assert len(answer.claims) == 2
    assert isinstance(answer.claims[0], ResearchClaim)
    assert isinstance(answer.claims[1], ResearchClaim)
    assert answer.claims[1].citations == ["S2", "S3"]


def test_answer_with_claim_instances():
    claim = ResearchClaim(
        text="Valid claim",
        citations=["S1"],
    )

    answer = ResearchAnswer(
        status="answered",
        claims=[claim],
        limitations=[],
    )

    assert answer.claims == [claim]


def test_insufficient_evidence():
    answer = ResearchAnswer(
        status="insufficient_evidence",
        claims=[],
        limitations=["No relevant evidence was available."],
    )

    assert answer.claims == []
    assert len(answer.limitations) == 1


@pytest.mark.parametrize(
    "data",
    [
        {
            "status": "unknown",
            "claims": [],
            "limitations": [],
        },
        {
            "status": None,
            "claims": [],
            "limitations": [],
        },
        {
            "status": "answered",
            "claims": None,
            "limitations": [],
        },
        {
            "status": "answered",
            "claims": "Invalid",
            "limitations": [],
        },
        {
            "status": "answered",
            "claims": [],
            "limitations": None,
        },
        {
            "status": "answered",
            "claims": [],
            "limitations": "Invalid",
        },
        {
            "status": "answered",
            "claims": [],
            "limitations": [123],
        },
        {
            "claims": [],
            "limitations": [],
        },
        {
            "status": "answered",
            "limitations": [],
        },
        {
            "status": "answered",
            "claims": [],
        },
        {
            "status": "answered",
            "claims": [],
            "limitations": [],
            "confidence": 0.95,
        },
        {
            "status": "answered",
            "claims": [
                {
                    "text": "",
                    "citations": ["S1"],
                }
            ],
            "limitations": [],
        },
        {
            "status": "answered",
            "claims": [
                {
                    "text": "Valid claim",
                    "citations": [],
                }
            ],
            "limitations": [],
        },
        {
            "status": "answered",
            "claims": [
                {
                    "text": "Valid claim",
                    "citations": ["S1"],
                    "unexpected": True,
                }
            ],
            "limitations": [],
        },
    ],
)
def test_invalid_answer(data):
    with pytest.raises(ValidationError):
        ResearchAnswer.model_validate(data)


# JSON parsing and serialization


def test_validate_json():
    raw_response = json.dumps(
        {
            "status": "answered",
            "claims": [
                {
                    "text": "Valid scientific claim",
                    "citations": ["S1"],
                }
            ],
            "limitations": [],
        }
    )

    answer = ResearchAnswer.model_validate_json(raw_response)

    assert answer.status == "answered"
    assert isinstance(answer.claims[0], ResearchClaim)
    assert answer.claims[0].citations == ["S1"]


@pytest.mark.parametrize(
    "raw_response",
    [
        "",
        "This is not JSON",
        '{"status": "answered"',
        "[]",
        "null",
        "{}",
    ],
)
def test_invalid_json_response(raw_response):
    with pytest.raises(ValidationError):
        ResearchAnswer.model_validate_json(raw_response)


def test_model_dump():
    data = {
        "status": "answered",
        "claims": [
            {
                "text": "Valid claim",
                "citations": ["S1"],
            }
        ],
        "limitations": [],
    }

    answer = ResearchAnswer.model_validate(data)

    assert answer.model_dump() == data


def test_json_round_trip():
    original = ResearchAnswer(
        status="answered",
        claims=[
            ResearchClaim(
                text="Valid claim",
                citations=["S1"],
            )
        ],
        limitations=["Abstract-only evidence"],
    )

    serialized = original.model_dump_json()
    restored = ResearchAnswer.model_validate_json(serialized)

    assert restored == original


# JSON Schema tests


def test_answer_schema_required_fields():
    schema = ResearchAnswer.model_json_schema()

    assert set(schema["required"]) == {
        "status",
        "claims",
        "limitations",
    }


def test_answer_schema_forbids_extra_fields():
    schema = ResearchAnswer.model_json_schema()

    assert schema["additionalProperties"] is False


def test_claim_schema_forbids_extra_fields():
    schema = ResearchClaim.model_json_schema()

    assert schema["additionalProperties"] is False


def test_claim_schema_constraints():
    schema = ResearchClaim.model_json_schema()

    assert schema["properties"]["text"]["minLength"] == 1
    assert schema["properties"]["citations"]["minItems"] == 1


def test_answer_schema_status_enum():
    schema = ResearchAnswer.model_json_schema()

    assert set(schema["properties"]["status"]["enum"]) == {
        "answered",
        "partially_answered",
        "insufficient_evidence",
    }


def test_answer_schema_nested_claim():
    schema = ResearchAnswer.model_json_schema()

    assert "ResearchClaim" in schema["$defs"]

    assert schema["properties"]["claims"]["items"]["$ref"] == ("#/$defs/ResearchClaim")
