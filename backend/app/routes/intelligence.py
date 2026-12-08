"""Additive Research Intelligence foundation routes."""

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from backend.app.schemas.intelligence import (
    CompositionResponse,
    CoverageResponse,
    EvidenceResponse,
    EvidenceSort,
    MomentumMatrixResponse,
    MomentumResponse,
    RelationshipsResponse,
    TopicCategoryHeatmapResponse,
    TopicsResponse,
)
from backend.app.services.analytics.intelligence_service import (
    AnalyticalWindowError,
    get_composition,
    get_coverage,
    get_evidence,
    get_momentum,
    get_momentum_matrix,
    get_relationships,
    get_topic_category_heatmap,
    get_topic_options,
)
from backend.app.services.analytics.research_filters import (
    analytical_date_range,
    analytical_topic_ids,
    evidence_category,
    evidence_topic_ids,
)

router = APIRouter(prefix="/intelligence", tags=["Research Intelligence"])


@router.get("/coverage", response_model=CoverageResponse)
def coverage() -> CoverageResponse:
    """Return whole-corpus coverage; database failures return a generic HTTP 500."""
    try:
        return get_coverage()
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail="Unable to retrieve research coverage."
        ) from exc


@router.get("/topics", response_model=TopicsResponse)
def topics(
    dates: Annotated[tuple[date | None, date | None], Depends(analytical_date_range)],
) -> TopicsResponse:
    """Return topic options for an optional inclusive UTC interval; invalid dates yield 422."""
    try:
        return get_topic_options(*dates)
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail="Unable to retrieve research topics."
        ) from exc


@router.get("/momentum", response_model=MomentumResponse)
def momentum(
    dates: Annotated[tuple[date | None, date | None], Depends(analytical_date_range)],
    topic_ids: Annotated[list[int], Depends(analytical_topic_ids)],
    mode: Literal["count", "index"] = "count",
    include_partial_weeks: bool = True,
) -> MomentumResponse:
    """Return weekly activity; invalid reporting windows return 422, SQL failures 500."""
    try:
        return get_momentum(*dates, topic_ids, mode, include_partial_weeks)
    except AnalyticalWindowError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail="Unable to retrieve research momentum."
        ) from exc


@router.get("/momentum-matrix", response_model=MomentumMatrixResponse)
def momentum_matrix(
    dates: Annotated[tuple[date | None, date | None], Depends(analytical_date_range)],
    topic_ids: Annotated[list[int], Depends(analytical_topic_ids)],
    window_weeks: Annotated[int, Query(ge=2, le=12)] = 4,
) -> MomentumMatrixResponse:
    """Return comparable full-week activity; insufficient history returns HTTP 422."""
    try:
        return get_momentum_matrix(*dates, topic_ids, window_weeks)
    except AnalyticalWindowError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail="Unable to retrieve research momentum matrix."
        ) from exc


@router.get("/relationships", response_model=RelationshipsResponse)
def relationships(
    dates: Annotated[tuple[date | None, date | None], Depends(analytical_date_range)],
    topic_ids: Annotated[list[int], Depends(analytical_topic_ids)],
    min_shared_papers: Annotated[int, Query(ge=1)] = 1,
) -> RelationshipsResponse:
    """Return topic associations; invalid parameters yield 422 and SQL failures generic 500."""
    try:
        return get_relationships(*dates, topic_ids, min_shared_papers)
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail="Unable to retrieve research relationships."
        ) from exc


@router.get("/topic-category-heatmap", response_model=TopicCategoryHeatmapResponse)
def topic_category_heatmap(
    dates: Annotated[tuple[date | None, date | None], Depends(analytical_date_range)],
    topic_ids: Annotated[list[int], Depends(analytical_topic_ids)],
    category_scope: Literal["all", "primary"] = "all",
) -> TopicCategoryHeatmapResponse:
    """Return topic/category intersections with all or primary category interpretation."""
    try:
        return get_topic_category_heatmap(*dates, topic_ids, category_scope)
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail="Unable to retrieve topic-category heatmap."
        ) from exc


@router.get("/composition", response_model=CompositionResponse)
def composition(
    dates: Annotated[tuple[date | None, date | None], Depends(analytical_date_range)],
    topic_ids: Annotated[list[int], Depends(analytical_topic_ids)],
    include_partial_weeks: bool = True,
) -> CompositionResponse:
    """Return overlapping weekly prevalence; invalid reporting intervals yield 422."""
    try:
        return get_composition(*dates, topic_ids, include_partial_weeks)
    except AnalyticalWindowError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail="Unable to retrieve research composition."
        ) from exc


@router.get("/evidence", response_model=EvidenceResponse)
def evidence(
    dates: Annotated[tuple[date | None, date | None], Depends(analytical_date_range)],
    topic_ids: Annotated[list[int], Depends(evidence_topic_ids)],
    category: Annotated[str | None, Depends(evidence_category)],
    category_scope: Literal["all", "primary"] = "all",
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=9223372036854775807)] = 0,
    q: Annotated[str | None, Query(max_length=200)] = None,
    sort: EvidenceSort = "published_desc",
) -> EvidenceResponse:
    """Return a bounded evidence page; topics are conjunctive and categories use exact scope."""
    try:
        return get_evidence(
            *dates, topic_ids, category, category_scope, limit, offset, q=q, sort=sort
        )
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail="Unable to retrieve research evidence."
        ) from exc
