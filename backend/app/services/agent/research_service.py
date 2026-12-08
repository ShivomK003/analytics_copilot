from functools import partial

from groq import Groq

from backend.app.services.agent.answer_verification import (
    verify_answer,
)
from backend.app.services.agent.context_budget import (
    calculate_evidence_budget,
)
from backend.app.services.agent.model_config import ModelConfig
from backend.app.services.agent.prompt_builder import build_messages
from backend.app.services.agent.response_repair import (
    synthesize_with_repair,
)
from backend.app.services.agent.response_schema import ResearchAnswer
from backend.app.services.agent.response_validation import (
    ResponseValidationError,
    validate_response,
)
from backend.app.services.agent.synthesis import synthesize_answer
from backend.app.services.agent.tokenization import count_tokens
from backend.app.services.evidence.evidence_assembly import (
    assemble_evidence,
)
from backend.app.services.evidence.evidence_budget import (
    build_evidence_context,
)


def research(
    query: str,
    config: ModelConfig,
    client: Groq,
    candidate_limit: int = 20,
    evidence_limit: int = 5,
    relevance_weight: float = 0.7,
    recommendation_limit: int = 5,
    enable_verification: bool = False,
    enable_relevance_diagnostics: bool = False,
    enable_response_repair: bool = False,
) -> dict:

    query = query.strip()

    if not query:
        raise ValueError("Please provide a valid query.")

    token_counter = partial(
        count_tokens,
        encoding_name=config.encoding_name,
    )

    messages = build_messages(
        query=query,
        evidence_context="",
    )

    fixed_prompt_tokens = sum(token_counter(message["content"]) for message in messages)

    evidence_budget = calculate_evidence_budget(
        context_window=config.context_window,
        completion_budget=config.max_completion_tokens,
        fixed_prompt_tokens=fixed_prompt_tokens,
        formatting_allowance=config.formatting_allowance,
        evidence_cap=config.evidence_cap,
    )

    assembly_options = {}

    if enable_relevance_diagnostics:
        assembly_options["enable_relevance_diagnostics"] = True

    assembled_evidence = assemble_evidence(
        query=query,
        candidate_limit=candidate_limit,
        evidence_limit=evidence_limit,
        relevance_weight=relevance_weight,
        **assembly_options,
    )

    evidence_result = build_evidence_context(
        assembly_result=assembled_evidence,
        total_budget=evidence_budget,
        count_tokens=token_counter,
        recommendation_limit=recommendation_limit,
    )

    primary = evidence_result["primary"]
    source_registry = evidence_result["source_registry"]

    evidence_context = primary["context"]

    final_messages = build_messages(
        query,
        evidence_context,
    )

    final_prompt_tokens = sum(
        token_counter(message["content"]) for message in final_messages
    )

    estimated_total_tokens = (
        final_prompt_tokens + config.max_completion_tokens + config.formatting_allowance
    )

    if estimated_total_tokens > config.context_window:
        raise ValueError("The total tokens exceed the context window budget")

    repair_report = None

    if not primary["included_papers"]:
        answer = ResearchAnswer(
            status="insufficient_evidence",
            claims=[],
            limitations=[
                (
                    "No research evidence could be included "
                    "within the available context budget."
                )
            ],
        )

        if enable_response_repair:
            repair_report = {
                "status": "not_applicable",
                "synthesis_attempts": 0,
                "repair_attempts": 0,
                "initial_error_type": None,
            }

    elif enable_response_repair:
        answer, repair_report = synthesize_with_repair(
            messages=final_messages,
            config=config,
            client=client,
            source_registry=source_registry,
            count_tokens=token_counter,
            synthesis_fn=synthesize_answer,
        )

    else:
        answer = synthesize_answer(
            final_messages,
            config,
            client,
        )

    errors = validate_response(
        answer=answer,
        source_registry=source_registry,
    )

    if errors:
        raise ResponseValidationError(errors)

    result = {
        "query": query,
        "answer": answer,
        "source_registry": source_registry,
        "recommendations": evidence_result["recommendations"],
        "token_budget": {
            "context_window": config.context_window,
            "fixed_prompt_tokens": fixed_prompt_tokens,
            "evidence_budget": evidence_budget,
            "evidence_tokens_used": primary["tokens_used"],
            "unused_evidence_budget": primary["unused_budget"],
            "final_prompt_tokens": final_prompt_tokens,
            "completion_budget": config.max_completion_tokens,
            "formatting_allowance": config.formatting_allowance,
            "estimated_total_tokens": estimated_total_tokens,
        },
    }

    if enable_verification:
        result["verification"] = verify_answer(
            answer=answer,
            included_papers=primary["included_papers"],
            config=config,
            client=client,
        )

    if enable_relevance_diagnostics:
        result["relevance"] = assembled_evidence["relevance"]

    if enable_response_repair:
        result["repair"] = repair_report

    return result
