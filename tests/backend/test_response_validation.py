from copy import deepcopy

import pytest

from backend.app.services.agent.response_schema import (
    ResearchAnswer,
    ResearchClaim,
)
from backend.app.services.agent.response_validation import (
    validate_citations,
    validate_claims,
    validate_limitations,
    validate_response,
    validate_status,
)


@pytest.fixture
def source_registry():
    return {
        "S1": {"title": "Paper One"},
        "S2": {"title": "Paper Two"},
        "S3": {"title": "Paper Three"},
    }


def make_answer(
    status="answered",
    claims=None,
    limitations=None,
):
    return ResearchAnswer(
        status=status,
        claims=claims
        if claims is not None
        else [
            ResearchClaim(
                text="A valid scientific claim.",
                citations=["S1"],
            )
        ],
        limitations=limitations if limitations is not None else [],
    )


# Citation validation


@pytest.mark.parametrize(
    "citations",
    [
        ["S1"],
        ["S1", "S2"],
        ["S3", "S1", "S2"],
    ],
)
def test_valid_citations(source_registry, citations):
    answer = make_answer(
        claims=[ResearchClaim(text="Valid claim", citations=citations)]
    )

    assert validate_citations(answer, source_registry) == []


@pytest.mark.parametrize("citation", ["", " ", "\n", "\t"])
def test_blank_citation(source_registry, citation):
    answer = make_answer(
        claims=[ResearchClaim(text="Valid claim", citations=[citation])]
    )

    assert validate_citations(answer, source_registry) == [
        "Claim 1: Citation 1 is blank"
    ]


@pytest.mark.parametrize(
    "citation",
    ["S99", "S0", "s1", "S1 ", " S1", "[S1]", "R1"],
)
def test_unknown_citation(source_registry, citation):
    answer = make_answer(
        claims=[ResearchClaim(text="Valid claim", citations=[citation])]
    )

    assert validate_citations(answer, source_registry) == [
        f"Claim 1: Unknown citation {citation!r}"
    ]


def test_duplicate_citation(source_registry):
    answer = make_answer(
        claims=[
            ResearchClaim(
                text="Valid claim",
                citations=["S1", "S2", "S1"],
            )
        ]
    )

    assert validate_citations(answer, source_registry) == [
        "Claim 1: Duplicate citation 'S1'"
    ]


def test_multiple_duplicate_citations(source_registry):
    answer = make_answer(
        claims=[
            ResearchClaim(
                text="Valid claim",
                citations=["S1", "S2", "S1", "S2"],
            )
        ]
    )

    assert validate_citations(answer, source_registry) == [
        "Claim 1: Duplicate citation 'S1'",
        "Claim 1: Duplicate citation 'S2'",
    ]


def test_duplicate_unknown_citation(source_registry):
    answer = make_answer(
        claims=[
            ResearchClaim(
                text="Valid claim",
                citations=["S99", "S99"],
            )
        ]
    )

    assert validate_citations(answer, source_registry) == [
        "Claim 1: Unknown citation 'S99'",
        "Claim 1: Unknown citation 'S99'",
        "Claim 1: Duplicate citation 'S99'",
    ]


def test_same_citation_across_claims(source_registry):
    answer = make_answer(
        claims=[
            ResearchClaim(text="First claim", citations=["S1"]),
            ResearchClaim(text="Second claim", citations=["S1"]),
        ]
    )

    assert validate_citations(answer, source_registry) == []


def test_validates_all_claims(source_registry):
    answer = make_answer(
        claims=[
            ResearchClaim(text="First claim", citations=["S1"]),
            ResearchClaim(text="Second claim", citations=["S99"]),
            ResearchClaim(text="Third claim", citations=["S2", "S2"]),
        ]
    )

    assert validate_citations(answer, source_registry) == [
        "Claim 2: Unknown citation 'S99'",
        "Claim 3: Duplicate citation 'S2'",
    ]


def test_multiple_citation_errors(source_registry):
    answer = make_answer(
        claims=[
            ResearchClaim(
                text="Valid claim",
                citations=["S1", "", "S99", "S1"],
            )
        ]
    )

    assert validate_citations(answer, source_registry) == [
        "Claim 1: Citation 2 is blank",
        "Claim 1: Unknown citation 'S99'",
        "Claim 1: Duplicate citation 'S1'",
    ]


def test_empty_source_registry():
    answer = make_answer()

    assert validate_citations(answer, {}) == ["Claim 1: Unknown citation 'S1'"]


def test_no_claims_citation_validation(source_registry):
    answer = make_answer(claims=[])

    assert validate_citations(answer, source_registry) == []


# Claim validation


def test_valid_claim_text():
    assert validate_claims(make_answer()) == []


@pytest.mark.parametrize("text", [" ", "\n", "\t", " \n\t "])
def test_blank_claim_text(text):
    answer = make_answer(claims=[ResearchClaim(text=text, citations=["S1"])])

    assert validate_claims(answer) == ["Claim 1: Claim text is blank"]


def test_multiple_blank_claims():
    answer = make_answer(
        claims=[
            ResearchClaim(text="Valid claim", citations=["S1"]),
            ResearchClaim(text=" ", citations=["S2"]),
            ResearchClaim(text="\n", citations=["S3"]),
        ]
    )

    assert validate_claims(answer) == [
        "Claim 2: Claim text is blank",
        "Claim 3: Claim text is blank",
    ]


def test_no_claims_text_validation():
    assert validate_claims(make_answer(claims=[])) == []


# Limitation validation


def test_valid_limitation():
    answer = make_answer(limitations=["Evidence is limited to simulated tasks."])

    assert validate_limitations(answer) == []


def test_empty_limitations():
    assert validate_limitations(make_answer()) == []


@pytest.mark.parametrize("limitation", ["", " ", "\n", "\t"])
def test_blank_limitation(limitation):
    answer = make_answer(limitations=[limitation])

    assert validate_limitations(answer) == ["Limitation 1: Limitation is blank"]


def test_multiple_blank_limitations():
    answer = make_answer(limitations=["Valid limitation", "", " "])

    assert validate_limitations(answer) == [
        "Limitation 2: Limitation is blank",
        "Limitation 3: Limitation is blank",
    ]


# Status validation


@pytest.mark.parametrize(
    "status,has_claims,has_limitations",
    [
        ("answered", True, False),
        ("answered", True, True),
        ("partially_answered", True, True),
        ("insufficient_evidence", False, True),
    ],
)
def test_valid_status(status, has_claims, has_limitations):
    answer = make_answer(
        status=status,
        claims=[ResearchClaim(text="Valid claim", citations=["S1"])]
        if has_claims
        else [],
        limitations=["Evidence gap"] if has_limitations else [],
    )

    assert validate_status(answer) == []


@pytest.mark.parametrize(
    "status",
    ["answered", "partially_answered"],
)
def test_status_requires_claims(status):
    answer = make_answer(
        status=status,
        claims=[],
        limitations=["Evidence gap"],
    )

    assert validate_status(answer) == [f"Status {status!r} requires at least one claim"]


@pytest.mark.parametrize(
    "status",
    ["partially_answered", "insufficient_evidence"],
)
def test_status_requires_limitations(status):
    answer = make_answer(
        status=status,
        claims=[] if status == "insufficient_evidence" else None,
        limitations=[],
    )

    assert validate_status(answer) == [
        f"Status {status!r} requires at least one limitation"
    ]


def test_insufficient_evidence_with_claims():
    answer = make_answer(
        status="insufficient_evidence",
        limitations=["Evidence gap"],
    )

    assert validate_status(answer) == [
        "Status 'insufficient_evidence' must not contain claims"
    ]


def test_partial_answer_multiple_status_errors():
    answer = make_answer(
        status="partially_answered",
        claims=[],
        limitations=[],
    )

    assert validate_status(answer) == [
        "Status 'partially_answered' requires at least one claim",
        "Status 'partially_answered' requires at least one limitation",
    ]


def test_insufficient_evidence_multiple_status_errors():
    answer = make_answer(
        status="insufficient_evidence",
        limitations=[],
    )

    assert validate_status(answer) == [
        "Status 'insufficient_evidence' must not contain claims",
        "Status 'insufficient_evidence' requires at least one limitation",
    ]


# Combined response validation


def test_valid_complete_response(source_registry):
    assert validate_response(make_answer(), source_registry) == []


def test_valid_partial_response(source_registry):
    answer = make_answer(
        status="partially_answered",
        limitations=["Training costs were not reported."],
    )

    assert validate_response(answer, source_registry) == []


def test_valid_insufficient_evidence_response(source_registry):
    answer = make_answer(
        status="insufficient_evidence",
        claims=[],
        limitations=["No relevant evidence was found."],
    )

    assert validate_response(answer, source_registry) == []


def test_valid_abstention_with_empty_registry():
    answer = make_answer(
        status="insufficient_evidence",
        claims=[],
        limitations=["No evidence was retrieved."],
    )

    assert validate_response(answer, {}) == []


def test_combined_validation_errors(source_registry):
    answer = make_answer(
        status="insufficient_evidence",
        claims=[
            ResearchClaim(
                text=" ",
                citations=["S99", "S1", "S1"],
            )
        ],
        limitations=[" "],
    )

    assert validate_response(answer, source_registry) == [
        "Claim 1: Unknown citation 'S99'",
        "Claim 1: Duplicate citation 'S1'",
        "Claim 1: Claim text is blank",
        "Limitation 1: Limitation is blank",
        "Status 'insufficient_evidence' must not contain claims",
    ]


@pytest.mark.parametrize(
    "status",
    ["partially_answered", "insufficient_evidence"],
)
def test_blank_required_limitation(source_registry, status):
    answer = make_answer(
        status=status,
        claims=[] if status == "insufficient_evidence" else None,
        limitations=[" "],
    )

    assert validate_response(answer, source_registry) == [
        "Limitation 1: Limitation is blank"
    ]


def test_unused_sources_are_allowed(source_registry):
    answer = make_answer()

    assert validate_response(answer, source_registry) == []


def test_validation_does_not_mutate_inputs(source_registry):
    answer = make_answer(
        claims=[
            ResearchClaim(
                text=" ",
                citations=["S99", "S1", "S1"],
            )
        ]
    )

    original_answer = answer.model_dump()
    original_registry = deepcopy(source_registry)

    validate_response(answer, source_registry)

    assert answer.model_dump() == original_answer
    assert source_registry == original_registry
