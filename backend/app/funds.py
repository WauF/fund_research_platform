"""Fon look-through, graf ve yoğunlaşma analizi HTTP API'si."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from exposure.analytics import (
    compare_methods,
    direct_exposures,
    fund_overlap,
    herfindahl_hirschman,
)
from exposure.lookthrough import LookThroughResult, look_through
from exposure.service import (
    ExposureGraphInput,
    ExposureNotFoundError,
    build_fund_graph,
    fund_has_reports,
    instrument_weights,
)
from schemas.holding import AssetType, WeightBasis
from storage.db import get_session

router = APIRouter(prefix="/funds", tags=["exposure"])
SessionDep = Annotated[Session, Depends(get_session)]


class ExposureParams(BaseModel):
    cutoff: float
    top_k_paths: int
    compare_with: str | None


class ExposureInput(BaseModel):
    fund_code: str
    period_end: str | None
    extraction_run_id: str | None
    document_id: int | None
    # Where the report came from (#69): its KAP disclosure and when it was published there,
    # whether it corrects an earlier report, and how its text was read (pdfplumber or ocr: ...).
    kap_url: str | None = None
    published_at: datetime | None = None
    revision: str | None = None
    text_source: str | None = None


class ExposureRow(BaseModel):
    """One report row behind an exposure: open it on the review screen, at its PDF page (#69)."""

    fund_code: str
    document_id: int | None
    extraction_run_id: str
    row_no: int
    page: int
    weight: float  # the row's weight in its own fund's report


class ExposurePath(BaseModel):
    path: list[str]
    weight: float


class ExposureOut(BaseModel):
    key: str
    kind: Literal["asset", "unresolved", "cut_off"]
    label: str
    asset_type: AssetType | None
    isin: str | None
    fund_code: str | None
    currency: str | None
    weight: float
    paths: list[ExposurePath]
    rows: list[ExposureRow] = Field(
        default_factory=list, description="The report rows the leaf was read from"
    )


class UnresolvedFund(BaseModel):
    fund_code: str
    weight: float
    reason: Literal["no_report", "below_cutoff"]


class ReviewRowOut(BaseModel):
    fund_code: str
    period_end: str
    row_no: int


class GraphNode(BaseModel):
    key: str
    kind: Literal["fund", "leaf"]
    label: str
    unresolved: bool


class GraphEdge(BaseModel):
    source: str
    target: str
    weight: float


class ExposureGraph(BaseModel):
    nodes: list[GraphNode]
    edges: list[GraphEdge]


class MethodComparisonOut(BaseModel):
    matches: bool
    tolerance: float
    max_abs_difference: float
    recursive_total: float
    matrix_total: float


class HhiOut(BaseModel):
    direct: float
    lookthrough: float
    change: float


class ExposureAnalytics(BaseModel):
    method_comparison: MethodComparisonOut
    hhi: HhiOut


class SharedPosition(BaseModel):
    key: str
    label: str
    weight: float


class FundOverlapOut(BaseModel):
    fund_code: str
    score: float
    shared: list[SharedPosition]


class ExposureResponse(BaseModel):
    root_fund: str
    reference_date: str | None
    weight_basis: WeightBasis | None
    status: Literal["ready", "not_ready"]
    params: ExposureParams
    inputs: list[ExposureInput]
    total: float
    coverage: float
    max_date_gap_days: int | None
    exposures: list[ExposureOut]
    unresolved: list[UnresolvedFund]
    review_rows: list[ReviewRowOut]
    cycles: list[list[str]]
    warnings: list[str]
    graph: ExposureGraph | None
    analytics: ExposureAnalytics
    overlap: FundOverlapOut | None


def _node_label(inputs: ExposureGraphInput, key: str) -> str:
    data = inputs.graph.nodes.get(key, {})
    if label := data.get("label"):
        return str(label)
    return key.split(":", 1)[-1]


def _source_rows(inputs: ExposureGraphInput, key: str) -> list[ExposureRow]:
    """The report rows on the edges into a leaf (or into a fund that wasn't opened)."""
    runs = {str(report.run_id): report for report in inputs.reports.values()}
    found = []
    for source, _, data in inputs.graph.in_edges(key, data=True):
        for run_id, row_no, page, weight in data.get("rows", []):
            report = runs.get(run_id)
            found.append(
                ExposureRow(
                    fund_code=source.removeprefix("FUND:"),
                    document_id=report.document_id if report else None,
                    extraction_run_id=run_id,
                    row_no=row_no,
                    page=page,
                    weight=weight,
                )
            )
    return sorted(found, key=lambda row: (-abs(row.weight), row.fund_code, row.row_no))


def _exposures(inputs: ExposureGraphInput, result: LookThroughResult) -> list[ExposureOut]:
    rows = []
    for raw_key, weight in result.exposures.items():
        key = raw_key.removeprefix("UNRESOLVED:")
        data = inputs.graph.nodes.get(key, {})
        if key in result.cut_off:
            kind = "cut_off"
        elif key in result.unresolved:
            kind = "unresolved"
        else:
            kind = "asset"
        asset_type = data.get("asset_type")
        rows.append(
            ExposureOut(
                key=key,
                kind=kind,
                label=_node_label(inputs, key),
                asset_type=AssetType(asset_type) if asset_type else None,
                isin=data.get("isin"),
                fund_code=key.removeprefix("FUND:") if key.startswith("FUND:") else None,
                currency=data.get("currency"),
                weight=weight,
                paths=[
                    ExposurePath(path=path, weight=path_weight)
                    for path, path_weight in result.contributions[raw_key]
                ],
                rows=_source_rows(inputs, key),
            )
        )
    return sorted(rows, key=lambda row: (-abs(row.weight), row.key))


def _unresolved(result: LookThroughResult) -> list[UnresolvedFund]:
    rows = [
        UnresolvedFund(fund_code=key.removeprefix("FUND:"), weight=weight, reason="no_report")
        for key, weight in result.unresolved.items()
    ]
    rows.extend(
        UnresolvedFund(fund_code=key.removeprefix("FUND:"), weight=weight, reason="below_cutoff")
        for key, weight in result.cut_off.items()
    )
    return sorted(rows, key=lambda row: (-abs(row.weight), row.fund_code, row.reason))


def _graph(inputs: ExposureGraphInput) -> ExposureGraph:
    nodes = [
        GraphNode(
            key=key,
            kind=data.get("kind", "leaf"),
            label=_node_label(inputs, key),
            unresolved=bool(data.get("unresolved")),
        )
        for key, data in sorted(inputs.graph.nodes(data=True))
    ]
    edges = [
        GraphEdge(source=source, target=target, weight=float(data.get("weight", 0.0)))
        for source, target, data in sorted(inputs.graph.edges(data=True))
    ]
    return ExposureGraph(nodes=nodes, edges=edges)


def _inputs(inputs: ExposureGraphInput, root_code: str) -> list[ExposureInput]:
    ordered_codes = [root_code, *sorted(inputs.requested_funds - {root_code})]
    rows = []
    for code in ordered_codes:
        report = inputs.reports.get(code)
        rows.append(
            ExposureInput(
                fund_code=code,
                period_end=report.period_end.isoformat() if report else None,
                extraction_run_id=str(report.run_id) if report else None,
                document_id=report.document_id if report else None,
                kap_url=report.kap_url if report else None,
                published_at=report.published_at if report else None,
                revision=report.revision if report else None,
                text_source=report.text_source if report else None,
            )
        )
    return rows


def _analytics(inputs: ExposureGraphInput, root: str) -> tuple[ExposureAnalytics, dict[str, float]]:
    comparison = compare_methods(inputs.graph, root)
    # Artık satırlar (fon düzeyi kalemler, açıklanmayan fark) yoğunlaşma değildir; HHI dışında.
    direct_hhi = herfindahl_hirschman(
        instrument_weights(inputs.graph, direct_exposures(inputs.graph, root))
    )
    lookthrough_hhi = herfindahl_hirschman(instrument_weights(inputs.graph, comparison.recursive))
    return (
        ExposureAnalytics(
            method_comparison=MethodComparisonOut(
                matches=comparison.matches,
                tolerance=comparison.tolerance,
                max_abs_difference=comparison.max_abs_difference,
                recursive_total=sum(comparison.recursive.values()),
                matrix_total=sum(comparison.matrix.values()),
            ),
            hhi=HhiOut(
                direct=direct_hhi,
                lookthrough=lookthrough_hhi,
                change=lookthrough_hhi - direct_hhi,
            ),
        ),
        comparison.recursive,
    )


def _overlap(
    first_inputs: ExposureGraphInput,
    first_exact: dict[str, float],
    second_inputs: ExposureGraphInput,
    second_code: str,
) -> FundOverlapOut:
    second_root = f"FUND:{second_code}"
    second_exact = compare_methods(second_inputs.graph, second_root).recursive
    overlap = fund_overlap(first_exact, second_exact)
    shared = [
        SharedPosition(
            key=key,
            label=_node_label(first_inputs, key)
            if key in first_inputs.graph
            else _node_label(second_inputs, key),
            weight=weight,
        )
        for key, weight in sorted(overlap.shared.items(), key=lambda item: (-item[1], item[0]))
    ]
    return FundOverlapOut(fund_code=second_code, score=overlap.score, shared=shared)


@router.get(
    "/{fund_code}/exposure",
    response_model=ExposureResponse,
    responses={status.HTTP_404_NOT_FOUND: {"description": "No successful report for the fund"}},
)
def get_fund_exposure(
    fund_code: Annotated[str, Path(pattern=r"^[A-Z0-9]{2,6}$")],
    session: SessionDep,
    include_graph: Annotated[bool, Query()] = False,
    cutoff: Annotated[float, Query(ge=0, le=1)] = 0.0005,
    top_k_paths: Annotated[int, Query(ge=1, le=20)] = 5,
    compare_with: Annotated[str | None, Query(pattern=r"^[A-Z0-9]{2,6}$")] = None,
) -> ExposureResponse:
    """Doğrulanmış run'lardan look-through, matris kontrolü, HHI ve isteğe bağlı overlap üret."""
    try:
        inputs = build_fund_graph(session, fund_code)
    except ExposureNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc

    compare_inputs = None
    compare_warning = None
    if compare_with:
        try:
            compare_inputs = build_fund_graph(session, compare_with)
        except ExposureNotFoundError:
            if fund_has_reports(session, compare_with):
                compare_warning = (
                    f"{compare_with} için inceleme sonrası başarılı rapor yok; "
                    "overlap hesaplanamadı."
                )
            else:
                compare_warning = (
                    f"{compare_with} için kayıtlı rapor yok; fon kodunu kontrol edin. "
                    "Overlap hesaplanamadı."
                )

    root = f"FUND:{fund_code}"
    result = look_through(inputs.graph, root, top_k_paths=top_k_paths, cutoff=cutoff)
    analytics, exact = _analytics(inputs, root)
    warnings = list(result.warnings)
    if compare_warning:
        warnings.append(compare_warning)
    if result.cycles:
        warnings.append(
            f"Graf {len(result.cycles)} fon döngüsü içeriyor; sonuç yakınsama ile çözüldü."
        )
    if not analytics.method_comparison.matches:
        warnings.append("Recursive ve matris look-through sonuçları tolerans içinde eşleşmiyor.")
    ready = result.lookthrough_ready and analytics.method_comparison.matches

    return ExposureResponse(
        root_fund=fund_code,
        reference_date=result.reference_date,
        weight_basis=WeightBasis(result.weight_basis) if result.weight_basis else None,
        status="ready" if ready else "not_ready",
        params=ExposureParams(cutoff=cutoff, top_k_paths=top_k_paths, compare_with=compare_with),
        inputs=_inputs(inputs, fund_code),
        total=result.total,
        coverage=result.coverage,
        max_date_gap_days=result.max_date_gap_days,
        exposures=_exposures(inputs, result),
        unresolved=_unresolved(result),
        review_rows=[
            ReviewRowOut(fund_code=code, period_end=period_end, row_no=row_no)
            for code, period_end, row_no in result.review_rows
        ],
        cycles=result.cycles,
        warnings=warnings,
        graph=_graph(inputs) if include_graph else None,
        analytics=analytics,
        overlap=_overlap(inputs, exact, compare_inputs, compare_with)
        if compare_inputs and compare_with
        else None,
    )
