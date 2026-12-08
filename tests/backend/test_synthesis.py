import json
from dataclasses import replace
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from backend.app.services.agent.model_config import (
    GROQ_GPT_OSS_120B,
)
from backend.app.services.agent.response_schema import ResearchAnswer
from backend.app.services.agent.synthesis import (
    SynthesisError,
    synthesize_answer,
)


@pytest.fixture
def config():
    return GROQ_GPT_OSS_120B


@pytest.fixture
def messages():
    return [
        {"role": "system", "content": "Research assistant"},
        {"role": "user", "content": "Explain diffusion policies"},
    ]


@pytest.fixture
def valid_answer():
    return {
        "status": "answered",
        "claims": [
            {
                "text": "Diffusion policies model action distributions.",
                "citations": ["S1"],
            }
        ],
        "limitations": [],
    }


@pytest.fixture
def client():
    return Mock()


def configure_response(client, content, finish_reason="stop"):
    choice = Mock()
    choice.finish_reason = finish_reason
    choice.message.content = content

    response = Mock()
    response.choices = [choice]

    client.chat.completions.create.return_value = response

    return response


# Successful generation


def test_successful_synthesis(client, messages, config, valid_answer):
    configure_response(client, json.dumps(valid_answer))

    answer = synthesize_answer(messages, config, client)

    assert isinstance(answer, ResearchAnswer)
    assert answer.model_dump() == valid_answer


def test_insufficient_evidence(client, messages, config):
    data = {
        "status": "insufficient_evidence",
        "claims": [],
        "limitations": ["No relevant evidence was supplied."],
    }

    configure_response(client, json.dumps(data))

    answer = synthesize_answer(messages, config, client)

    assert answer.status == "insufficient_evidence"
    assert answer.claims == []
    assert answer.model_dump() == data


def test_partially_answered(client, messages, config, valid_answer):
    valid_answer["status"] = "partially_answered"
    valid_answer["limitations"] = ["Some information is missing."]

    configure_response(client, json.dumps(valid_answer))

    answer = synthesize_answer(messages, config, client)

    assert answer.model_dump() == valid_answer


# API request configuration


def test_api_request_parameters(client, messages, config, valid_answer):
    configure_response(client, json.dumps(valid_answer))

    synthesize_answer(messages, config, client)

    client.chat.completions.create.assert_called_once_with(
        model=config.model_name,
        messages=messages,
        reasoning_effort=config.reasoning_effort,
        temperature=config.temperature,
        max_completion_tokens=config.max_completion_tokens,
        response_format={
            "type": "json_schema",
            "json_schema": {
                "name": "research_answer",
                "strict": True,
                "schema": ResearchAnswer.model_json_schema(),
            },
        },
    )


def test_custom_model_configuration(client, messages, config, valid_answer):
    modified = replace(
        config,
        temperature=0.5,
        reasoning_effort="medium",
        max_completion_tokens=4096,
    )

    configure_response(client, json.dumps(valid_answer))

    synthesize_answer(messages, modified, client)

    kwargs = client.chat.completions.create.call_args.kwargs

    assert kwargs["temperature"] == 0.5
    assert kwargs["reasoning_effort"] == "medium"
    assert kwargs["max_completion_tokens"] == 4096


# Missing choices


def test_missing_choices(client, messages, config):
    response = Mock()
    response.choices = []

    client.chat.completions.create.return_value = response

    with pytest.raises(SynthesisError):
        synthesize_answer(messages, config, client)


# Unsuccessful generation


@pytest.mark.parametrize(
    "finish_reason",
    [
        "length",
        "content_filter",
        "tool_calls",
        "function_call",
        None,
    ],
)
def test_unsuccessful_finish_reason(
    client, messages, config, valid_answer, finish_reason
):
    configure_response(
        client,
        json.dumps(valid_answer),
        finish_reason=finish_reason,
    )

    with pytest.raises(SynthesisError, match="Unexpected finish reason"):
        synthesize_answer(messages, config, client)


# Missing content


@pytest.mark.parametrize(
    "content",
    [
        None,
        "",
        " ",
        "\n\t",
    ],
)
def test_empty_content(client, messages, config, content):
    configure_response(client, content)

    with pytest.raises(SynthesisError, match="Empty response content"):
        synthesize_answer(messages, config, client)


# Invalid structured output


@pytest.mark.parametrize(
    "content",
    [
        "Not JSON",
        '{"status": "answered"',
        "{}",
        "[]",
        "null",
        json.dumps(
            {
                "status": "invalid",
                "claims": [],
                "limitations": [],
            }
        ),
        json.dumps(
            {
                "status": "answered",
                "claims": [
                    {
                        "text": "Unsupported claim",
                        "citations": [],
                    }
                ],
                "limitations": [],
            }
        ),
        json.dumps(
            {
                "status": "answered",
                "claims": [],
                "limitations": [],
                "unexpected": True,
            }
        ),
    ],
)
def test_invalid_response(client, messages, config, content):
    configure_response(client, content)

    with pytest.raises(ValidationError):
        synthesize_answer(messages, config, client)


# API failures


def test_api_exception_propagates(client, messages, config):
    error = RuntimeError("Simulated API failure")

    client.chat.completions.create.side_effect = error

    with pytest.raises(RuntimeError) as exc:
        synthesize_answer(messages, config, client)

    assert exc.value is error


def test_no_application_retry_on_failure(client, messages, config):
    client.chat.completions.create.side_effect = RuntimeError("Simulated API failure")

    with pytest.raises(RuntimeError):
        synthesize_answer(messages, config, client)

    client.chat.completions.create.assert_called_once()


# Input preservation


def test_messages_are_not_modified(client, messages, config, valid_answer):
    original = [message.copy() for message in messages]

    configure_response(client, json.dumps(valid_answer))

    synthesize_answer(messages, config, client)

    assert messages == original
