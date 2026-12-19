"""Repository functions for document_sources: where a document was published (decision 0015)."""

from collections.abc import Collection
from datetime import date

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from storage.models import DocumentSource, ExtractionRun, HoldingRow, Revision

# Older than this, the "closest" report says nothing about the reference date (decision 0015): a
# monthly report can be a month from a weekly root, and comes out early in the next month.
MAX_GAP_DAYS = 45


def get_source(session: Session, disclosure_index: int) -> DocumentSource | None:
    """The stored file of a KAP disclosure, if it was fetched before."""
    query = select(DocumentSource).where(DocumentSource.disclosure_index == disclosure_index)
    return session.scalars(query).one_or_none()


def document_of_file(session: Session, file_id: str) -> int | None:
    """The document that holds a KAP file, whichever disclosure it was fetched for."""
    query = select(DocumentSource.document_id).where(DocumentSource.file_id == file_id).limit(1)
    return session.scalar(query)


def add_source(session: Session, source: DocumentSource) -> DocumentSource:
    """Save a source, or return the row of that disclosure if there is one already."""
    if existing := get_source(session, source.disclosure_index):
        return existing
    session.add(source)
    try:
        session.commit()
    except IntegrityError:  # another process saved it in between
        session.rollback()
        existing = get_source(session, source.disclosure_index)
        if existing is None:
            raise
        return existing
    return source


def mark_superseded(session: Session, disclosure_indexes: Collection[int]) -> None:
    """KAP lists a correction for these disclosures: results must stop using them."""
    if not disclosure_indexes:
        return
    session.execute(
        update(DocumentSource)
        .where(DocumentSource.disclosure_index.in_(disclosure_indexes))
        .values(revision=Revision.SUPERSEDED)
    )
    session.commit()


def fund_sources(session: Session, fund_code: str) -> dict[int, list[DocumentSource]]:
    """Document id -> where it was published as a report of this fund.

    Only this fund's own disclosures count: if another fund attached the same PDF by mistake, that
    must not keep a report alive that KAP has since corrected.
    """
    found: dict[int, list[DocumentSource]] = {}
    for source in session.scalars(
        select(DocumentSource)
        .where(DocumentSource.fund_code == fund_code)
        .order_by(DocumentSource.published_at)
    ):
        found.setdefault(source.document_id, []).append(source)
    return found


def unsourced_periods(session: Session, fund_code: str) -> list[tuple[date, date]]:
    """Periods of this fund's reports that were loaded without saying where KAP published them."""
    sourced = select(DocumentSource.document_id).where(DocumentSource.fund_code == fund_code)
    query = (
        select(HoldingRow.period_start, HoldingRow.period_end)
        .join(ExtractionRun, HoldingRow.extraction_run_id == ExtractionRun.id)
        .where(HoldingRow.fund_code == fund_code, ExtractionRun.document_id.not_in(sourced))
        .distinct()
    )
    return [(start, end) for start, end in session.execute(query)]


def standing(published: list[DocumentSource]) -> DocumentSource | None:
    """The newest publication KAP has not corrected since, or None if all of them were."""
    valid = [s for s in published if s.revision is not Revision.SUPERSEDED]
    return max(valid, key=lambda s: s.published_at, default=None)
