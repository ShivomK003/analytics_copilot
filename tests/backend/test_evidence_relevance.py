import pytest

from backend.app.services.evidence.evidence_relevance import (
    assess_evidence_relevance,
    summarize_similarity,
)


@pytest.fixture
def candidates():
    return [
        {"paper_id": "P1"},
        {"paper_id": "P2"},
        {"paper_id": "P3"},
        {"paper_id": "P4"},
    ]


@pytest.fixture
def chunks():
    return [
        {"paper_id": "P1", "similarity": 0.70},
        {"paper_id": "P2", "similarity": 0.50},
        {"paper_id": "P3", "similarity": 0.30},
    ]


def test_similarity_statistics(chunks):
    result = summarize_similarity(chunks)

    assert result["count"] == 3
    assert result["min_similarity"] == 0.30
    assert result["max_similarity"] == 0.70
    assert result["mean_similarity"] == pytest.approx(0.50)
    assert result["median_similarity"] == 0.50


def test_threshold_retention(chunks):
    result = summarize_similarity(chunks)

    retention = result["threshold_retention"]

    assert retention["0.20"]["count"] == 3
    assert retention["0.30"]["count"] == 3
    assert retention["0.40"]["count"] == 2
    assert retention["0.50"]["count"] == 2
    assert retention["0.60"]["count"] == 1

    assert retention["0.50"]["proportion"] == pytest.approx(2 / 3)


def test_empty_similarity_summary():
    result = summarize_similarity([])

    assert result["count"] == 0
    assert result["min_similarity"] is None
    assert result["max_similarity"] is None
    assert result["mean_similarity"] is None
    assert result["median_similarity"] is None

    for retention in result["threshold_retention"].values():
        assert retention["count"] == 0
        assert retention["proportion"] is None


@pytest.mark.parametrize(
    "score",
    [
        float("nan"),
        float("inf"),
        float("-inf"),
        1.5,
        -1.5,
    ],
)
def test_invalid_similarity(score):
    with pytest.raises(ValueError):
        summarize_similarity([{"similarity": score}])


def test_negative_similarity_is_valid():
    result = summarize_similarity([{"similarity": -0.20}])

    assert result["min_similarity"] == -0.20
    assert result["threshold_retention"]["0.20"]["count"] == 0


def test_relevance_assessment(candidates, chunks):
    selected = [chunks[0], chunks[2]]

    result = assess_evidence_relevance(
        candidates,
        chunks,
        selected,
    )

    assert result["status"] == "completed"
    assert result["mode"] == "observation"
    assert result["candidate_count"] == 4
    assert result["scored_candidate_count"] == 3
    assert result["unscored_candidate_count"] == 1
    assert result["selected_evidence_count"] == 2
    assert result["scoring_coverage"] == 0.75

    assert result["candidate_similarity"]["count"] == 3
    assert result["selected_similarity"]["count"] == 2


def test_no_candidates():
    result = assess_evidence_relevance([], [], [])

    assert result["status"] == "no_candidates"
    assert result["scoring_coverage"] is None


def test_no_scored_evidence(candidates):
    result = assess_evidence_relevance(candidates, [], [])

    assert result["status"] == "no_scored_evidence"
    assert result["unscored_candidate_count"] == 4
    assert result["scoring_coverage"] == 0.0


def test_no_selected_evidence(candidates, chunks):
    result = assess_evidence_relevance(candidates, chunks, [])

    assert result["status"] == "no_selected_evidence"
    assert result["selected_evidence_count"] == 0


def test_invalid_candidate_provenance(candidates, chunks):
    invalid_chunks = chunks + [{"paper_id": "P99", "similarity": 0.8}]

    with pytest.raises(ValueError):
        assess_evidence_relevance(candidates, invalid_chunks, [])


def test_invalid_selected_provenance(candidates, chunks):
    with pytest.raises(ValueError):
        assess_evidence_relevance(
            candidates,
            chunks,
            [{"paper_id": "P4", "similarity": 0.8}],
        )


def test_assessment_does_not_modify_evidence(candidates, chunks):
    from copy import deepcopy

    selected = [chunks[0], chunks[2]]

    original = deepcopy((candidates, chunks, selected))

    assess_evidence_relevance(candidates, chunks, selected)

    assert (candidates, chunks, selected) == original
