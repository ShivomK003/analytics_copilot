from dataclasses import replace
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from backend.app.services.agent.model_config import (
    GROQ_GPT_OSS_120B,
)
from backend.app.services.agent.response_repair import (
    REPAIR_INSTRUCTIONS,
    RepairBudgetError,
    ResponseRepairError,
    build_repair_messages,
    synthesize_with_repair,
    validate_repair_budget,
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
def messages():
    return [
        {
            "role": "system",
            "content": "Answer using supplied evidence.",
        },
        {
            "role": "user",
            "content": (
                "Question: Does the method improve accuracy?\n"
                "Evidence: [S1] The method improves accuracy."
            ),
        },
    ]


@pytest.fixture
def source_registry():
    return {
        "S1": {
            "paper_id": "P1",
            "title": "An Example Research Paper",
        }
    }


@pytest.fixture
def valid_answer():
    return ResearchAnswer(
        status="answered",
        claims=[
            ResearchClaim(
                text="The method improves accuracy.",
                citations=["S1"],
            )
        ],
        limitations=[],
    )


@pytest.fixture
def insufficient_answer():
    return ResearchAnswer(
        status="insufficient_evidence",
        claims=[],
        limitations=["The evidence does not answer the question."],
    )


@pytest.fixture
def run_synthesis(messages, source_registry):

    def run(synthesis_fn, **overrides):

        options = {
            "messages": messages,
            "config": GROQ_GPT_OSS_120B,
            "client": Mock(),
            "source_registry": source_registry,
            "count_tokens": lambda text: len(text.split()),
            "synthesis_fn": synthesis_fn,
        }

        options.update(overrides)

        return synthesize_with_repair(**options)

    return run


def test_valid_initial_answer(
    valid_answer,
    run_synthesis,
):
    synthesis = Mock(return_value=valid_answer)

    answer, report = run_synthesis(synthesis)

    assert answer == valid_answer
    assert synthesis.call_count == 1
    assert report == {
        "status": "not_required",
        "synthesis_attempts": 1,
        "repair_attempts": 0,
        "initial_error_type": None,
    }


def test_insufficient_evidence_does_not_trigger_repair(
    insufficient_answer,
    run_synthesis,
):
    synthesis = Mock(return_value=insufficient_answer)

    answer, report = run_synthesis(synthesis)

    assert answer == insufficient_answer
    assert synthesis.call_count == 1
    assert report["status"] == "not_required"


@pytest.mark.parametrize(
    "citations",
    [
        ["S999"],
        ["S1", "S1"],
        [""],
    ],
)
def test_invalid_citations_trigger_repair(
    citations,
    valid_answer,
    run_synthesis,
):
    invalid_answer = ResearchAnswer(
        status="answered",
        claims=[
            ResearchClaim(
                text="The method improves accuracy.",
                citations=citations,
            )
        ],
        limitations=[],
    )

    synthesis = Mock(side_effect=[invalid_answer, valid_answer])

    answer, report = run_synthesis(synthesis)

    assert answer == valid_answer
    assert synthesis.call_count == 2
    assert report["status"] == "repaired"
    assert report["repair_attempts"] == 1
    assert report["initial_error_type"] == "ResponseValidationError"


def test_inconsistent_status_triggers_repair(
    valid_answer,
    run_synthesis,
):
    invalid_answer = ResearchAnswer(
        status="answered",
        claims=[],
        limitations=[],
    )

    synthesis = Mock(side_effect=[invalid_answer, valid_answer])

    answer, report = run_synthesis(synthesis)

    assert answer == valid_answer
    assert synthesis.call_count == 2
    assert report["status"] == "repaired"


def test_synthesis_error_triggers_repair(
    valid_answer,
    run_synthesis,
):
    synthesis = Mock(
        side_effect=[
            SynthesisError("Empty model response."),
            valid_answer,
        ]
    )

    answer, report = run_synthesis(synthesis)

    assert answer == valid_answer
    assert synthesis.call_count == 2
    assert report["initial_error_type"] == "SynthesisError"


def test_pydantic_error_triggers_repair(
    valid_answer,
    run_synthesis,
):
    with pytest.raises(ValidationError) as exc:
        ResearchAnswer.model_validate_json("invalid JSON")

    synthesis = Mock(side_effect=[exc.value, valid_answer])

    answer, report = run_synthesis(synthesis)

    assert answer == valid_answer
    assert synthesis.call_count == 2
    assert report["initial_error_type"] == "ValidationError"


def test_both_synthesis_attempts_fail(
    run_synthesis,
):
    initial_error = SynthesisError("First failure.")
    repair_error = SynthesisError("Second failure.")

    synthesis = Mock(side_effect=[initial_error, repair_error])

    with pytest.raises(ResponseRepairError) as exc:
        run_synthesis(synthesis)

    assert synthesis.call_count == 2
    assert exc.value.initial_error is initial_error
    assert exc.value.repair_error is repair_error
    assert exc.value.__cause__ is repair_error


def test_repaired_answer_must_pass_validation(
    run_synthesis,
):
    invalid_answer = ResearchAnswer(
        status="answered",
        claims=[
            ResearchClaim(
                text="An unsupported claim.",
                citations=["S999"],
            )
        ],
        limitations=[],
    )

    synthesis = Mock(return_value=invalid_answer)

    with pytest.raises(ResponseRepairError) as exc:
        run_synthesis(synthesis)

    assert synthesis.call_count == 2

    assert isinstance(
        exc.value.initial_error,
        ResponseValidationError,
    )

    assert isinstance(
        exc.value.repair_error,
        ResponseValidationError,
    )


def test_repair_budget_prevents_second_call(
    run_synthesis,
):
    synthesis = Mock(side_effect=SynthesisError("Invalid response."))

    config = replace(
        GROQ_GPT_OSS_120B,
        context_window=100,
    )

    with pytest.raises(ResponseRepairError) as exc:
        run_synthesis(
            synthesis,
            config=config,
        )

    assert synthesis.call_count == 1

    assert isinstance(
        exc.value.repair_error,
        RepairBudgetError,
    )


def test_unexpected_error_is_not_retried(
    run_synthesis,
):
    synthesis = Mock(side_effect=ConnectionError("Provider unavailable."))

    with pytest.raises(ConnectionError):
        run_synthesis(synthesis)

    assert synthesis.call_count == 1


def test_operational_error_during_repair_propagates(
    run_synthesis,
):
    synthesis = Mock(
        side_effect=[
            SynthesisError("Invalid response."),
            ConnectionError("Provider unavailable."),
        ]
    )

    with pytest.raises(ConnectionError):
        run_synthesis(synthesis)

    assert synthesis.call_count == 2


def test_build_repair_messages_preserves_original(
    messages,
):
    original = [message.copy() for message in messages]

    repaired = build_repair_messages(messages)

    assert messages == original
    assert repaired is not messages
    assert repaired[0] is not messages[0]

    assert repaired[0]["content"].startswith(messages[0]["content"])

    assert REPAIR_INSTRUCTIONS in repaired[0]["content"]
    assert repaired[1] == messages[1]


def test_repair_requires_system_message():
    with pytest.raises(ValueError):
        build_repair_messages(
            [
                {
                    "role": "user",
                    "content": "Research question.",
                }
            ]
        )


def test_repair_rejects_empty_messages():
    with pytest.raises(ValueError):
        build_repair_messages([])


def test_repair_budget_accepts_valid_context(
    messages,
):
    validate_repair_budget(
        messages=build_repair_messages(messages),
        config=GROQ_GPT_OSS_120B,
        count_tokens=lambda text: len(text.split()),
    )


def test_repair_budget_accepts_exact_context_limit(
    messages,
):
    config = replace(
        GROQ_GPT_OSS_120B,
        context_window=100,
        max_completion_tokens=60,
        formatting_allowance=20,
    )

    validate_repair_budget(
        messages=messages,
        config=config,
        count_tokens=lambda text: 10,
    )


def test_repair_budget_rejects_excess_context(
    messages,
):
    config = replace(
        GROQ_GPT_OSS_120B,
        context_window=99,
        max_completion_tokens=60,
        formatting_allowance=20,
    )

    with pytest.raises(RepairBudgetError):
        validate_repair_budget(
            messages=messages,
            config=config,
            count_tokens=lambda text: 10,
        )


def test_repair_uses_original_evidence(
    messages,
    valid_answer,
    run_synthesis,
):
    synthesis = Mock(
        side_effect=[
            SynthesisError("Invalid response."),
            valid_answer,
        ]
    )

    run_synthesis(synthesis)

    initial_messages = synthesis.call_args_list[0].args[0]
    repair_messages = synthesis.call_args_list[1].args[0]

    assert initial_messages == messages
    assert repair_messages[1] == initial_messages[1]

    assert REPAIR_INSTRUCTIONS in repair_messages[0]["content"]

    assert REPAIR_INSTRUCTIONS not in initial_messages[0]["content"]
