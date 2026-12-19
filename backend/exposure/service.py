"""Veritabanındaki doğrulanmış raporlardan üretim look-through grafı hazırlar."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

import networkx as nx
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from exposure.graph import build_graph
from schemas.holding import FUND_LIKE, Holding, ReportSummary, Status, WeightBasis
from storage import corrections, sources
from storage.models import ExtractionRun, HoldingRow


class ExposureNotFoundError(LookupError):
    """Bir fon için doğrulanmış rapor bulunamadığında yükseltilir."""


@dataclass(frozen=True)
class SelectedReport:
    """Bir fon için seçilen tek extraction run ve doğrulanmış satırları."""

    fund_code: str
    period_end: date
    run_id: UUID
    document_id: int
    created_at: datetime
    published_at: datetime | None  # KAP'ta yayımlanma; elle yüklenen dokümanda yok
    holdings: tuple[Holding, ...]
    summary: ReportSummary | None
    # False: the run still needs review; only the "not reviewed yet" view uses it (decision 0017).
    reviewed: bool = True


@dataclass(frozen=True)
class ExposureGraphInput:
    """Motor grafı ile rapor seçimlerinin açıklanabilir özetini taşır."""

    graph: nx.DiGraph
    reports: dict[str, SelectedReport]
    requested_funds: frozenset[str]


def fund_has_reports(session: Session, fund_code: str) -> bool:
    """Fonun durumu ne olursa olsun kayıtlı en az bir rapor satırı var mı?"""
    query = select(HoldingRow.id).where(HoldingRow.fund_code == fund_code).limit(1)
    return session.scalar(query) is not None


def _reports_for_fund(
    session: Session, fund_code: str, *, include_unreviewed: bool = False
) -> list[SelectedReport]:
    """Fonun inceleme sonrası başarılı run'larını etkin satırlarıyla getir.

    include_unreviewed: inceleme bekleyen run'lar da (reviewed=False), "henüz incelenmedi"
    görünümü için (karar 0017). Ağırlık tabanı bilinmeyen run yine girmez: FTD ile karışır.
    """
    query = (
        select(ExtractionRun)
        .join(HoldingRow, HoldingRow.extraction_run_id == ExtractionRun.id)
        .where(HoldingRow.fund_code == fund_code)
        .options(
            selectinload(ExtractionRun.holdings),
            selectinload(ExtractionRun.summary),
            selectinload(ExtractionRun.corrections),
        )
        .order_by(ExtractionRun.created_at.desc())
    )

    published = sources.fund_sources(session, fund_code)
    reports = []
    for run in session.scalars(query).unique():
        # KAP'ta düzeltilmiş (yerine yenisi yayımlanmış) rapor saklanır ama hesaba girmez (0015).
        # Elle yüklenen dokümanın KAP kaydı yoktur; run'ın kendi dönemi kullanılır.
        source = None
        if run.document_id in published:
            source = sources.standing(published[run.document_id])
            if source is None:
                continue
        reviewed = corrections.effective_status(run) is Status.OK
        if not reviewed and not include_unreviewed:
            continue
        view = corrections.effective_run(run)
        holdings = tuple(row for row in view.holdings if row.fund_code == fund_code)
        if not holdings:
            continue
        if not reviewed and any(h.weight_basis is not WeightBasis.TOTAL for h in holdings):
            continue  # FPD ya da bilinmeyen taban FTD ile karışmasın (karar 0009)
        if source:  # Dönem KAP'a beyan edilendir; run daha önce elle tarihlenmiş olabilir.
            period = {
                "period_start": source.period_start,
                "period_end": source.period_end,
                "report_kind": source.report_kind,
            }
            holdings = tuple(row.model_copy(update=period) for row in holdings)
        period_end = holdings[0].period_end
        if any(holding.period_end != period_end for holding in holdings):
            raise ValueError(f"run {run.id} birden fazla period_end içeriyor")
        reports.append(
            SelectedReport(
                fund_code=fund_code,
                period_end=period_end,
                run_id=run.id,
                document_id=run.document_id,
                created_at=run.created_at,
                published_at=_utc(source.published_at) if source else None,
                holdings=holdings,
                summary=view.summary,
                reviewed=reviewed,
            )
        )
    return reports


def _utc(moment: datetime) -> datetime:
    """SQLite saat dilimini saklamaz; karşılaştırma için UTC say."""
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _recency(report: SelectedReport) -> tuple[float, float]:
    """Aynı dönem için: önce KAP'ta en son yayımlanan rapor, sonra onun en yeni run'ı."""
    published = report.published_at.timestamp() if report.published_at else 0.0
    return published, report.created_at.timestamp()


def _latest(reports: list[SelectedReport]) -> SelectedReport:
    """Kök fon için en yeni dönemi, aynı dönemde en son yayımlananın en yeni run'ını seç."""
    return max(
        reports,
        key=lambda report: (
            report.period_end,
            report.reviewed,  # aynı dönemde incelenmiş rapor önce (karar 0017)
            _recency(report),
            str(report.run_id),
        ),
    )


def _root(reports: list[SelectedReport], as_of: date | None) -> SelectedReport:
    """Kök fonun raporu: as_of yoksa en yenisi, varsa dönem sonu as_of'a en yakın olanı.

    Eşitlikte alt fonlardaki gibi yeni dönem ve son yayımlanan run kazanır (karar 0014). En yakın
    rapor bile MAX_GAP_DAYS'ten uzaksa o tarih için kök açılmaz: başka bir dönemin sonucu o tarihin
    sonucu gibi gösterilmez.
    """
    if as_of is None:
        return _latest(reports)
    root = _closest(reports, as_of)
    if root is None:
        periods = ", ".join(sorted({report.period_end.isoformat() for report in reports}))
        raise ExposureNotFoundError(
            f"{reports[0].fund_code} için {as_of.isoformat()} tarihine "
            f"{sources.MAX_GAP_DAYS} günden yakın rapor yok; mevcut dönemler: {periods}"
        )
    return root


def _closest(reports: list[SelectedReport], reference_date: date) -> SelectedReport | None:
    """Alt fon için kök referans tarihine en yakın raporu deterministik seç.

    En yakını bile MAX_GAP_DAYS'ten uzaksa fon açılmaz (karar 0015).
    """
    near = [
        report
        for report in reports
        if abs((report.period_end - reference_date).days) <= sources.MAX_GAP_DAYS
    ]
    return min(
        near,
        default=None,
        key=lambda report: (
            abs((report.period_end - reference_date).days),
            -report.period_end.toordinal(),
            not report.reviewed,  # aynı dönemde incelenmiş rapor önce (karar 0017)
            tuple(-moment for moment in _recency(report)),
            str(report.run_id),
        ),
    )


UNEXPLAINED_GAP_THRESHOLD = Decimal("0.0005")
"""Tablo toplamı ile FPD/FTD arasındaki farkın ayrı satır olarak gösterildiği eşik (%0,05).

Daha küçük farklar yüzlerce satırın yuvarlamasından gelir; her fon için satır üretmez.
"""


def is_residual(graph: nx.DiGraph, key: str) -> bool:
    """Düğüm bir enstrüman değil, rapor özetinden türetilen artık satır mı?"""
    return bool(graph.nodes.get(key, {}).get("residual"))


def instrument_weights(graph: nx.DiGraph, weights: dict[str, float]) -> dict[str, float]:
    """Artık satırları çıkar: HHI gibi yoğunlaşma ölçüleri yalnız enstrümanları sayar."""
    return {key: weight for key, weight in weights.items() if not is_residual(graph, key)}


def _add_residual(
    graph: nx.DiGraph,
    code: str,
    *,
    target: str,
    label: str,
    asset_type: str | None,
    currency: str,
    weight: Decimal,
) -> None:
    graph.add_node(
        target,
        kind="leaf",
        label=label,
        asset_type=asset_type,
        isin=None,
        currency=currency,
        unresolved=False,
        residual=True,
    )
    graph.add_edge(f"FUND:{code}", target, weight=float(weight))


def _add_fund_level_residuals(graph: nx.DiGraph, reports: dict[str, SelectedReport]) -> None:
    """Holding satırlarında görünmeyen payı iki açık yaprakla göster.

    - ``(FTD − FPD) / FTD``: özetteki fon düzeyi kalemler (hazır değerler, alacaklar, diğer
      varlıklar, borçlar). Holding değildir ama fon değerinin parçasıdır.
    - ``FPD/FTD − Σw``: tablonun FPD'yi açıklamayan kısmı (eksik/okunamamış satır, çift sayım).
      Bilanço kalemi gibi etiketlenmez; yalnız mutlak değeri eşiğin üstündeyse eklenir.
    """
    for code, report in reports.items():
        summary = report.summary
        if summary is None or any(
            holding.weight_basis is not WeightBasis.TOTAL for holding in report.holdings
        ):
            continue
        portfolio_share = summary.portfolio_share()
        fund_level = Decimal(1) - portfolio_share
        if abs(fund_level) > Decimal("1e-12"):
            _add_residual(
                graph,
                code,
                target=f"NAME:{code} FON DUZEYI DIGER VARLIK VE YUKUMLULUKLER",
                label=f"Fon düzeyi diğer varlık ve yükümlülükler ({code})",
                asset_type="other",
                currency=summary.currency,
                weight=fund_level,
            )
        rows_total = sum((holding.weight for holding in report.holdings), start=Decimal(0))
        unexplained = portfolio_share - rows_total
        if abs(unexplained) > UNEXPLAINED_GAP_THRESHOLD:
            _add_residual(
                graph,
                code,
                target=f"NAME:{code} TABLODA ACIKLANMAYAN FARK",
                label=f"Tabloda açıklanmayan fark ({code})",
                asset_type=None,
                currency=summary.currency,
                weight=unexplained,
            )


def closest_report(session: Session, fund_code: str, reference: date) -> SelectedReport | None:
    """Look-through'un bu referans tarihte alt fon için kullanacağı rapor; yoksa None."""
    return _closest(_reports_for_fund(session, fund_code), reference)


def report_periods(
    session: Session, fund_code: str, *, include_unreviewed: bool = False
) -> list[SelectedReport]:
    """Fonun exposure'a girebilecek raporları, her dönem için kullanılacak olanı, yeniden eskiye."""
    best: dict[date, SelectedReport] = {}
    code = fund_code.strip().upper()
    for report in _reports_for_fund(session, code, include_unreviewed=include_unreviewed):
        current = best.get(report.period_end)
        if current is None or _latest([current, report]) is report:
            best[report.period_end] = report
    return [best[period] for period in sorted(best, reverse=True)]


def build_fund_graph(
    session: Session,
    fund_code: str,
    as_of: date | None = None,
    *,
    include_unreviewed: bool = False,
) -> ExposureGraphInput:
    """Kök ve erişilen alt fonlar için doğru raporları seçip tek graf kur.

    Kökün inceleme sonrası başarılı raporu referans alınır: as_of verilmezse en yenisi, verilirse
    dönem sonu as_of'a en yakın olanı (bkz. _root). Her alt fonda bu tarihe en
    yakın etkin başarılı rapor seçilir; raporu olmayan fon grafta unresolved olarak kalır. Aynı
    fon için hiçbir zaman iki run birleştirilmez; böylece ağırlıklar yanlışlıkla ikiye katlanmaz.
    """
    code = fund_code.strip().upper()
    cache: dict[str, list[SelectedReport]] = {}

    def candidates(candidate_code: str) -> list[SelectedReport]:
        if candidate_code not in cache:
            cache[candidate_code] = _reports_for_fund(
                session, candidate_code, include_unreviewed=include_unreviewed
            )
        return cache[candidate_code]

    root_candidates = candidates(code)
    if not root_candidates:
        raise ExposureNotFoundError(f"{code} için başarılı extraction run bulunamadı")

    root = _root(root_candidates, as_of)
    selected = {code: root}
    requested = {code}
    queue = [code]
    while queue:
        source_code = queue.pop(0)
        child_codes = sorted(
            {
                holding.held_fund_code
                for holding in selected[source_code].holdings
                if holding.asset_type in FUND_LIKE and holding.held_fund_code
            }
        )
        for child_code in child_codes:
            requested.add(child_code)
            if child_code in selected:
                continue
            report = _closest(candidates(child_code), root.period_end)
            if report is None:
                continue
            selected[child_code] = report
            queue.append(child_code)

    holdings = [holding for report in selected.values() for holding in report.holdings]
    graph = build_graph(holdings)
    _add_fund_level_residuals(graph, selected)
    return ExposureGraphInput(
        graph=graph,
        reports=selected,
        requested_funds=frozenset(requested),
    )
