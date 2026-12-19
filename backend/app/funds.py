"""Fon look-through, graf ve yoğunlaşma analizi HTTP API'si."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel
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
    report_periods,
)
from schemas.holding import AssetType, WeightBasis
from storage.db import get_session

router = APIRouter(prefix="/funds", tags=["exposure"])
SessionDep = Annotated[Session, Depends(get_session)]


class ExposureParams(BaseModel):
    as_of: date | None
    include_unreviewed: bool = False
    cutoff: float
    top_k_paths: int
    compare_with: str | None


class ExposureInput(BaseModel):
    fund_code: str
    period_end: str | None
    extraction_run_id: str | None
    document_id: int | None
    # False: the report still needs review, used only with include_unreviewed (decision 0017).
    reviewed: bool | None = None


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


class FundPeriod(BaseModel):
    """Bir dönem için exposure'un kullanacağı rapor."""

    period_end: date
    document_id: int
    extraction_run_id: str


class FundPeriods(BaseModel):
    fund_code: str
    periods: list[FundPeriod]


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
                reviewed=report.reviewed if report else None,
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
    as_of: Annotated[
        date | None,
        Query(
            description=(
                "Kökün dönem sonu bu tarihe en yakın raporu kullanılır (karar 0004); "
                "verilmezse en yeni rapor. compare_with fonu da aynı tarihle açılır."
            )
        ),
    ] = None,
    include_unreviewed: Annotated[
        bool,
        Query(
            description=(
                "Henüz incelenmemiş raporları da kullan (karar 0017): canlı araştırmada ağacın "
                "hemen görünmesi için. Sonuç taslaktır; inputs[].reviewed ve warnings bunu söyler."
            )
        ),
    ] = False,
) -> ExposureResponse:
    """Doğrulanmış run'lardan look-through, matris kontrolü, HHI ve isteğe bağlı overlap üret."""
    try:
        inputs = build_fund_graph(session, fund_code, as_of, include_unreviewed=include_unreviewed)
    except ExposureNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc

    compare_inputs = None
    compare_warning = None
    if compare_with:
        try:
            compare_inputs = build_fund_graph(
                session, compare_with, as_of, include_unreviewed=include_unreviewed
            )
        except ExposureNotFoundError as exc:
            if as_of is not None and fund_has_reports(session, compare_with):
                compare_warning = f"{exc} Overlap hesaplanamadı."
            elif fund_has_reports(session, compare_with):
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
    unreviewed = sorted(code for code, r in inputs.reports.items() if not r.reviewed)
    if unreviewed:
        warnings.insert(
            0,
            f"Henüz incelenmemiş {len(unreviewed)} rapor kullanıldı ({', '.join(unreviewed)}): "
            "bu sonuç taslaktır, incelenmiş sonuç yerine raporlanmamalıdır (karar 0017).",
        )
    if result.cycles:
        warnings.append(
            f"Graf {len(result.cycles)} fon döngüsü içeriyor; sonuç yakınsama ile çözüldü."
        )
    if not analytics.method_comparison.matches:
        warnings.append("Recursive ve matris look-through sonuçları tolerans içinde eşleşmiyor.")
    # A draft over unreviewed reports is never "ready", whatever its rows say (decision 0017).
    ready = result.lookthrough_ready and analytics.method_comparison.matches and not unreviewed

    return ExposureResponse(
        root_fund=fund_code,
        reference_date=result.reference_date,
        weight_basis=WeightBasis(result.weight_basis) if result.weight_basis else None,
        status="ready" if ready else "not_ready",
        params=ExposureParams(
            as_of=as_of,
            include_unreviewed=include_unreviewed,
            cutoff=cutoff,
            top_k_paths=top_k_paths,
            compare_with=compare_with,
        ),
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


@router.get("/{fund_code}/periods", response_model=FundPeriods)
def get_fund_periods(
    fund_code: Annotated[str, Path(pattern=r"^[A-Z0-9]{2,6}$")],
    session: SessionDep,
    include_unreviewed: Annotated[bool, Query()] = False,
) -> FundPeriods:
    """Fonun exposure'da kök olarak açılabilecek dönemleri, yeniden eskiye.

    Her dönem için exposure'un kullanacağı rapor (inceleme sonrası ok, KAP'ta yerine yenisi
    yayımlanmamış). Liste boşsa fonun açılabilir raporu yoktur; exposure 404 döner.
    """
    return FundPeriods(
        fund_code=fund_code,
        periods=[
            FundPeriod(
                period_end=report.period_end,
                document_id=report.document_id,
                extraction_run_id=str(report.run_id),
            )
            for report in report_periods(session, fund_code, include_unreviewed=include_unreviewed)
        ],
    )
