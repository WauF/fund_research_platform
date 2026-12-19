"""Baseline extraction written to the database (SQLite in memory, moto S3: tests/conftest.py)."""

import re
from decimal import Decimal

import pytest

from extraction import ingest as ingest_module
from extraction.baseline import UnsupportedTemplate
from extraction.ingest import BASELINE_MODEL, ImpossibleWeight, ingest_baseline
from schemas.holding import Status, WeightBasis
from scripts import ingest_corpus as script
from storage.documents import add_document, get_by_sha256
from storage.extractions import latest_run, list_holdings, list_runs
from storage.objects import ObjectStore
from tests.conftest import BUCKET
from tests.extraction.test_baseline import IRF_META, IRF_PAGES


@pytest.fixture
def session(session_factory):
    with session_factory() as session:
        yield session


@pytest.fixture
def document(session):
    doc, _ = add_document(
        session, sha256="a" * 64, original_filename="IRF.pdf", size_bytes=1, storage_key="k"
    )
    return doc


def test_irf_saved_on_total_basis(session, document):
    run = ingest_baseline(session, document_id=document.id, pages=IRF_PAGES, meta=IRF_META)

    assert run.model == BASELINE_MODEL
    assert run.status is Status.OK
    assert run.issues == []
    rows = list_holdings(session, run.id)
    assert len(rows) == 23
    assert {r.weight_basis for r in rows} == {WeightBasis.TOTAL}
    bgp = next(r for r in rows if r.held_fund_code == "BGP")
    assert bgp.weight == Decimal("0.1059")  # FTD; the FPD weight is 0.1202
    assert run.summary.total_value == Decimal("378395976.36")
    assert latest_run(session, document.id, only_ok=True).id == run.id


def test_faulty_report_saved_for_review(session, document):
    # A misread fund total value: the summary no longer adds up.
    pages = [
        re.sub(r"^(FON TOPLAM DEĞERİ\s+)378", r"\g<1>388", p, flags=re.MULTILINE) for p in IRF_PAGES
    ]
    assert pages != IRF_PAGES

    run = ingest_baseline(session, document_id=document.id, pages=pages, meta=IRF_META)

    assert run.status is Status.NEEDS_REVIEW
    assert run.issues
    assert all(r.status is Status.NEEDS_REVIEW for r in list_holdings(session, run.id))
    assert latest_run(session, document.id, only_ok=True) is None


def test_baseline_warnings_become_issues(session, document, monkeypatch):
    real = ingest_module.parse_report

    def with_warning(*args, **kwargs):
        result = real(*args, **kwargs)
        result.warnings.append("row 99 on page 2 skipped: no plausible reading")
        return result

    monkeypatch.setattr(ingest_module, "parse_report", with_warning)
    run = ingest_baseline(session, document_id=document.id, pages=IRF_PAGES, meta=IRF_META)

    assert run.status is Status.NEEDS_REVIEW
    assert [i["code"] for i in run.issues] == ["baseline_warning"]


def test_unsupported_template_writes_nothing(session, document):
    with pytest.raises(UnsupportedTemplate):
        ingest_baseline(session, document_id=document.id, pages=["", ""], meta=IRF_META)
    assert list_runs(session, document.id) == []


# --- scripts/ingest_corpus.py ---------------------------------------------------------------

PDF_BYTES = b"%PDF-1.7 IRF stand-in"


@pytest.fixture
def corpus(tmp_path, monkeypatch):
    """One IRF row whose 'PDF' is a stand-in; its text is the IRF fixture."""
    (tmp_path / "data" / "raw").mkdir(parents=True)
    (tmp_path / "data" / "raw" / "IRF.pdf").write_bytes(PDF_BYTES)
    monkeypatch.setattr(script, "extract_pages", lambda _path: IRF_PAGES)
    row = {
        "fund_code": "IRF",
        "primary": "yes",
        "period_start": "2026-09-28",
        "period_end": "2026-10-02",
        "report_kind": "weekly",
        "local_path": "data/raw/IRF.pdf",
    }
    return tmp_path, [row]


def test_corpus_uploads_and_saves(session, s3, corpus):
    root, rows = corpus
    store = ObjectStore(s3, BUCKET)

    [outcome] = script.ingest_corpus(session, store, rows, root)

    assert outcome.result == "saved", outcome
    doc = get_by_sha256(session, script.hashlib.sha256(PDF_BYTES).hexdigest())
    assert doc.storage_key == f"pdfs/{doc.sha256}.pdf"
    assert s3.get_object(Bucket=BUCKET, Key=doc.storage_key)["Body"].read() == PDF_BYTES
    assert len(list_runs(session, doc.id)) == 1


def test_an_impossible_weight_does_not_stop_the_batch(session, s3, corpus, monkeypatch):
    root, rows = corpus
    real, calls = script.ingest_baseline, []

    def first_is_impossible(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise ImpossibleWeight("row 1 is 200.00% of the fund's total value")
        return real(*args, **kwargs)

    monkeypatch.setattr(script, "ingest_baseline", first_is_impossible)
    outcomes = script.ingest_corpus(session, ObjectStore(s3, BUCKET), [*rows, *rows], root)
    assert [o.result for o in outcomes] == ["failed", "saved"]


def test_corpus_skips_extracted_documents_unless_forced(session, s3, corpus):
    root, rows = corpus
    store = ObjectStore(s3, BUCKET)
    script.ingest_corpus(session, store, rows, root)

    [again] = script.ingest_corpus(session, store, rows, root)
    [forced] = script.ingest_corpus(session, store, rows, root, force=True)

    assert again.result == "skipped"
    assert forced.result == "saved"
    doc = get_by_sha256(session, script.hashlib.sha256(PDF_BYTES).hexdigest())
    assert len(list_runs(session, doc.id)) == 2


def test_corpus_dry_run_and_missing_file(corpus):
    root, rows = corpus
    missing = {**rows[0], "fund_code": "XXX", "local_path": "data/raw/none.pdf"}

    checked, absent = script.ingest_corpus(None, None, [*rows, missing], root)

    assert (checked.result, checked.detail) == ("checked", "23 rows, ok")
    assert absent.result == "missing"


def test_corpus_unsupported_uploads_nothing(session, s3, corpus, monkeypatch):
    root, rows = corpus
    monkeypatch.setattr(script, "extract_pages", lambda _path: ["", ""])

    [outcome] = script.ingest_corpus(session, ObjectStore(s3, BUCKET), rows, root)

    assert outcome.result == "unsupported"
    assert "Contents" not in s3.list_objects_v2(Bucket=BUCKET)
    assert get_by_sha256(session, script.hashlib.sha256(PDF_BYTES).hexdigest()) is None


def test_corpus_failed_upload_is_retried(session, s3, corpus):
    # Review on #18: the document row was saved before the upload, so a failed upload was never
    # retried and storage_key pointed to nothing.
    root, rows = corpus
    store = ObjectStore(s3, BUCKET)
    real_put = store.put
    calls = []

    def put_failing_once(*args):
        calls.append(args[0])
        if len(calls) == 1:
            raise ConnectionError("upload failed")
        real_put(*args)

    store.put = put_failing_once
    with pytest.raises(ConnectionError):
        script.ingest_corpus(session, store, rows, root)
    assert get_by_sha256(session, script.hashlib.sha256(PDF_BYTES).hexdigest()) is None

    [outcome] = script.ingest_corpus(session, store, rows, root)

    assert outcome.result == "saved"
    doc = get_by_sha256(session, script.hashlib.sha256(PDF_BYTES).hexdigest())
    assert s3.get_object(Bucket=BUCKET, Key=doc.storage_key)["Body"].read() == PDF_BYTES


def test_baseline_model_name_matches_data_contract():
    assert BASELINE_MODEL == "baseline"


# --- recorded LLM runs (ingest_corpus --llm) ---------------------------------------------------


def irf_recording() -> dict:
    [rec] = script.read_recordings(["IRF"])
    return rec


def test_recorded_run_uploads_the_real_pdf_and_saves_the_run(session, s3):
    rec = irf_recording()
    store = ObjectStore(s3, BUCKET)

    [outcome] = script.ingest_recordings(session, store, [rec])

    assert outcome.result == "saved", outcome
    doc = get_by_sha256(session, rec["pdf_sha256"])
    body = s3.get_object(Bucket=BUCKET, Key=doc.storage_key)["Body"].read()
    assert script.hashlib.sha256(body).hexdigest() == rec["pdf_sha256"]
    [run] = list_runs(session, doc.id)
    assert (run.model, run.prompt_version, run.status) == (
        "manual/claude-opus-5-5",
        rec["prompt_version"],
        Status.OK,
    )
    rows = list_holdings(session, run.id)
    assert len(rows) == 23
    assert {r.weight_basis for r in rows} == {WeightBasis.TOTAL.value}


def test_recorded_run_loaded_twice_adds_nothing_unless_forced(session, s3):
    store = ObjectStore(s3, BUCKET)
    script.ingest_recordings(session, store, [irf_recording()])

    [again] = script.ingest_recordings(session, store, [irf_recording()])
    [forced] = script.ingest_recordings(session, store, [irf_recording()], force=True)

    assert (again.result, forced.result) == ("skipped", "saved")
    doc = get_by_sha256(session, irf_recording()["pdf_sha256"])
    assert len(list_runs(session, doc.id)) == 2


def test_baseline_and_llm_runs_share_one_document(session, s3):
    # The same PDF through both loaders: one document, one run per extractor.
    rec = irf_recording()
    store = ObjectStore(s3, BUCKET)
    [row] = script.read_corpus(script.ROOT / "data" / "corpus.csv", ["IRF"])

    [base] = script.ingest_corpus(session, store, [row])
    [llm] = script.ingest_recordings(session, store, [rec])

    assert (base.result, llm.result) == ("saved", "saved")
    doc = get_by_sha256(session, rec["pdf_sha256"])
    assert sorted(r.model for r in list_runs(session, doc.id)) == [
        BASELINE_MODEL,
        "manual/claude-opus-5-5",
    ]


@pytest.mark.parametrize(
    "change",
    [
        pytest.param({"request_sha256": {"system": "0" * 64}}, id="made-for-another-prompt"),
        pytest.param({"pdf_sha256": "0" * 64}, id="made-for-another-pdf"),
    ],
)
def test_stale_recording_writes_nothing(session, s3, change):
    rec = irf_recording()
    if "request_sha256" in change:
        change = {"request_sha256": rec["request_sha256"] | change["request_sha256"]}
    store = ObjectStore(s3, BUCKET)

    [outcome] = script.ingest_recordings(session, store, [rec | change])

    assert outcome.result == "stale", outcome
    assert get_by_sha256(session, irf_recording()["pdf_sha256"]) is None
    assert s3.list_objects_v2(Bucket=BUCKET).get("KeyCount", 0) == 0
