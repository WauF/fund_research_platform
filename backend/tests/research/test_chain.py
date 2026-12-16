"""research.chain on real corpus PDFs, a real database and bucket, and a fake KAP."""

import csv
import hashlib
import json
import subprocess
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from exposure.service import ExposureNotFoundError, build_fund_graph
from extraction import ingest
from extraction.baseline import ReportMeta
from extraction.ingest import ingest_baseline
from extraction.pdf_text import document_text, extract_pages
from extraction.validation import Issue
from research import chain
from research.chain import KnownFile, Outcome, research_fund
from research.kap import ISTANBUL, Attachment, KapError, KapRefused, KapReport, declared_period
from schemas.holding import AssetType, Holding, ReportKind, Status, WeightBasis
from scripts.ingest_corpus import ROOT, ingest_corpus, read_corpus, read_recordings
from scripts.research_fund import corpus_files
from storage import corrections
from storage.documents import add_document
from storage.extractions import save_extraction_run
from storage.models import Document, DocumentSource, ExtractionRun, Revision
from storage.objects import ObjectStore
from tests.conftest import BUCKET
from tests.extraction.test_parts import ModelThatReads

RAW = ROOT / "data" / "raw"
pytestmark = pytest.mark.skipif(not RAW.is_dir(), reason="data/raw/ is not in this checkout")

SEPTEMBER = (date(2026, 9, 1), date(2026, 9, 30), ReportKind.MONTHLY)
NAMES = {"GPZ": "GARANTİ PORTFÖY ÜÇÜNCÜ PARA PİYASASI FONU"}  # as KAP lists it
LAST_WEEK = (date(2026, 9, 28), date(2026, 10, 2), ReportKind.WEEKLY)


class FakeKap:
    """KAP with the given funds; every other fund exists but has no report."""

    def __init__(self) -> None:
        self.listing: dict[str, list[KapReport]] = {}
        self.files: dict[int, bytes] = {}
        self.downloads: list[int] = []
        self.asked: list[int] = []  # whose attachments were listed
        self.errors: dict[str, KapError] = {}
        self.requests = 0
        self.codes: frozenset[str] | None = None  # None: the list can't be read

    def add(self, code, body: bytes, period=SEPTEMBER, revision=Revision.ORIGINAL) -> int:
        index = 100 + len(self.files)
        published = datetime(2026, 10, 7, 12, index - 100, tzinfo=ISTANBUL)
        report = KapReport(code, index, published, *period, revision, NAMES.get(code, ""))
        self.listing.setdefault(code, []).append(report)
        self.files[index] = body
        return index

    def known_codes(self) -> frozenset[str]:
        if self.codes is None:
            raise KapError("no fund list")
        return self.codes

    def reports(self, code: str) -> list[KapReport]:
        self.requests += 1
        if code in self.errors:
            raise self.errors[code]
        return self.listing.get(code, [])

    def attachments(self, report: KapReport) -> list[Attachment]:
        self.asked.append(report.disclosure_index)
        return [Attachment(f"file{report.disclosure_index}", f"{report.fund_code}.pdf")]

    def attachment(self, report: KapReport) -> Attachment:
        return self.attachments(report)[0]

    def download(self, attachment: Attachment) -> bytes:
        index = int(attachment.file_id.removeprefix("file"))
        self.downloads.append(index)
        return self.files[index]


def known(file_id: str, path: Path) -> dict[str, KnownFile]:
    return {file_id: KnownFile(hashlib.sha256(path.read_bytes()).hexdigest(), path)}


def pdf(code: str) -> bytes:
    return (RAW / code / f"{code}_2026-09.pdf").read_bytes()


@pytest.fixture
def kap() -> FakeKap:
    fake = FakeKap()
    fake.add("IRF", pdf("IRF"), LAST_WEEK)
    return fake


@pytest.fixture
def session(session_factory):
    with session_factory() as session:
        yield session


@pytest.fixture
def store(s3) -> ObjectStore:
    return ObjectStore(s3, BUCKET)


def outcomes(result) -> dict[str, Outcome]:
    return {s.fund_code: s.outcome for s in result.steps}


def count(session, model) -> int:
    return session.scalar(select(func.count()).select_from(model))


def test_from_a_fund_code_to_a_look_through_graph(session, store, kap) -> None:
    kap.add("ICH", pdf("ICH"), LAST_WEEK)
    result = research_fund(session, store, kap, "irf", max_funds=200)

    got = outcomes(result)
    assert got["IRF"] is Outcome.OK and got["ICH"] is Outcome.OK
    assert got["BGP"] is Outcome.NO_REPORT
    assert result.reference_date == date(2026, 10, 2)
    # Sub-funds of ICH were reached too: the Pardus funds are only held through it.
    assert "AP7" in got or "AP7" in result.below_cutoff
    weights = [s.weight for s in result.steps]
    assert weights[0] == 1.0 and all(w >= chain.CUTOFF for w in weights)

    graph = build_fund_graph(session, "IRF")
    assert set(graph.reports) == {"IRF", "ICH"}

    source = session.scalars(select(DocumentSource).where(DocumentSource.fund_code == "IRF")).one()
    assert source.url == "https://kap.org.tr/tr/api/file/download/file100"
    assert source.period_end == date(2026, 10, 2) and source.revision is Revision.ORIGINAL
    run = session.scalars(select(ExtractionRun)).first()
    assert run.text_source == "pdfplumber"


def test_a_held_code_kap_does_not_know_sends_the_report_to_review(session, store, kap) -> None:
    kap.codes = frozenset({"IRF"})  # none of IRF's sub-funds
    research_fund(session, store, kap, "IRF")
    run = session.scalars(select(ExtractionRun)).first()
    assert {i["code"] for i in run.issues} == {"fund_code_unknown"}
    assert len(run.issues) == 20  # every sub-fund of IRF


def test_running_again_adds_nothing(session, store, kap) -> None:
    kap.add("ICH", pdf("ICH"), LAST_WEEK)
    first = research_fund(session, store, kap, "IRF")
    before = [count(session, m) for m in (Document, DocumentSource, ExtractionRun)]
    second = research_fund(session, store, kap, "IRF")

    assert [count(session, m) for m in (Document, DocumentSource, ExtractionRun)] == before
    assert len(kap.downloads) == len(set(kap.downloads)) == 2
    assert outcomes(first) == outcomes(second)
    assert [s.new for s in first.steps[:1]] == [True] and not any(s.new for s in second.steps)


def test_a_file_we_already_have_is_not_downloaded(session, store, kap) -> None:
    local = known("file100", RAW / "IRF" / "IRF_2026-09.pdf")
    result = research_fund(session, store, kap, "IRF", known_files=local)
    assert outcomes(result)["IRF"] is Outcome.OK
    assert kap.downloads == []


def test_one_funds_failure_does_not_stop_the_others(session, store, kap) -> None:
    kap.errors["BGP"] = KapError("KAP did not answer")
    kap.add("ZBJ", b"<html>not a pdf</html>")
    kap.add("ICH", pdf("ICH"), LAST_WEEK)
    result = research_fund(session, store, kap, "IRF")
    got = outcomes(result)
    assert (got["BGP"], got["ZBJ"], got["ICH"]) == (Outcome.FAILED, Outcome.FAILED, Outcome.OK)
    assert count(session, Document) == 2  # nothing is registered for the file that isn't a PDF

    # And it recovers: the next run retries exactly what failed.
    del kap.errors["BGP"]
    kap.add("BGP", pdf("BGP"))
    again = outcomes(research_fund(session, store, kap, "IRF"))
    assert again["BGP"] is Outcome.NEEDS_REVIEW  # row 263, KAP's own misprint


def test_a_refusal_stops_fetching_but_keeps_the_results(session, store, kap) -> None:
    kap.errors["BGP"] = KapRefused("KAP refused (HTTP 666)")  # IRF's heaviest sub-fund
    result = research_fund(session, store, kap, "IRF")
    assert kap.requests == 2  # IRF, BGP, then nothing more
    assert result.refused == "KAP refused (HTTP 666)"
    assert outcomes(result)["IRF"] is Outcome.OK
    assert {s.outcome for s in result.steps[1:]} == {Outcome.NOT_FETCHED}


def test_the_limit_leaves_the_lightest_funds_and_says_so(session, store, kap) -> None:
    result = research_fund(session, store, kap, "IRF", max_funds=3)
    fetched = [s for s in result.steps if s.outcome is not Outcome.NOT_FETCHED]
    left = [s for s in result.steps if s.outcome is Outcome.NOT_FETCHED]
    assert len(fetched) == 3 and left
    assert min(s.weight for s in fetched) >= max(s.weight for s in left)
    assert all("limit of 3" in s.detail for s in left)


def test_a_fund_without_reports_gives_no_reference_date(session, store) -> None:
    result = research_fund(session, store, FakeKap(), "IRF")
    assert outcomes(result) == {"IRF": Outcome.NO_REPORT}
    assert result.reference_date is None


# --- revised reports (decision 0015) -----------------------------------------------------------


def test_a_correction_replaces_the_report_and_keeps_it_readable(session, store, kap) -> None:
    first = kap.add("ICH", pdf("ICH"), LAST_WEEK)
    research_fund(session, store, kap, "IRF")
    old_run = build_fund_graph(session, "ICH").reports["ICH"].run_id

    # KAP now marks it corrected and lists the replacement (same report with a new file).
    old = kap.listing["ICH"][0]
    kap.listing["ICH"] = [
        KapReport(**{**old.__dict__, "revision": Revision.SUPERSEDED}),
    ]
    body = pdf("ICH")
    plain = body[body.index(b"%PDF-") :]  # without KAP's wrapper: same report, another file
    kap.add("ICH", plain, LAST_WEEK, Revision.CORRECTION)
    research_fund(session, store, kap, "IRF")

    used = build_fund_graph(session, "ICH").reports["ICH"]
    assert used.run_id != old_run
    old_source = session.scalars(
        select(DocumentSource).where(DocumentSource.disclosure_index == first)
    ).one()
    assert old_source.revision is Revision.SUPERSEDED
    kept = session.get(ExtractionRun, old_run)  # still there, with its rows and its PDF
    assert kept.document_id == old_source.document_id != used.document_id
    assert len(kept.holdings) == len(used.holdings)
    assert store.open(session.get(Document, kept.document_id).storage_key)


def test_a_superseded_report_alone_is_never_used(session, store, kap) -> None:
    kap.add("ICH", pdf("ICH"), LAST_WEEK)
    research_fund(session, store, kap, "IRF")
    old = kap.listing["ICH"][0]
    kap.listing["ICH"] = [KapReport(**{**old.__dict__, "revision": Revision.SUPERSEDED})]
    kap.add("ICH", b"broken", LAST_WEEK, Revision.CORRECTION)
    result = research_fund(session, store, kap, "IRF")
    assert outcomes(result)["ICH"] is Outcome.FAILED
    with pytest.raises(ExposureNotFoundError):
        build_fund_graph(session, "ICH")


# --- is it the right PDF? ----------------------------------------------------------------------


def test_another_funds_pdf_is_not_used(session, store, kap) -> None:
    kap.add("ICH", pdf("IRF"), LAST_WEEK)  # the IRF report attached to ICH's disclosure
    step = next(s for s in research_fund(session, store, kap, "IRF").steps if s.fund_code == "ICH")
    assert step.outcome is Outcome.FAILED
    assert "has the report of IRF attached" in step.detail


def test_a_pdf_of_another_period_needs_review(session, store, kap) -> None:
    august = (date(2026, 8, 1), date(2026, 8, 31), ReportKind.MONTHLY)
    kap.add("BBF", pdf("BBF"), august)  # its header says September
    result = research_fund(session, store, kap, "BBF")
    assert result.steps[0].outcome is Outcome.NEEDS_REVIEW
    assert "wrong_period" in result.steps[0].detail


@pytest.mark.parametrize("other", ["BBF", "IRF"])  # IRF's header has a code but no dates
def test_a_pdf_of_another_fund_not_stored_yet_is_refused(session, store, kap, other) -> None:
    kap.add("AC4", pdf(other))
    step = research_fund(session, store, kap, "AC4").steps[0]
    assert step.outcome is Outcome.FAILED
    assert f"has the report of {other} attached" in step.detail
    assert count(session, ExtractionRun) == 0


def test_a_recording_is_not_replayed_for_another_fund(session, store, kap) -> None:
    kap.add("AC4", pdf("GPZ"))
    step = research_fund(session, store, kap, "AC4", recordings=read_recordings()).steps[0]
    assert step.outcome is Outcome.NEEDS_LLM


def test_an_llm_run_whose_pdf_does_not_name_the_fund_needs_review(session, store, kap) -> None:
    kap.add("AC4", pdf("GPZ"))
    reply = next(r for r in read_recordings(["GPZ"]))["reply"]
    step = research_fund(session, store, kap, "AC4", llm=FakeLLM(reply)).steps[0]
    assert (step.outcome, step.detail) == (Outcome.NEEDS_REVIEW, "fund_not_named")


# --- reports the baseline can't read -----------------------------------------------------------


def test_other_templates_wait_for_an_llm(session, store, kap) -> None:
    kap.add("GPZ", pdf("GPZ"))
    step = research_fund(session, store, kap, "GPZ").steps[0]
    assert step.outcome is Outcome.NEEDS_LLM
    assert count(session, ExtractionRun) == 0


def test_a_recorded_reply_for_this_pdf_is_used(session, store, kap) -> None:
    kap.add("GPZ", pdf("GPZ"))
    step = research_fund(session, store, kap, "GPZ", recordings=read_recordings()).steps[0]
    assert step.outcome is Outcome.OK and step.new
    assert session.scalars(select(ExtractionRun)).one().model == "manual/claude-opus-5-5"


class FakeLLM:
    model = "fake-qwen"

    def __init__(self, reply) -> None:
        self.reply, self.calls = reply, 0

    def complete_json(self, system, user, schema) -> str:
        self.calls += 1
        self.seen = user
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def test_the_live_llm_is_asked_only_when_nothing_else_works(session, store, kap) -> None:
    kap.add("GPZ", pdf("GPZ"))
    reply = next(r for r in read_recordings(["GPZ"]))["reply"]
    llm = FakeLLM(reply)
    research_fund(session, store, kap, "IRF", max_funds=1, llm=llm)
    assert llm.calls == 0  # IRF is standard
    step = research_fund(session, store, kap, "GPZ", llm=llm).steps[0]
    assert (llm.calls, step.outcome) == (1, Outcome.OK)
    assert session.get(ExtractionRun, step_run(step)).raw_output == reply


def step_run(step):
    return UUID(step.run_id)


@pytest.mark.parametrize("reply", [TimeoutError("slow"), "not json", '{"rows": []}'])
def test_a_useless_llm_answer_is_retried_next_time(session, store, kap, reply) -> None:
    kap.add("GPZ", pdf("GPZ"))
    step = research_fund(session, store, kap, "GPZ", llm=FakeLLM(reply)).steps[0]
    assert step.outcome is Outcome.FAILED and "LLM" in step.detail
    assert count(session, ExtractionRun) == 0
    good = FakeLLM(next(r for r in read_recordings(["GPZ"]))["reply"])
    assert research_fund(session, store, kap, "GPZ", llm=good).steps[0].outcome is Outcome.OK


def test_scanned_report_uses_the_stored_ocr_text_once(session, store, kap, monkeypatch) -> None:
    monkeypatch.setattr(chain, "write_ocr", lambda pdf: pytest.fail("OCR ran again"))
    index = kap.add("NJR", pdf("NJR"))
    local = known(f"file{index}", RAW / "NJR" / "NJR_2026-09.pdf")
    step = research_fund(
        session, store, kap, "NJR", recordings=read_recordings(), known_files=local
    ).steps[0]
    assert step.outcome is Outcome.NEEDS_REVIEW
    run = session.scalars(select(ExtractionRun)).one()
    assert run.text_source.startswith("ocr: tesseract")
    sha256 = session.get(Document, run.document_id).sha256
    stored = json.loads(store.open(f"ocr/{sha256}.json")[0].read())
    assert stored["pdf_sha256"] == sha256


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (FileNotFoundError(2, "No such file", "tesseract"), Outcome.NEEDS_OCR),
        (subprocess.CalledProcessError(1, ["pdftoppm"]), Outcome.FAILED),
    ],
)
def test_scanned_report_without_a_working_ocr(
    session, store, kap, monkeypatch, error, expected
) -> None:
    def broken(pdf: Path):
        raise error

    monkeypatch.setattr(chain, "write_ocr", broken)
    kap.add("NJR", pdf("NJR"))
    assert research_fund(session, store, kap, "NJR").steps[0].outcome is expected


def test_a_damaged_pdf_is_this_funds_failure(session, store, kap) -> None:
    kap.add("ICH", b"%PDF-1.4\n" + b"\x00garbage" * 50, LAST_WEEK)
    got = outcomes(research_fund(session, store, kap, "IRF"))
    assert got["ICH"] is Outcome.FAILED and got["IRF"] is Outcome.OK


def test_a_pdf_missing_from_the_bucket_is_this_funds_failure(session, store, kap, s3) -> None:
    kap.add("GPZ", pdf("GPZ"))
    research_fund(session, store, kap, "GPZ")  # stored, no run: no LLM
    s3.delete_object(Bucket=BUCKET, Key=session.scalars(select(Document)).one().storage_key)
    step = research_fund(session, store, kap, "GPZ").steps[0]
    assert step.outcome is Outcome.FAILED and "missing from object storage" in step.detail


# --- review ------------------------------------------------------------------------------------


def test_a_reviewed_run_counts_as_ok_on_the_next_run(session, store, kap) -> None:
    kap.add("TPC", pdf("TPC"), LAST_WEEK)
    step = research_fund(session, store, kap, "TPC").steps[0]
    assert (step.outcome, step.detail) == (Outcome.NEEDS_REVIEW, "weight_value_mismatch")
    run = session.get(ExtractionRun, step_run(step))
    corrections.add_resolution(session, run, row_no=6, note="KAP basım hatası", created_by="Akif")
    assert research_fund(session, store, kap, "TPC").steps[0].outcome is Outcome.OK


def test_periods_come_from_kap(session, store, kap) -> None:
    kap.add("AP7", pdf("AP7"), LAST_WEEK)
    research_fund(session, store, kap, "AP7")
    row = session.scalars(select(ExtractionRun)).one().holdings[0]
    assert (row.period_start, row.period_end) == LAST_WEEK[:2]
    assert row.period_end - row.period_start == timedelta(days=4)


# --- KAP's period is the one that counts --------------------------------------------------------


def test_same_result_whether_or_not_the_corpus_was_loaded_first(session, store) -> None:
    """data/corpus.csv dates IRF's report 28.09-02.10 by hand; it is KAP's monthly September one."""
    kap = FakeKap()
    kap.add("IRF", pdf("IRF"), SEPTEMBER)
    ingest_corpus(session, store, read_corpus(ROOT / "data" / "corpus.csv", ["IRF"]))
    by_hand = build_fund_graph(session, "IRF").reports["IRF"]
    assert by_hand.period_end == date(2026, 10, 2)

    result = research_fund(session, store, kap, "IRF")
    assert result.reference_date == date(2026, 9, 30)
    used = build_fund_graph(session, "IRF")
    assert used.reports["IRF"].run_id == by_hand.run_id  # reviews made on it still count
    assert used.reports["IRF"].period_end == date(2026, 9, 30)
    dated = {(h.period_start, h.period_end, h.report_kind) for h in used.reports["IRF"].holdings}
    assert dated == {SEPTEMBER}
    assert used.graph.nodes["FUND:IRF"]["period_end"] == "2026-09-30"


def test_of_two_standing_reports_of_a_period_the_last_published_wins(session, store, kap) -> None:
    older = kap.add("ICH", pdf("ICH"), LAST_WEEK)
    research_fund(session, store, kap, "ICH")
    body = pdf("ICH")
    kap.add("ICH", body[body.index(b"%PDF-") :], LAST_WEEK)
    research_fund(session, store, kap, "ICH")
    old = session.scalars(select(DocumentSource).filter_by(disclosure_index=older)).one()
    ingest_baseline(  # re-extracting the older report last must not bring it back
        session,
        document_id=old.document_id,
        pages=extract_pages(RAW / "ICH/ICH_2026-09.pdf"),
        meta=ReportMeta("ICH", *LAST_WEEK),
    )
    assert build_fund_graph(session, "ICH").reports["ICH"].document_id != old.document_id


@pytest.mark.parametrize("pdf_is_here", [True, False])
def test_a_corpus_report_is_retired_when_kap_corrects_it(session, store, pdf_is_here) -> None:
    """It was loaded without a KAP row, so there is nothing to mark until research adds one."""
    ingest_corpus(session, store, read_corpus(ROOT / "data" / "corpus.csv", ["ICH"]))
    assert build_fund_graph(session, "ICH")
    kap = FakeKap()
    index = kap.add("ICH", pdf("ICH"), LAST_WEEK, Revision.SUPERSEDED)
    kap.add("ICH", b"broken", LAST_WEEK, Revision.CORRECTION)
    local = known(f"file{index}", RAW / "ICH" / "ICH_2026-09.pdf")
    if not pdf_is_here:
        local = {file_id: KnownFile(k.sha256) for file_id, k in local.items()}
    assert research_fund(session, store, kap, "ICH", known_files=local).steps[0].outcome is (
        Outcome.FAILED
    )
    with pytest.raises(ExposureNotFoundError):
        build_fund_graph(session, "ICH")


def test_another_funds_mistake_does_not_keep_a_corrected_report_alive(session, store, kap) -> None:
    kap.add("ICH", pdf("IRF"), LAST_WEEK)  # ICH attaches IRF's PDF
    research_fund(session, store, kap, "IRF")
    old = kap.listing["IRF"][0]
    kap.listing["IRF"] = [KapReport(**{**old.__dict__, "revision": Revision.SUPERSEDED})]
    research_fund(session, store, kap, "IRF")
    with pytest.raises(ExposureNotFoundError):
        build_fund_graph(session, "IRF")


def test_one_file_in_two_disclosures_is_stored_once(session, store, kap) -> None:
    first = kap.add("ICH", pdf("ICH"), LAST_WEEK)
    research_fund(session, store, kap, "ICH")
    second = kap.add("ICH", b"never downloaded", LAST_WEEK)
    real = kap.attachment
    kap.attachment = lambda r: Attachment(f"file{first}", real(r).file_name)
    assert research_fund(session, store, kap, "ICH").steps[0].outcome is Outcome.OK
    assert kap.downloads == [first]
    rows = session.scalars(select(DocumentSource).order_by(DocumentSource.disclosure_index)).all()
    assert [r.disclosure_index for r in rows] == [first, second]
    assert rows[0].document_id == rows[1].document_id


# --- what to follow -----------------------------------------------------------------------------


def test_the_run_exposure_uses_decides_the_sub_funds(session, store, kap) -> None:
    """An ok run, then a newer one that needs review: exposure stays on the first (0008)."""
    step = research_fund(session, store, kap, "IRF", max_funds=1).steps[0]
    document = session.get(Document, step.document_id)
    ingest_baseline(
        session,
        document_id=document.id,
        pages=extract_pages(RAW / "IRF/IRF_2026-09.pdf"),
        meta=ReportMeta("IRF", *LAST_WEEK),
        extra_issues=[Issue("test", "newer, not reviewed")],
    )
    again = research_fund(session, store, kap, "IRF", max_funds=1).steps[0]
    assert (again.run_id, again.outcome) == (step.run_id, Outcome.OK)


def test_lots_are_netted_and_short_positions_followed() -> None:
    def lot(code: str, weight: str):
        return SimpleNamespace(
            asset_type=AssetType.FUND, held_fund_code=code, weight=Decimal(weight)
        )

    lots = [lot("AAA", "0.02"), lot("AAA", "-0.02"), lot("BBB", "-0.01"), lot("CCC", "0.03")]
    assert chain._sub_funds(lots) == pytest.approx({"AAA": 0, "BBB": 0.01, "CCC": 0.03})


# --- extractors ---------------------------------------------------------------------------------


def test_a_stale_recording_leaves_nothing_behind_for_the_live_llm(session, store, kap) -> None:
    kap.add("GPZ", pdf("GPZ"))
    recording = next(r for r in read_recordings(["GPZ"]))
    stale = {**recording, "pages": ["old text"]}
    stale["request_sha256"] = {**recording["request_sha256"], "user": "0" * 64}
    llm = FakeLLM(recording["reply"])
    step = research_fund(session, store, kap, "GPZ", recordings=[stale], llm=llm).steps[0]
    assert (step.outcome, llm.calls) == (Outcome.OK, 1)
    assert "old text" not in llm.seen and "GARANT" in llm.seen
    assert session.scalars(select(ExtractionRun)).one().model == "fake-qwen"


def test_a_fund_that_waited_is_extracted_once_there_is_a_model(session, store, kap, tmp_path):
    """And the run's cost is logged, whether it worked or not (#56)."""
    log = tmp_path / "llm.jsonl"
    kap.add("GPZ", pdf("GPZ"))
    waiting = research_fund(session, store, kap, "GPZ", llm_log=log).steps[0]
    assert waiting.outcome is Outcome.NEEDS_LLM and not log.exists()

    down = FakeLLM(TimeoutError("300 s"))
    failed = research_fund(session, store, kap, "GPZ", llm=down, llm_log=log).steps[0]
    assert failed.outcome is Outcome.FAILED

    record = next(iter(read_recordings(["GPZ"])))
    model = ModelThatReads(record)
    step = research_fund(session, store, kap, "GPZ", llm=model, llm_log=log).steps[0]
    assert step.outcome is Outcome.OK and step.new
    run = session.scalars(select(ExtractionRun)).one()
    assert (run.model, run.prompt_version) == ("fake-qwen", "2026-11-30.1/parts-1")

    first, second = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert first["failed"] == "TimeoutError: 300 s"
    assert (second["fund_code"], second["rows"], second["errors"]) == ("GPZ", 103, [])
    assert second["requests"] == len(model.seen) and second["seconds"] > 0
    assert len(kap.downloads) == 1


def test_a_matching_recording_spares_the_live_llm(session, store, kap) -> None:
    kap.add("GPZ", pdf("GPZ"))
    llm = FakeLLM(AssertionError("asked although there is a recording"))
    step = research_fund(session, store, kap, "GPZ", recordings=read_recordings(), llm=llm)
    assert (step.steps[0].outcome, llm.calls) == (Outcome.OK, 0)


def test_ocr_text_is_read_back_from_the_bucket(session, store, kap, monkeypatch) -> None:
    index = kap.add("NJR", pdf("NJR"))
    local = known(f"file{index}", RAW / "NJR" / "NJR_2026-09.pdf")
    first = research_fund(session, store, kap, "NJR", known_files=local).steps[0]
    assert first.outcome is Outcome.NEEDS_LLM  # OCR text stored, nothing to extract it yet
    monkeypatch.setattr(chain, "write_ocr", lambda pdf: pytest.fail("OCR ran again"))
    again = research_fund(session, store, kap, "NJR", recordings=read_recordings()).steps[0]
    assert again.outcome is Outcome.NEEDS_REVIEW and again.new


def test_a_standard_report_without_readable_rows_is_not_saved(
    session, store, kap, monkeypatch
) -> None:
    real = ingest.parse_report
    monkeypatch.setattr(ingest, "parse_report", lambda *a: replace(real(*a), holdings=[]))
    step = research_fund(session, store, kap, "IRF").steps[0]
    assert (step.outcome, step.detail) == (
        Outcome.NEEDS_LLM,
        "no rows found in the portfolio table",
    )
    assert count(session, ExtractionRun) == 0


def test_an_unexpected_error_is_one_funds_failure(session, store, kap, monkeypatch, caplog) -> None:
    kap.add("ICH", pdf("ICH"), LAST_WEEK)
    kap.add("ECA", pdf("ECA"))  # lighter than ICH, so it comes after the failure
    real = chain.ingest_baseline

    def broken(session, **kwargs):
        if kwargs["meta"].fund_code == "ICH":
            session.add(Document())  # NOT NULL columns missing: the session is left broken
            session.flush()
        return real(session, **kwargs)

    monkeypatch.setattr(chain, "ingest_baseline", broken)
    result = research_fund(session, store, kap, "IRF")
    codes = [s.fund_code for s in result.steps]
    assert codes.index("ICH") < codes.index("ECA")
    step = result.steps[codes.index("ICH")]
    assert step.outcome is Outcome.FAILED and "IntegrityError" in step.detail
    assert "research of ICH failed" in caplog.text
    assert outcomes(result)["ECA"] is Outcome.OK


def test_corpus_files_are_only_used_unchanged(tmp_path: Path) -> None:
    (tmp_path / "data").mkdir()
    (tmp_path / "a.pdf").write_bytes(b"a")
    (tmp_path / "b.pdf").write_bytes(b"changed")
    good, other = (hashlib.sha256(x).hexdigest() for x in (b"a", b"b"))
    (tmp_path / "data" / "corpus.csv").write_text(
        "kap_url,sha256,local_path\n"
        f"https://kap/f1,{good},a.pdf\nhttps://kap/f2,{other},b.pdf\nhttps://kap/f3,{good},gone.pdf\n"
    )
    assert corpus_files(tmp_path) == {
        "f1": KnownFile(good, tmp_path / "a.pdf"),
        "f2": KnownFile(other),
        "f3": KnownFile(good),
    }


@pytest.mark.parametrize(
    ("code", "name", "named"),
    [  # the names KAP lists; these four PDFs never print the fund's code
        ("GPZ", "GARANTİ PORTFÖY ÜÇÜNCÜ PARA PİYASASI FONU", True),  # printed "3.PARA PİYASASI"
        ("GPB", "GARANTİ PORTFÖY BİRİNCİ DEĞİŞKEN FON", True),
        ("PPI", "YAPI KREDİ PORTFÖY ÜÇÜNCÜ PARA PİYASASI (TL) FONU", True),
        ("GPZ", "GARANTİ PORTFÖY BİRİNCİ DEĞİŞKEN FON", False),  # a sister fund of the same house
        ("GPZ", "", False),
    ],
)
def test_a_fund_is_recognised_by_its_name(code: str, name: str, named: bool) -> None:
    pages = extract_pages(RAW / code / f"{code}_2026-09.pdf")
    report = KapReport("XYZ", 1, datetime.now(ISTANBUL), *SEPTEMBER, Revision.ORIGINAL, name)
    assert (chain._identity_issues(pages, report) == []) is named


# --- found by the second review -----------------------------------------------------------------


def test_one_pdf_cannot_be_the_report_of_two_periods(session, store, kap) -> None:
    kap.add("BBF", pdf("BBF"))
    assert research_fund(session, store, kap, "BBF").steps[0].outcome is Outcome.OK
    october = (date(2026, 10, 1), date(2026, 10, 31), ReportKind.MONTHLY)
    kap.add("BBF", pdf("BBF"), october)  # last month's PDF attached again
    step = research_fund(session, store, kap, "BBF").steps[0]
    assert step.outcome is Outcome.FAILED and "same PDF as the report of 2026-09-01" in step.detail
    assert build_fund_graph(session, "BBF").reports["BBF"].period_end == date(2026, 9, 30)


def test_a_holding_named_in_the_table_does_not_identify_the_fund() -> None:
    pages = extract_pages(RAW / "SUA" / "SUA_2026-09.pdf")  # SUA holds SUB
    assert any("SUB" in page for page in pages)
    report = KapReport("SUB", 1, datetime.now(ISTANBUL), *SEPTEMBER, Revision.ORIGINAL, "")
    assert [i.code for i in chain._identity_issues(pages, report)] == ["fund_not_named"]


def test_an_llm_run_of_another_period_needs_review(session, store, kap) -> None:
    august = (date(2026, 8, 1), date(2026, 8, 31), ReportKind.MONTHLY)
    kap.add("GPZ", pdf("GPZ"), august)
    step = research_fund(session, store, kap, "GPZ", recordings=read_recordings()).steps[0]
    assert (step.outcome, step.detail) == (Outcome.NEEDS_REVIEW, "wrong_period")
    run = session.get(ExtractionRun, step_run(step))
    assert {h.status for h in run.holdings} == {Status.NEEDS_REVIEW}


def test_every_corpus_report_agrees_with_kaps_period_and_fund() -> None:
    """No false alarms: with KAP's own periods, none of the checks fires on our 38 reports."""
    with open(ROOT / "data" / "corpus.csv", encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r["primary"] == "yes"]
    flagged = {}
    for row in rows:
        pages, _ = document_text(ROOT / row["local_path"])
        code = row["fund_code"]
        period = (date.fromisoformat(row["period_start"]), date.fromisoformat(row["period_end"]))
        report = KapReport(
            code, 1, datetime.now(ISTANBUL), *period, ReportKind.MONTHLY, Revision.ORIGINAL, ""
        )
        if issues := chain._period_issues(pages, report):
            flagged[code] = issues
    assert len(rows) == 38 and flagged == {}


def test_the_real_owner_is_extracted_after_another_funds_mistake(session, store, kap) -> None:
    kap.add("AC4", pdf("GPZ"))
    reply = next(r for r in read_recordings(["GPZ"]))["reply"]
    research_fund(session, store, kap, "AC4", llm=FakeLLM(reply))
    kap.add("GPZ", pdf("GPZ"))
    step = research_fund(session, store, kap, "GPZ", recordings=read_recordings()).steps[0]
    assert step.outcome is Outcome.OK and step.new


def test_sub_funds_of_the_report_exposure_falls_back_to_are_followed(session, store, kap) -> None:
    """September waits for review, so exposure opens August: both reports' sub-funds matter."""
    august = (date(2026, 8, 1), date(2026, 8, 31), ReportKind.MONTHLY)
    run_id = uuid4()
    document, _ = add_document(
        session, sha256="a" * 64, original_filename="x.pdf", size_bytes=1, storage_key="x"
    )
    held = Holding(
        fund_code="TPC",
        period_start=august[0],
        period_end=august[1],
        report_kind=august[2],
        page=1,
        quote="AAA",
        extraction_run_id=run_id,
        row_no=1,
        name="AAA",
        asset_type=AssetType.FUND,
        held_fund_code="AAA",
        value=Decimal(1),
        weight=Decimal("0.5"),
        weight_basis=WeightBasis.TOTAL,
    )
    save_extraction_run(
        session, run_id=run_id, document_id=document.id, model="test", holdings=[held], summary=None
    )
    kap.add("TPC", pdf("TPC"))
    kap.add("TE4", pdf("TE4"))  # holds TPC
    got = outcomes(research_fund(session, store, kap, "TE4"))
    assert got["TPC"] is Outcome.NEEDS_REVIEW
    assert "AAA" in got and "FGS" in got


def test_exposure_does_not_open_a_report_from_another_season(session, store, kap) -> None:
    june = (date(2026, 6, 1), date(2026, 6, 30), ReportKind.MONTHLY)
    kap.add("ICH", pdf("ICH"), LAST_WEEK)
    research_fund(session, store, kap, "IRF")
    assert "ICH" in build_fund_graph(session, "IRF").reports
    source = session.scalars(select(DocumentSource).filter_by(fund_code="ICH")).one()
    source.period_start, source.period_end = june[:2]
    session.commit()
    assert "ICH" not in build_fund_graph(session, "IRF").reports


def test_a_fund_counts_by_its_largest_path(session, store, monkeypatch) -> None:
    """Look-through cuts each path on its own: two paths of 0.03% open nothing."""
    tree = {
        "ROOT": {"A": 0.3, "B": 0.3, "Y": 0.00055},
        "A": {"X": 0.001},
        "B": {"X": 0.001},
    }

    def one(ctx, code, weight, reference):
        report = KapReport(code, 1, datetime.now(ISTANBUL), *SEPTEMBER, Revision.ORIGINAL)
        return chain.Step(code, weight, Outcome.OK, report=report, run_id="x"), tree.get(code, {})

    monkeypatch.setattr(chain, "_research_one", one)
    result = research_fund(session, store, FakeKap(), "ROOT", max_funds=4)
    assert [s.fund_code for s in result.steps] == ["ROOT", "A", "B", "Y"]
    assert result.below_cutoff == pytest.approx({"X": 0.0003})


def test_a_misprinted_total_weight_needs_review(session, store, monkeypatch) -> None:
    """BGP's FTD 10,59 printed as 90,59: the portfolio column still adds up."""
    pages = extract_pages(RAW / "IRF" / "IRF_2026-09.pdf")
    wrong = [p.replace("12,02 10,59", "12,02 90,59") for p in pages]
    assert wrong != pages
    document, _ = add_document(
        session, sha256="a" * 64, original_filename="x.pdf", size_bytes=1, storage_key="x"
    )
    run = ingest_baseline(
        session, document_id=document.id, pages=wrong, meta=ReportMeta("IRF", *LAST_WEEK)
    )
    assert [i["code"] for i in run.issues] == ["total_weight_mismatch"]
    # The review screen lists rows by their status: exactly the misprinted one waits.
    waiting = [h for h in run.holdings if h.status is Status.NEEDS_REVIEW]
    assert [h.held_fund_code for h in waiting] == ["BGP"]


def test_weights_that_could_not_be_converted_cannot_be_resolved(session) -> None:
    pages = extract_pages(RAW / "IRF" / "IRF_2026-09.pdf")
    cut = [p.split("IV-FON TOPLAM")[0] for p in pages]  # no summary: nothing to convert with
    document, _ = add_document(
        session, sha256="a" * 64, original_filename="x.pdf", size_bytes=1, storage_key="x"
    )
    run = ingest_baseline(
        session, document_id=document.id, pages=cut, meta=ReportMeta("IRF", *LAST_WEEK)
    )
    assert "weight_basis_unknown" in [i["code"] for i in run.issues]
    corrections.add_resolution(session, run, row_no=None, note="baktım", created_by="Akif")
    session.refresh(run)
    assert corrections.effective_status(run) is Status.NEEDS_REVIEW


# --- found by the third review ------------------------------------------------------------------


@pytest.mark.parametrize("dated_by_hand", [False, True])
def test_a_superseded_pdf_does_not_come_back_as_another_period(
    session, store, kap, dated_by_hand
) -> None:
    if dated_by_hand:  # with dates that touch October
        pages = extract_pages(RAW / "BBF" / "BBF_2026-09.pdf")
        body = pdf("BBF")
        document, _ = add_document(
            session,
            sha256=hashlib.sha256(body).hexdigest(),
            original_filename="x.pdf",
            size_bytes=len(body),
            storage_key="x",
        )
        meta = ReportMeta("BBF", *LAST_WEEK)
        ingest_baseline(session, document_id=document.id, pages=pages, meta=meta)
    kap.add("BBF", pdf("BBF"))
    research_fund(session, store, kap, "BBF")
    old = kap.listing["BBF"][0]
    kap.listing["BBF"] = [KapReport(**{**old.__dict__, "revision": Revision.SUPERSEDED})]
    october = (date(2026, 10, 1), date(2026, 10, 31), ReportKind.MONTHLY)
    kap.add("BBF", pdf("BBF"), october)
    assert "same PDF" in research_fund(session, store, kap, "BBF").steps[0].detail
    with pytest.raises(ExposureNotFoundError):
        build_fund_graph(session, "BBF")


def test_a_standard_title_without_a_code_is_still_identified(session, store, kap, monkeypatch):
    real = chain.document_text

    def with_a_page_header(path):
        pages, source = real(path)
        return ["Sayfa 1\n" + pages[0], *pages[1:]], source

    monkeypatch.setattr(chain, "document_text", with_a_page_header)
    kap.add("AC4", pdf("IRF"), LAST_WEEK)
    step = research_fund(session, store, kap, "AC4").steps[0]
    assert step.outcome is Outcome.NEEDS_REVIEW and "fund_not_named" in step.detail
    assert research_fund(session, store, kap, "IRF", max_funds=1).steps[0].outcome is Outcome.OK


@pytest.mark.parametrize("printed", ["90,00", "190,00"])  # the second can't even be stored
def test_a_misprinted_derivative_weight_needs_review(session, printed) -> None:
    pages = extract_pages(RAW / "ICH" / "ICH_2026-09.pdf")
    line = next(x for p in pages for x in p.splitlines() if "F_AEFES1026" in x)
    assert line.endswith("0,00")
    wrong = [p.replace(line, line.removesuffix("0,00") + printed) for p in pages]
    document, _ = add_document(
        session, sha256="a" * 64, original_filename="x.pdf", size_bytes=1, storage_key="x"
    )
    run = ingest_baseline(
        session, document_id=document.id, pages=wrong, meta=ReportMeta("ICH", *LAST_WEEK)
    )
    assert [i["code"] for i in run.issues] == ["total_weight_mismatch"]
    assert corrections.effective_run(run).status is Status.NEEDS_REVIEW


def test_sub_funds_of_the_fallback_are_followed_when_extraction_fails(session, store, kap) -> None:
    kap.add("TE4", pdf("TE4"))
    research_fund(session, store, kap, "IRF", max_funds=40)
    children = chain._sub_funds(build_fund_graph(session, "TE4").reports["TE4"].holdings)
    newer = (date(2026, 10, 5), date(2026, 10, 9), ReportKind.WEEKLY)
    kap.listing["TE4"] = []
    kap.add("TE4", b"broken", newer)
    result = research_fund(session, store, kap, "IRF", max_funds=40)
    assert outcomes(result)["TE4"] is Outcome.FAILED
    seen = outcomes(result).keys() | result.below_cutoff.keys()
    assert children and children.keys() <= seen


def test_the_corpus_is_dated_as_kap_dates_it() -> None:
    """USY's report was filed under the wrong week by hand; it names KAP's week 40."""
    with open(ROOT / "data" / "corpus.csv", encoding="utf-8") as f:
        row = next(r for r in csv.DictReader(f) if r["fund_code"] == "USY")
    start, end, _ = declared_period(2026, 40, "HB")
    assert (row["period_start"], row["period_end"]) == (str(start), str(end))
    recording = next(r for r in read_recordings(["USY"]))
    assert (recording["period_start"], recording["period_end"]) == (str(start), str(end))


def test_an_unreadable_stored_run_is_one_funds_failure(session, store, kap, monkeypatch) -> None:
    kap.errors["ICH"] = KapError("KAP did not answer")
    kap.add("ECA", pdf("ECA"))

    def broken(session, code, reference):
        raise ValueError("weight must be at most 1")

    monkeypatch.setattr(chain, "closest_report", broken)
    got = outcomes(research_fund(session, store, kap, "IRF"))
    assert (got["ICH"], got["ECA"]) == (Outcome.FAILED, Outcome.OK)


def test_a_weight_the_schema_cannot_hold_is_not_saved(session) -> None:
    """A position of 101% of the fund (it has debts): possible, but a run with it can't be read."""
    pages = extract_pages(RAW / "IRF" / "IRF_2026-09.pdf")
    document, _ = add_document(
        session, sha256="a" * 64, original_filename="x.pdf", size_bytes=1, storage_key="x"
    )
    result = ingest.parse_report(pages, ReportMeta("IRF", *LAST_WEEK))
    heavy = result.summary.model_copy(update={"total_value": result.holdings[0].value / 2})
    with pytest.MonkeyPatch.context() as patch:
        changed = replace(result, summary=heavy, printed_total_weights={})
        patch.setattr(ingest, "parse_report", lambda *a: changed)
        with pytest.raises(ingest.ImpossibleWeight, match="200.00% of the fund"):
            ingest_baseline(session, document_id=document.id, pages=pages)
    assert count(session, ExtractionRun) == 0


# --- Ahmet's review of #54 ------------------------------------------------------------------------


def test_an_impossible_weight_does_not_go_to_the_llm(session, store, kap, monkeypatch) -> None:
    """It is the standard template: a model would read the same row, for money."""
    real = ingest.parse_report

    def heavy(*args):
        result = real(*args)
        total = result.holdings[0].value / 2
        summary = result.summary.model_copy(update={"total_value": total})
        return replace(result, summary=summary, printed_total_weights={})

    monkeypatch.setattr(ingest, "parse_report", heavy)
    llm = FakeLLM(AssertionError("asked about a standard report"))
    step = research_fund(session, store, kap, "IRF", llm=llm).steps[0]
    assert (step.outcome, llm.calls) == (Outcome.FAILED, 0)
    assert "200.00% of the fund" in step.detail


def test_only_superseded_reports_that_could_be_ours_are_looked_up(session, store, kap) -> None:
    """A report loaded from the corpus has no source; that asked KAP about every old correction,
    on every run."""
    pages = extract_pages(RAW / "BBF" / "BBF_2026-09.pdf")
    document, _ = add_document(
        session, sha256="b" * 64, original_filename="x.pdf", size_bytes=1, storage_key="x"
    )
    ingest_baseline(
        session, document_id=document.id, pages=pages, meta=ReportMeta("BBF", *SEPTEMBER)
    )
    march = (date(2026, 3, 1), date(2026, 3, 31), ReportKind.MONTHLY)
    old = kap.add("BBF", b"", march, Revision.SUPERSEDED)
    # AP7's corrected disclosure carried the PDF of the week before; this one is two weeks off.
    near = kap.add(
        "BBF", b"", (date(2026, 10, 12), date(2026, 10, 16), ReportKind.WEEKLY), Revision.SUPERSEDED
    )
    local = known("somewhere", RAW / "BBF" / "BBF_2026-09.pdf")
    research_fund(session, store, kap, "BBF", known_files=local)
    assert near in kap.asked and old not in kap.asked


def test_a_storage_error_is_not_a_damaged_pdf(session, store, kap, monkeypatch) -> None:
    kap.add("NJR", pdf("NJR"))
    monkeypatch.setattr(chain, "write_ocr", lambda path: None)

    def full(*args):
        raise OSError("no space left in the bucket")

    monkeypatch.setattr(chain, "_ensure_ocr", full)
    step = research_fund(session, store, kap, "NJR").steps[0]
    assert step.outcome is Outcome.FAILED
    assert "no space left" in step.detail and "PDF" not in step.detail
