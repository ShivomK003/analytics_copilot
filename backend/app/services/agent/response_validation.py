from backend.app.services.agent.response_schema import ResearchAnswer


def validate_citations(
    answer: ResearchAnswer,
    source_registry: dict,
) -> list[str]:

    errors = []

    for claim_no, claim in enumerate(answer.claims, start=1):
        seen_citations = set()

        for citation_no, citation in enumerate(claim.citations, start=1):
            if not citation.strip():
                errors.append(f"Claim {claim_no}: Citation {citation_no} is blank")

            elif citation not in source_registry:
                errors.append(f"Claim {claim_no}: Unknown citation {citation!r}")

            if citation in seen_citations:
                errors.append(f"Claim {claim_no}: Duplicate citation {citation!r}")

            seen_citations.add(citation)

    return errors


def validate_claims(answer: ResearchAnswer) -> list[str]:
    errors = []

    for claim_no, claim in enumerate(answer.claims, start=1):
        if not claim.text.strip():
            errors.append(f"Claim {claim_no}: Claim text is blank")

    return errors


def validate_limitations(answer: ResearchAnswer) -> list[str]:
    errors = []

    for limitation_no, limitation in enumerate(answer.limitations, start=1):
        if not limitation.strip():
            errors.append(f"Limitation {limitation_no}: Limitation is blank")

    return errors


def validate_status(answer: ResearchAnswer) -> list[str]:
    errors = []

    if answer.status in ("answered", "partially_answered") and not answer.claims:
        errors.append(f"Status {answer.status!r} requires at least one claim")

    if answer.status == "insufficient_evidence" and answer.claims:
        errors.append("Status 'insufficient_evidence' must not contain claims")

    if (
        answer.status in ("partially_answered", "insufficient_evidence")
        and not answer.limitations
    ):
        errors.append(f"Status {answer.status!r} requires at least one limitation")

    return errors


def validate_response(
    answer: ResearchAnswer,
    source_registry: dict,
) -> list[str]:

    errors = []

    errors.extend(validate_citations(answer, source_registry))
    errors.extend(validate_claims(answer))
    errors.extend(validate_limitations(answer))
    errors.extend(validate_status(answer))

    return errors


class ResponseValidationError(RuntimeError):
    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("Response validation failed: " + "; ".join(errors))
