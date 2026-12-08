from unittest.mock import Mock

import pytest

from backend.app.services.evidence import evidence_assembly


@pytest.fixture
def pipeline(monkeypatch):
    candidates = [
        {"paper_id": "P1", "title": "Paper 1"},
        {"paper_id": "P2", "title": "Paper 2"},
        {"paper_id": "P3", "title": "Paper 3"},
    ]

    chunks = [
        {"paper_id": "P1", "similarity": 0.70},
        {"paper_id": "P2", "similarity": 0.50},
        {"paper_id": "P3", "similarity": 0.30},
    ]

    search = Mock(return_value=candidates)
    retrieval = Mock(return_value=chunks)
    selection = Mock(return_value=chunks[:2])

    monkeypatch.setattr(
        evidence_assembly,
        "search_hybrid_papers",
        search,
    )

    monkeypatch.setattr(
        evidence_assembly,
        "retrieve_best_evidence_chunks",
        retrieval,
    )

    monkeypatch.setattr(
        evidence_assembly,
        "select_mmr_evidence",
        selection,
    )

    return {
        "search": search,
        "retrieval": retrieval,
        "selection": selection,
    }


def test_diagnostics_disabled_by_default(pipeline):
    result = evidence_assembly.assemble_evidence(query="Example research question")

    assert "relevance" not in result


def test_diagnostics_enabled(pipeline):
    result = evidence_assembly.assemble_evidence(
        query="Example research question",
        enable_relevance_diagnostics=True,
    )

    report = result["relevance"]

    assert report["status"] == "completed"
    assert report["mode"] == "observation"
    assert report["candidate_count"] == 3
    assert report["scored_candidate_count"] == 3
    assert report["selected_evidence_count"] == 2
    assert report["scoring_coverage"] == 1.0

    assert report["candidate_similarity"]["mean_similarity"] == pytest.approx(0.50)

    assert report["selected_similarity"]["mean_similarity"] == pytest.approx(0.60)


def test_diagnostics_preserve_assembly(pipeline):
    baseline = evidence_assembly.assemble_evidence(query="Example research question")

    observed = evidence_assembly.assemble_evidence(
        query="Example research question",
        enable_relevance_diagnostics=True,
    )

    observed.pop("relevance")

    assert baseline == observed


def test_diagnostics_with_no_candidates(pipeline):
    pipeline["search"].return_value = []

    result = evidence_assembly.assemble_evidence(
        query="Example research question",
        enable_relevance_diagnostics=True,
    )

    assert result["relevance"]["status"] == "no_candidates"
    assert result["selected_evidence"] == []

    pipeline["retrieval"].assert_not_called()
    pipeline["selection"].assert_not_called()


def test_diagnostics_with_no_chunks(pipeline):
    pipeline["retrieval"].return_value = []

    result = evidence_assembly.assemble_evidence(
        query="Example research question",
        enable_relevance_diagnostics=True,
    )

    report = result["relevance"]

    assert report["status"] == "no_scored_evidence"
    assert report["candidate_count"] == 3
    assert report["unscored_candidate_count"] == 3
    assert report["scoring_coverage"] == 0.0

    assert result["selected_evidence"] == []
    assert len(result["remaining_candidates"]) == 3

    pipeline["selection"].assert_not_called()


def test_diagnostics_with_no_selected_evidence(pipeline):
    pipeline["selection"].return_value = []

    result = evidence_assembly.assemble_evidence(
        query="Example research question",
        enable_relevance_diagnostics=True,
    )

    assert result["relevance"]["status"] == "no_selected_evidence"

    assert result["selected_evidence"] == []
    assert len(result["remaining_candidates"]) == 3


def test_diagnostics_do_not_repeat_retrieval(pipeline):
    evidence_assembly.assemble_evidence(
        query="Example research question",
        enable_relevance_diagnostics=True,
    )

    pipeline["search"].assert_called_once()
    pipeline["retrieval"].assert_called_once()
    pipeline["selection"].assert_called_once()
