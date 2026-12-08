import math
from statistics import mean, median
from typing import Any

REFERENCE_THRESHOLDS = (0.20, 0.30, 0.40, 0.50, 0.60)


def summarize_similarity(
    papers: list[dict[str, Any]],
) -> dict[str, Any]:

    scores = [float(paper["similarity"]) for paper in papers]

    if any(
        not math.isfinite(score) or not -1.000001 <= score <= 1.000001
        for score in scores
    ):
        raise ValueError("Invalid cosine similarity score.")

    return {
        "count": len(scores),
        "min_similarity": min(scores) if scores else None,
        "max_similarity": max(scores) if scores else None,
        "mean_similarity": mean(scores) if scores else None,
        "median_similarity": median(scores) if scores else None,
        "threshold_retention": {
            f"{threshold:.2f}": {
                "count": sum(score >= threshold for score in scores),
                "proportion": (
                    sum(score >= threshold for score in scores) / len(scores)
                    if scores
                    else None
                ),
            }
            for threshold in REFERENCE_THRESHOLDS
        },
    }


def assess_evidence_relevance(
    candidate_papers: list[dict[str, Any]],
    best_evidence_chunks: list[dict[str, Any]],
    selected_evidence: list[dict[str, Any]],
) -> dict[str, Any]:

    candidate_ids = {paper["paper_id"] for paper in candidate_papers}

    scored_ids = {chunk["paper_id"] for chunk in best_evidence_chunks}

    selected_ids = {paper["paper_id"] for paper in selected_evidence}

    if not selected_ids <= scored_ids <= candidate_ids:
        raise ValueError("Inconsistent evidence provenance.")

    if not candidate_papers:
        status = "no_candidates"
    elif not best_evidence_chunks:
        status = "no_scored_evidence"
    elif not selected_evidence:
        status = "no_selected_evidence"
    else:
        status = "completed"

    return {
        "status": status,
        "mode": "observation",
        "metric": "best_chunk_cosine_similarity",
        "candidate_count": len(candidate_ids),
        "scored_candidate_count": len(scored_ids),
        "unscored_candidate_count": len(candidate_ids - scored_ids),
        "selected_evidence_count": len(selected_ids),
        "scoring_coverage": (
            len(scored_ids) / len(candidate_ids) if candidate_ids else None
        ),
        "candidate_similarity": summarize_similarity(best_evidence_chunks),
        "selected_similarity": summarize_similarity(selected_evidence),
    }
