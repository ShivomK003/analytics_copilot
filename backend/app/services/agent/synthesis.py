from groq import Groq

from backend.app.services.agent.model_config import ModelConfig
from backend.app.services.agent.response_schema import ResearchAnswer


class SynthesisError(RuntimeError):
    pass


def synthesize_answer(
    messages: list[dict[str, str]],
    config: ModelConfig,
    client: Groq,
) -> ResearchAnswer:

    schema = ResearchAnswer.model_json_schema()

    # 2. Make the Groq API request
    response = client.chat.completions.create(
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
                "schema": schema,
            },
        },
    )
    # 3. Check that choices exist
    if not response.choices:
        raise SynthesisError("Choices does not exist in the response")
    choice = response.choices[0]

    # 4. Check the finish reason
    if choice.finish_reason != "stop":
        raise SynthesisError(f"Unexpected finish reason: {choice.finish_reason}")

    # 5. Check that content exists
    content = choice.message.content
    if not content or not content.strip():
        raise SynthesisError("Empty response content")

    # 6. Parse and validate the response
    answer = ResearchAnswer.model_validate_json(content)

    # 7. Return the validated ResearchAnswer
    return answer
