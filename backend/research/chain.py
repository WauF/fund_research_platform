"""The whole chain for one fund: KAP -> PDF -> text -> extraction -> validation -> sub-funds.

research_fund(root) picks the root's report, makes sure it is stored and extracted, reads its
sub-funds from the result and goes on with them, heaviest first, down to the look-through cut-off
(decision 0002) and at the root's reference date (decision 0004).

- Re-running adds nothing: a known KAP file is not downloaded again, and a document that has a run
  is not extracted again. So a run that stopped half way is resumed by starting it again.
- One fund's problem never stops the others; it becomes that fund's outcome (unexpected errors are
  also logged with their traceback). Only KAP refusing us ends fetching.
- Reports that need review are followed too: their sub-funds are fetched now, so the tree opens as
  soon as a reviewer resolves them. Exposure itself still uses only reviewed runs (decision 0008).

Extractors, in order: the rule-based baseline; a recorded LLM reply for exactly this PDF; the live
LLM, if one is configured. The LLM only copies table rows. Which report to use, what to fetch next
and whether a result is good are decided by code.
"""

from __future__ import annotations

import heapq
import io
import json
import logging
import re
import subprocess
import tempfile
import unicodedata
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.documents import hash_pdf
from exposure.service import closest_report
from extraction.baseline import (
    ReportMeta,
    UnsupportedTemplate,
    check_template,
    title_fund_code,
)
from extraction.ingest import ImpossibleWeight, ingest_baseline, ingest_llm
from extraction.llm import LLMClient, LLMExtraction, extract_with_llm
from extraction.llm_client import RecordedClient, StaleRecording
from extraction.ocr import ocr_path, write_ocr
from extraction.pdf_text import document_text, extract_pages, is_scanned
from extraction.validation import Issue
from research.kap import (
    MAX_PDF_BYTES,
    Attachment,
    KapClient,
    KapError,
    KapRefused,
    KapReport,
    choose_report,
)
from schemas.holding import FUND_LIKE, Holding, Status
from storage import corrections, sources
from storage.documents import add_document, get_by_sha256, get_document
from storage.extractions import list_runs
from storage.models import Document, DocumentSource, ExtractionRun, Revision
from storage.objects import MissingObject, ObjectStore

LOGGER = logging.getLogger(__name__)
CUTOFF = 0.0005  # decision 0002, the same default as GET /funds/{code}/exposure
MAX_FUNDS = 80  # a guard, not a target: IRF's tree has 35 funds above the cut-off


class Outcome(StrEnum):
    OK = "ok"  # extracted, every check passed (or reviewed)
    NEEDS_REVIEW = "needs_review"
    NEEDS_LLM = "needs_llm"  # not the standard template, and no LLM is configured
    NEEDS_OCR = "needs_ocr"  # scanned, and Tesseract is not installed here
    NO_REPORT = "no_report"  # KAP has no usable portfolio report for this fund
    FAILED = "failed"  # see detail; running again retries it
    NOT_FETCHED = "not_fetched"  # KAP refused us before this fund's turn


@dataclass
class Step:
    """What happened to one fund of the tree."""

    fund_code: str
    weight: float  # share of the root on its largest single path, what the cut-off applies to
    outcome: Outcome
    detail: str = ""
    report: KapReport | None = None
    document_id: int | None = None
    run_id: str | None = None
    new: bool = False  # a run was made now (False: it was already there)


@dataclass(frozen=True)
class KnownFile:
    """A KAP file we know from data/corpus.csv; path is None when the PDF isn't here."""

    sha256: str
    path: Path | None = None


@dataclass
class Research:
    root: str
    reference_date: date | None = None
    steps: list[Step] = field(default_factory=list)
    below_cutoff: dict[str, float] = field(default_factory=dict)
    refused: str | None = None
    requests: int = 0


# Called before each stage of a fund: (fund_code, "listing" | "downloading" | "extracting").
Progress = Callable[[str, str], None]


def research_fund(
    session: Session,
    store: ObjectStore,
    kap: KapClient,
    root: str,
    *,
    as_of: date | None = None,
    cutoff: float = CUTOFF,
    max_funds: int = MAX_FUNDS,
    llm: LLMClient | None = None,
    recordings: Iterable[dict] = (),
    known_files: Mapping[str, KnownFile] | None = None,
    progress: Progress = lambda fund_code, stage: None,
    llm_log: Path | None = None,
    on_step: Callable[[Step], None] = lambda step: None,
) -> Research:
    """Fetch and extract `root` and every sub-fund that matters. See the module docstring.

    as_of: use the root report whose period ends closest to this date (default: the newest).
    known_files: KAP file id -> a PDF we already have, used instead of a download. The caller
    vouches that path has that content (scripts.research_fund checks the SHA-256).
    llm_log: a file that gets one JSON line per report sent to the live LLM, failures too: model,
    requests, seconds, tokens, rows and errors.
    on_step: called with each fund's step as soon as it is done, heaviest fund first, so a screen
    can fill the tree in while the research runs (#89).
    """
    root = root.strip().upper()
    result = Research(root)
    ctx = _Context(
        session,
        store,
        kap,
        llm,
        {r["pdf_sha256"]: r for r in recordings},
        dict(known_files or {}),
        progress,
        llm_log,
    )
    # Heaviest first, so that max_funds (or a refusal) costs the least exposure. Look-through cuts
    # each path on its own, so a fund's weight is its largest path, not the sum. With the heaviest
    # popped first, a fund already done can't turn out to have a larger one.
    weights: dict[str, float] = {root: 1.0}
    queue: list[tuple[float, str]] = [(-1.0, root)]
    done: set[str] = set()
    reference = as_of
    while queue and len(done) < max_funds:
        _, code = heapq.heappop(queue)
        if code in done:
            continue  # queued again when a larger path was found
        done.add(code)
        if result.refused:
            result.steps.append(Step(code, weights[code], Outcome.NOT_FETCHED, result.refused))
            on_step(result.steps[-1])
            continue
        step, shares = _research_one(ctx, code, weights[code], reference)
        if code != root and step.outcome not in (Outcome.OK, Outcome.NOT_FETCHED):
            # Until this report is there and reviewed, exposure opens the fund's closest other one:
            # its sub-funds matter too. (Not for the root: another root report would also mean
            # another reference date, and is researched with as_of.)
            for child, share in _fallback_shares(ctx.session, code, reference).items():
                shares[child] = max(share, shares.get(child, 0.0))
        result.steps.append(step)
        on_step(step)
        if step.outcome is Outcome.NOT_FETCHED:
            result.refused = step.detail
        if code == root:
            if not step.run_id or step.report is None:
                break
            reference = result.reference_date = step.report.period_end
        for child, share in shares.items():
            path = weights[code] * share
            if child in done or path <= weights.get(child, 0.0):
                continue
            weights[child] = path
            if path >= cutoff:
                heapq.heappush(queue, (-path, child))
    left = {code for _, code in queue} - done
    result.steps += [
        Step(code, weights[code], Outcome.NOT_FETCHED, f"over the limit of {max_funds} funds")
        for code in sorted(left, key=lambda c: -weights[c])
    ]
    result.below_cutoff = {c: w for c, w in weights.items() if c not in done | left}
    result.requests = kap.requests
    return result


@dataclass
class _Context:
    session: Session
    store: ObjectStore
    kap: KapClient
    llm: LLMClient | None
    recordings: dict[str, dict]
    known_files: dict[str, KnownFile]
    progress: Progress
    llm_log: Path | None


def _sub_funds(holdings: Iterable[Holding]) -> dict[str, float]:
    """Held fund -> the size of its net share of the holding fund.

    Lots are netted, and a net short position counts by its size, as in look-through.
    """
    shares: dict[str, float] = {}
    for h in holdings:
        if h.asset_type in FUND_LIKE and h.held_fund_code:
            shares[h.held_fund_code] = shares.get(h.held_fund_code, 0.0) + float(h.weight)
    return {code: abs(share) for code, share in shares.items()}


def _fallback_shares(session: Session, code: str, reference: date) -> dict[str, float]:
    try:
        used = closest_report(session, code, reference)
        return _sub_funds(used.holdings) if used else {}
    except Exception:  # an unreadable stored run: exposure can't use it either
        session.rollback()
        LOGGER.exception("no fallback report for %s", code)
        return {}


@contextmanager
def research_lock(engine: Engine) -> Iterator[bool]:
    """Only one research at a time, across processes: yields False if another one is running.

    Two at once would ask KAP twice as fast as promised and extract the same document twice. The
    lock belongs to its own connection, so a crash releases it. (SQLite, in tests: no lock.)
    """
    with engine.connect() as connection:
        if connection.dialect.name != "postgresql":
            yield True
            return
        key = {"key": 20261216}
        held = bool(connection.scalar(text("SELECT pg_try_advisory_lock(:key)"), key))
        try:
            yield held
        finally:
            if held:  # closing would only return the connection to the pool, still locked
                connection.scalar(text("SELECT pg_advisory_unlock(:key)"), key)


def _research_one(
    ctx: _Context, code: str, weight: float, reference: date | None
) -> tuple[Step, dict[str, float]]:
    """What happened to the fund, and the shares of its sub-funds to go on with."""
    step = Step(code, weight, Outcome.FAILED)
    try:
        ctx.progress(code, "listing")
        reports = ctx.kap.reports(code)
        _retire(ctx, code, [r for r in reports if r.revision is Revision.SUPERSEDED])
        step.report = report = choose_report(reports, reference)
        if report is None:
            near = f" near {reference}" if reports and reference else ""
            step.outcome, step.detail = Outcome.NO_REPORT, f"no usable portfolio report{near}"
            return step, {}
        document, note = _document(ctx, report)
        step.document_id = document.id
        run = _run_of(ctx.session, document.id, code)
        if run is None:
            ctx.progress(code, "extracting")
            run, outcome, step.detail = _extract(ctx, document, report)
            if run is None:
                step.outcome = outcome
                return step, {}
            step.new = True
        view = corrections.effective_run(run)
        status = corrections.effective_status(run)
        shares = _sub_funds(view.holdings)
    except KapRefused as exc:
        step.outcome, step.detail = Outcome.NOT_FETCHED, str(exc)
        return step, {}
    except KapError as exc:
        step.detail = str(exc)
        return step, {}
    except MissingObject as exc:
        step.detail = f"{exc} is missing from object storage"
        return step, {}
    except Exception as exc:  # storage, database, a report that breaks an extractor
        ctx.session.rollback()
        LOGGER.exception("research of %s failed", code)
        step.outcome, step.run_id = Outcome.FAILED, None
        step.detail = f"{type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else ''}"
        return step, {}
    step.run_id, step.outcome = str(run.id), Outcome(status.value)
    codes = sorted({i["code"] for i in view.open_issues})
    notes = codes if step.outcome is Outcome.NEEDS_REVIEW else []
    step.detail = ", ".join([*notes, *([note] if note else [])])
    return step, shares


def _run_of(session: Session, document_id: int, code: str) -> ExtractionRun | None:
    """The fund's run of this document that exposure will use, else its newest one.

    Runs saved for another fund don't count: if its disclosure once had this PDF attached by
    mistake, the real owner must still be extracted.
    """
    runs = [
        run
        for run in list_runs(session, document_id)  # newest first
        if any(row.fund_code == code for row in run.holdings)
    ]
    ok = (run for run in runs if corrections.effective_status(run) is Status.OK)
    return next(ok, runs[0] if runs else None)


def _retire(ctx: _Context, code: str, superseded: list[KapReport]) -> None:
    """KAP has corrected (or blocked) these reports: results must stop using them.

    A report loaded from the corpus has no source row yet. If one of the files KAP has corrected is
    in the corpus, its row is added now, already superseded, so the old document can't go on being
    used. Not being able to check is this fund's failure, not something to pass over.
    """
    sources.mark_superseded(ctx.session, [r.disclosure_index for r in superseded])
    if not ctx.known_files or not superseded:
        return
    unsourced = sources.unsourced_periods(ctx.session, code)
    for report in superseded:
        if sources.get_source(ctx.session, report.disclosure_index):
            continue
        # Only a report that could be one of those documents is worth a request, on every run.
        # Its period alone doesn't say: AP7's corrected disclosure carried the PDF of the week
        # before. Each is used up to MAX_GAP_DAYS from a reference date, on either side of it; twice
        # that apart, no date uses both.
        slack = timedelta(days=2 * sources.MAX_GAP_DAYS)
        first, last = report.period_start - slack, report.period_end + slack
        if not any(start <= last and end >= first for start, end in unsourced):
            continue
        for attachment in ctx.kap.attachments(report):
            known = ctx.known_files.get(attachment.file_id)
            if known and (document := get_by_sha256(ctx.session, known.sha256)):
                sources.add_source(ctx.session, _source(document.id, attachment, report))
                break


def _associate(
    ctx: _Context, document: Document, attachment: Attachment, report: KapReport
) -> None:
    """Record that this disclosure published the document, unless it can't be true.

    KAP once had last week's PDF attached to this week's disclosure (AP7). If the same file was
    already listed as this fund's report of another period (corrected since or not), one of the two
    is wrong, and using it here would silently move its holdings to a new date.
    """
    published = sources.fund_sources(ctx.session, report.fund_code).get(document.id, [])
    periods = [(s.period_start, s.period_end) for s in published]
    if not periods and (run := _run_of(ctx.session, document.id, report.fund_code)):
        periods = [(run.holdings[0].period_start, run.holdings[0].period_end)]
    for start, end in periods:
        if end < report.period_start or start > report.period_end:
            raise KapError(f"{report.url} has the same PDF as the report of {start}..{end}")
    sources.add_source(ctx.session, _source(document.id, attachment, report))


def _source(document_id: int, attachment: Attachment, report: KapReport) -> DocumentSource:
    return DocumentSource(
        document_id=document_id,
        fund_code=report.fund_code,
        file_id=attachment.file_id,
        url=attachment.url,
        disclosure_index=report.disclosure_index,
        period_start=report.period_start,
        period_end=report.period_end,
        report_kind=report.report_kind,
        revision=report.revision,
        published_at=report.published_at,
    )


def _document(ctx: _Context, report: KapReport) -> tuple[Document, str]:
    """The stored document of a report; downloaded, checked and registered if it is new."""
    if source := sources.get_source(ctx.session, report.disclosure_index):
        return get_document(ctx.session, source.document_id), ""
    attachment = ctx.kap.attachment(report)
    note = f"also attached, not read: {', '.join(attachment.ignored)}" if attachment.ignored else ""
    if document_id := sources.document_of_file(ctx.session, attachment.file_id):
        document = get_document(ctx.session, document_id)
        _associate(ctx, document, attachment, report)
        return document, note
    known = ctx.known_files.get(attachment.file_id)
    if known and known.path:
        body = known.path.read_bytes()
    else:
        ctx.progress(report.fund_code, "downloading")
        body = ctx.kap.download(attachment)
    try:  # the same check as an upload: a whole PDF, plain or in KAP's wrapper (decision 0011)
        sha256, size = hash_pdf(io.BytesIO(body), MAX_PDF_BYTES)
    except HTTPException as exc:
        raise KapError(f"{attachment.url}: {exc.detail}") from None
    key = f"pdfs/{sha256}.pdf"
    ctx.store.put(key, io.BytesIO(body), "application/pdf")  # upload first, as POST /documents
    document, _ = add_document(
        ctx.session,
        sha256=sha256,
        original_filename=attachment.file_name[:255],
        size_bytes=size,
        storage_key=key,
    )
    _associate(ctx, document, attachment, report)
    return document, note


def _extract(
    ctx: _Context, document: Document, report: KapReport
) -> tuple[ExtractionRun | None, Outcome, str]:
    """Baseline, then a recording, then the live LLM. No run when none of them can read it."""
    meta = ReportMeta(report.fund_code, report.period_start, report.period_end, report.report_kind)
    with tempfile.TemporaryDirectory() as tmp:
        pdf = Path(tmp) / f"{document.sha256}.pdf"
        body, _ = ctx.store.open(document.storage_key)
        pdf.write_bytes(body.read())
        try:
            scanned = is_scanned(extract_pages(pdf))
        except Exception as exc:  # pdfplumber raises many types on a damaged file
            return None, Outcome.FAILED, f"the PDF can't be read: {type(exc).__name__}: {exc}"
        if scanned:
            try:
                _ensure_ocr(ctx, pdf, document.sha256)
            except FileNotFoundError as exc:  # tesseract or pdftoppm
                return None, Outcome.NEEDS_OCR, f"scanned PDF, and {exc.filename} is not installed"
            except subprocess.CalledProcessError as exc:
                reason = f"OCR failed: {exc.cmd[0]} exited with {exc.returncode}"
                return None, Outcome.FAILED, reason
        pages, text_source = document_text(pdf)

    try:
        known_funds = ctx.kap.known_codes()
    except KapError:  # without the list this one check is skipped, the extraction isn't
        known_funds = None
    save = dict(document_id=document.id, text_source=text_source, known_funds=known_funds)
    try:
        # Checked on its own: most headers print the code, few print dates (detect_meta needs both).
        title = title_fund_code(pages)
        if title and title != report.fund_code:
            raise KapError(f"{report.url} has the report of {title} attached")
        issues = _period_issues(pages, report)
        if title is None:  # a title without a code in front: look further down
            issues += _identity_issues(pages, report)
        run = ingest_baseline(ctx.session, pages=pages, meta=meta, extra_issues=issues, **save)
        return run, Outcome.OK, ""
    except ImpossibleWeight as exc:  # the standard template, so an LLM would read the same
        return None, Outcome.FAILED, str(exc)
    except UnsupportedTemplate as exc:
        reason = str(exc)

    # A recording is replayed only for the text it answered: if the prompt, the schema or today's
    # page text differ from it, RecordedClient refuses and the live LLM gets today's text.
    clients: list[LLMClient] = []
    recording = ctx.recordings.get(document.sha256)
    if recording and recording["fund_code"] == report.fund_code:
        clients.append(RecordedClient(recording))
    if ctx.llm:
        clients.append(ctx.llm)
    for client in clients:
        try:
            extraction = extract_with_llm(pages, meta, client)
        except StaleRecording:
            continue
        except (OSError, ValueError, KeyError, IndexError) as exc:
            error = f"{type(exc).__name__}: {exc}"
            if client is ctx.llm:
                _log_llm(ctx, report, document, {"failed": error, **_used(ctx.llm)})
            return None, Outcome.FAILED, f"LLM call failed: {error}"
        if client is ctx.llm:
            _log_llm(ctx, report, document, _llm_result(extraction))
        if not extraction.holdings:
            # Nothing usable came back. Saving it would stop the next run from trying again.
            why = extraction.errors[0] if extraction.errors else "no rows"
            return None, Outcome.FAILED, f"LLM output not usable: {why[:200]}"
        issues = [*_identity_issues(pages, report), *_period_issues(pages, report)]
        try:
            run = ingest_llm(
                ctx.session, extraction=extraction, pages=pages, extra_issues=issues, **save
            )
        except ImpossibleWeight as exc:
            return None, Outcome.FAILED, str(exc)
        return run, Outcome.OK, ""
    return None, Outcome.NEEDS_LLM, reason


def _used(llm: LLMClient) -> dict:
    """What the last report cost so far; a failed one costs too."""
    usage = getattr(llm, "usage", None)
    return usage.as_dict() if usage else {}


def _llm_result(extraction: LLMExtraction) -> dict:
    return {
        "prompt_version": extraction.prompt_version,
        "rows": len(extraction.holdings),
        "errors": extraction.errors,
        **(extraction.usage.as_dict() if extraction.usage else {}),
    }


def _log_llm(ctx: _Context, report: KapReport, document: Document, result: dict) -> None:
    if ctx.llm_log is None or ctx.llm is None:
        return
    entry = {
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "fund_code": report.fund_code,
        "pdf_sha256": document.sha256,
        "model": ctx.llm.model,
        **result,
    }
    with open(ctx.llm_log, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _identity_issues(pages: list[str], report: KapReport) -> list[Issue]:
    """Other templates have no fixed title: look for the fund's code or its KAP name at the top.

    Only at the top: further down, the report names the funds it holds (SUA holds SUB).
    """
    text = _head(pages)
    if re.search(rf"(?<![A-Z0-9]){re.escape(report.fund_code)}(?![A-Z0-9])", text):
        return []
    if (name := _letters(report.fund_name)) and name in _letters(text):
        return []
    message = f"neither {report.fund_code} nor {report.fund_name or 'its name'} is in the PDF"
    return [Issue("fund_not_named", message)]


_ORDINALS = (
    *("birinci", "ikinci", "ucuncu", "dorduncu", "besinci"),
    *("altinci", "yedinci", "sekizinci", "dokuzuncu", "onuncu"),
)


def _fold(text: str) -> str:
    """Lower case without accents, i and ı alike: "EYLÜL" and "Eylül" both become "eylul"."""
    folded = unicodedata.normalize("NFKD", text.replace("ı", "i").replace("İ", "i")).casefold()
    return "".join(c for c in folded if not unicodedata.combining(c))


def _letters(text: str) -> str:
    """Only letters and digits, without case, accents or the i/ı difference (PDF fonts mix them).

    Brackets are left out: KAP and the report disagree on notes like "(TL)" in a fund's name.
    Ordinals become digits: KAP's "ÜÇÜNCÜ PARA PİYASASI" is "3.PARA PİYASASI" in Garanti's PDF.
    """
    letters = "".join(c for c in _fold(re.sub(r"\([^()]*\)", "", text)) if c.isalnum())
    for number, word in enumerate(_ORDINALS, 1):
        letters = letters.replace(word, str(number))
    return letters


_DAY = r"(\d{2})[./](\d{2})[./](\d{4})"
_RANGE = re.compile(rf"{_DAY}\s*(?:-|–|ve)\s*{_DAY}")
_MONTHS = [
    "ocak",
    "subat",
    "mart",
    "nisan",
    "mayis",
    "haziran",
    "temmuz",
    "agustos",
    "eylul",
    "ekim",
    "kasim",
    "aralik",
]
_MONTH = re.compile(rf"\b({'|'.join(_MONTHS)})\W*(\d{{4}})\b")


def _head(pages: list[str]) -> str:
    """The first lines of the page that starts the report: who it is about, and for when."""
    try:
        lines = check_template(pages)  # TPF's pages are out of order
    except UnsupportedTemplate:
        lines = next(page for page in pages if page.strip()).splitlines()
    return "\n".join([line for line in lines if line.strip()][:8])


def _period_issues(pages: list[str], report: KapReport) -> list[Issue]:
    """Does the PDF's top name a period that can't be the one KAP lists it for?

    It prints a date range or a month ("Eylül-2026", on weekly reports too). 37 of the 38 primary
    corpus reports print one of them, all of them in line with KAP's period.
    """
    head = _head(pages)
    try:
        if found := _RANGE.search(head):
            d1, m1, y1, d2, m2, y2 = map(int, found.groups())
            start, end = date(y1, m1, d1), date(y2, m2, d2)
        elif found := _MONTH.search(_fold(head)):
            year, month = int(found[2]), _MONTHS.index(found[1]) + 1
            start = date(year, month, 1)
            end = (start + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        else:
            return []
    except ValueError:  # a misprinted (or misread) date says nothing
        return []
    if end >= report.period_start and start <= report.period_end:
        return []
    message = f"the PDF is for {start}..{end}, KAP lists {report.period_start}..{report.period_end}"
    return [Issue("wrong_period", message)]


def _ensure_ocr(ctx: _Context, pdf: Path, sha256: str) -> None:
    """Put the document's OCR text next to the PDF: stored, from the repo's corpus, or made now.

    OCR text is the document's text from then on, so it is kept in object storage with the PDF.
    """
    target = ocr_path(pdf)
    key = f"ocr/{sha256}.json"
    try:
        body, _ = ctx.store.open(key)
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(body.read())
        return
    except MissingObject:
        pass
    for known in ctx.known_files.values():
        if known.path is None or known.sha256 != sha256:
            continue
        stored = ocr_path(known.path)
        if stored.is_file() and json.loads(stored.read_text("utf-8"))["pdf_sha256"] == sha256:
            target.parent.mkdir(exist_ok=True)
            target.write_bytes(stored.read_bytes())
            break
    else:
        write_ocr(pdf)
    ctx.store.put(key, io.BytesIO(target.read_bytes()), "application/json")
