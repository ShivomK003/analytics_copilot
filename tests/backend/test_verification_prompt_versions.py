import pytest

from backend.app.services.agent.claim_verification import (
    VERIFICATION_SYSTEM_PROMPT,
    VERIFICATION_SYSTEM_PROMPT_V1,
    VERIFICATION_SYSTEM_PROMPT_V2,
    build_batch_verification_messages,
    get_verification_prompt,
)


@pytest.fixture
def cases():
    return [
        {
            "id": "C1",
            "claim": "The method achieved 80% accuracy.",
            "evidence": [
                {
                    "source_id": "S1",
                    "abstract": ("The proposed method achieved 80% accuracy."),
                }
            ],
        }
    ]


def test_default_prompt_is_v1():
    assert get_verification_prompt() == (VERIFICATION_SYSTEM_PROMPT_V1)


def test_original_prompt_alias_is_preserved():
    assert VERIFICATION_SYSTEM_PROMPT == (VERIFICATION_SYSTEM_PROMPT_V1)


def test_explicit_v1_selection():
    assert get_verification_prompt("v1") == (VERIFICATION_SYSTEM_PROMPT_V1)


def test_explicit_v2_selection():
    assert get_verification_prompt("v2") == (VERIFICATION_SYSTEM_PROMPT_V2)


def test_prompt_versions_are_different():
    assert VERIFICATION_SYSTEM_PROMPT_V1 != VERIFICATION_SYSTEM_PROMPT_V2


@pytest.mark.parametrize(
    "version",
    ["v3", "", "unknown", None],
)
def test_invalid_prompt_version(version):
    with pytest.raises(
        ValueError,
        match="Unknown verification prompt version",
    ):
        get_verification_prompt(version)


def test_default_messages_use_v1(cases):
    messages = build_batch_verification_messages(cases)

    assert messages[0]["content"] == (VERIFICATION_SYSTEM_PROMPT_V1)


def test_v2_messages_use_v2(cases):
    messages = build_batch_verification_messages(
        cases=cases,
        prompt_version="v2",
    )

    assert messages[0]["content"] == (VERIFICATION_SYSTEM_PROMPT_V2)


def test_prompt_version_does_not_change_payload(cases):
    messages_v1 = build_batch_verification_messages(
        cases=cases,
        prompt_version="v1",
    )

    messages_v2 = build_batch_verification_messages(
        cases=cases,
        prompt_version="v2",
    )

    assert messages_v1[1] == messages_v2[1]


def test_message_roles_are_preserved(cases):
    messages = build_batch_verification_messages(
        cases=cases,
        prompt_version="v2",
    )

    assert [message["role"] for message in messages] == [
        "system",
        "user",
    ]


def test_invalid_version_rejected_by_message_builder(cases):
    with pytest.raises(ValueError):
        build_batch_verification_messages(
            cases=cases,
            prompt_version="invalid",
        )
