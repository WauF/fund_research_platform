"""Veritabanındaki doğrulanmış raporlardan üretim look-through grafı hazırlar."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

import networkx as nx
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from exposure.graph import build_graph
from schemas.holding import FUND_LIKE, Holding, Status
from storage import corrections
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
    holdings: tuple[Holding, ...]


@dataclass(frozen=True)
class ExposureGraphInput:
    """Motor grafı ile rapor seçimlerinin açıklanabilir özetini taşır."""

    graph: nx.DiGraph
    reports: dict[str, SelectedReport]
    requested_funds: frozenset[str]


def _reports_for_fund(session: Session, fund_code: str) -> list[SelectedReport]:
    """Fonun inceleme sonrası başarılı run'larını etkin satırlarıyla getir."""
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

    reports = []
    for run in session.scalars(query).unique():
        if corrections.effective_status(run) is not Status.OK:
            continue
        view = corrections.effective_run(run)
        holdings = tuple(row for row in view.holdings if row.fund_code == fund_code)
        if not holdings:
            continue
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
                holdings=holdings,
            )
        )
    return reports


def _latest(reports: list[SelectedReport]) -> SelectedReport:
    """Kök fon için en yeni dönemi, aynı dönemde en yeni run'ı seç."""
    return max(
        reports,
        key=lambda report: (report.period_end, report.created_at, str(report.run_id)),
    )


def _closest(reports: list[SelectedReport], reference_date: date) -> SelectedReport:
    """Alt fon için kök referans tarihine en yakın raporu deterministik seç."""
    return min(
        reports,
        key=lambda report: (
            abs((report.period_end - reference_date).days),
            -report.period_end.toordinal(),
            -report.created_at.timestamp(),
            str(report.run_id),
        ),
    )


def build_fund_graph(session: Session, fund_code: str) -> ExposureGraphInput:
    """Kök ve erişilen alt fonlar için doğru raporları seçip tek graf kur.

    Kökün inceleme sonrası en yeni başarılı raporu referans alınır. Her alt fonda bu tarihe en
    yakın etkin başarılı rapor seçilir; raporu olmayan fon grafta unresolved olarak kalır. Aynı
    fon için hiçbir zaman iki run birleştirilmez; böylece ağırlıklar yanlışlıkla ikiye katlanmaz.
    """
    code = fund_code.strip().upper()
    cache: dict[str, list[SelectedReport]] = {}

    def candidates(candidate_code: str) -> list[SelectedReport]:
        if candidate_code not in cache:
            cache[candidate_code] = _reports_for_fund(session, candidate_code)
        return cache[candidate_code]

    root_candidates = candidates(code)
    if not root_candidates:
        raise ExposureNotFoundError(f"{code} için başarılı extraction run bulunamadı")

    root = _latest(root_candidates)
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
            child_reports = candidates(child_code)
            if not child_reports:
                continue
            selected[child_code] = _closest(child_reports, root.period_end)
            queue.append(child_code)

    holdings = [holding for report in selected.values() for holding in report.holdings]
    return ExposureGraphInput(
        graph=build_graph(holdings),
        reports=selected,
        requested_funds=frozenset(requested),
    )
