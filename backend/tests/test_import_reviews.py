"""Review decisions come back from data/review_decisions.json, unchanged, onto what was reviewed."""

import json
from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import delete, select

from schemas.holding import AssetType, Holding, ReportKind, Status, WeightBasis
from scripts.export_reviews import ROOT, export
from scripts.import_reviews import Outcome, import_decisions, main
from scripts.ingest_corpus import ingest_corpus, ingest_recordings, read_corpus, read_recordings
from storage import corrections, documents, extractions
from storage.models import Correction, CorrectionField, ExtractionRun, HoldingRow
from storage.objects import ObjectStore

SHA = "c" * 64


def _row(run_id, row_no: int, name: str, weight: str, isin: str | None = None) -> Holding:
    return Holding(
        fund_code="NJR", period_start=date(2026, 9, 1), period_end=date(2026, 9, 30),
        report_kind=ReportKind.MONTHLY, page=1, quote=f"{name} satırı", extraction_run_id=run_id,
        row_no=row_no, name=name, asset_type=AssetType.BOND, isin=isin, value=Decimal("12.50"),
        weight=Decimal(weight), weight_basis=WeightBasis.TOTAL,
    )  # fmt: skip


def _reviewed_report(session) -> ExtractionRun:
    """A run with a row issue and a report issue, a field correction and two resolutions."""
    document, _ = documents.add_document(
        session, sha256=SHA, original_filename="NJR.pdf", size_bytes=1, storage_key=SHA
    )
    run_id = uuid4()
    run = extractions.save_extraction_run(
        session, document_id=document.id, run_id=run_id, model="manual/x",
        prompt_version="2026-11-30.1", summary=None,
        holdings=[_row(run_id, 1, "DEVLET TAHVİLİ", "0.6", "TRT131032113"),
                  _row(run_id, 2, "ÖZEL SEKTÖR", "0.4")],
        issues=[{"code": "isin_check_digit", "message": "m", "row_no": 1},
                {"code": "holdings_value_mismatch", "message": "m", "row_no": None}],
    )  # fmt: skip
    corrections.add_correction(
        session, run, 1, CorrectionField.ISIN, "TRT131032T13", note="görüntüden", created_by="Akif"
    )
    corrections.add_resolution(session, run, 1, note="ISIN düzeltildi", created_by="Akif")
    corrections.add_resolution(session, run, None, note="tablo tamam", created_by="Yusuf")
    return run


def _corpus(root):
    (root / "data/gold").mkdir(parents=True)
    (root / "data/corpus.csv").write_text(f"fund_code,sha256\nNJR,{SHA}\n", encoding="utf-8")
    return root


def _effective(session) -> tuple[Status, list[tuple]]:
    run = session.scalars(select(ExtractionRun)).one()
    rows = [(h.row_no, h.isin, h.weight, h.status) for h in corrections.effective_run(run).holdings]
    return corrections.effective_status(run), rows


def _forget_decisions(session) -> None:
    session.execute(delete(Correction))
    session.commit()
    session.expire_all()


def test_export_then_import_gives_back_the_same_records(session_factory, tmp_path):
    with session_factory() as session:
        _reviewed_report(session)
        before = _effective(session)
        made = [(c.created_by, c.created_at) for c in session.scalars(select(Correction))]
        decisions, _ = export(session, _corpus(tmp_path))
        _forget_decisions(session)
        assert _effective(session)[0] is Status.NEEDS_REVIEW

        results = import_decisions(session, decisions)

        assert [r.outcome for r in results] == [Outcome.APPLIED] * 3
        assert _effective(session) == before
        assert before[0] is Status.OK
        kept = [(c.created_by, c.created_at) for c in session.scalars(select(Correction))]
        assert kept == made  # the original reviewer and time, not the importer's


def test_importing_twice_changes_nothing_the_second_time(session_factory, tmp_path):
    with session_factory() as session:
        _reviewed_report(session)
        decisions, _ = export(session, _corpus(tmp_path))

        results = import_decisions(session, decisions)

        assert [r.outcome for r in results] == [Outcome.ALREADY] * 3
        assert len(session.scalars(select(Correction)).all()) == 3


def test_another_extraction_of_the_report_is_refused(session_factory, tmp_path):
    with session_factory() as session:
        _reviewed_report(session)
        decisions, _ = export(session, _corpus(tmp_path))
        _forget_decisions(session)
        row = session.scalars(select(HoldingRow).where(HoldingRow.row_no == 2)).one()
        row.weight = Decimal("0.39")
        session.commit()

        results = import_decisions(session, decisions)

        assert {r.outcome for r in results} == {Outcome.REFUSED}
        assert "rows_sha256" in results[0].detail
        assert session.scalars(select(Correction)).all() == []


def test_other_issues_than_the_reviewed_ones_are_refused(session_factory, tmp_path):
    with session_factory() as session:
        run = _reviewed_report(session)
        decisions, _ = export(session, _corpus(tmp_path))
        _forget_decisions(session)
        run.issues = [*run.issues, {"code": "weights_mismatch", "message": "m", "row_no": None}]
        session.commit()

        results = import_decisions(session, decisions)

        report = next(r for r in results if r.decision["row_no"] is None)
        assert report.outcome is Outcome.REFUSED
        now = "now holdings_value_mismatch, weights_mismatch"
        assert f"reviewed holdings_value_mismatch, {now}" in report.detail


def test_a_correction_whose_value_before_differs_is_refused(session_factory, tmp_path):
    with session_factory() as session:
        _reviewed_report(session)
        decisions, _ = export(session, _corpus(tmp_path))
        _forget_decisions(session)
        isin = next(d for d in decisions if d["field"] == "isin")
        isin["old_value"] = "TRT000000000"  # as if an earlier correction were missing

        result = import_decisions(session, [isin])[0]

        assert result.outcome is Outcome.REFUSED
        assert "before it" in result.detail


def test_a_pdf_that_is_not_loaded_is_skipped_and_a_missing_run_refused(session_factory, tmp_path):
    with session_factory() as session:
        _reviewed_report(session)
        decisions, _ = export(session, _corpus(tmp_path))
        elsewhere = {**decisions[0], "pdf_sha256": "d" * 64}
        other_model = {**decisions[0], "model": "baseline", "prompt_version": None}

        skipped, refused = import_decisions(session, [elsewhere, other_model])

    assert skipped.outcome is Outcome.SKIPPED
    assert refused.outcome is Outcome.REFUSED
    assert "no run by baseline (no prompt version)" in refused.detail


def test_the_exit_code_says_whether_anything_was_refused(session_factory, tmp_path, monkeypatch):
    with session_factory() as session:
        _reviewed_report(session)
        decisions, _ = export(session, _corpus(tmp_path))
    good = tmp_path / "good.json"
    good.write_text(json.dumps(decisions), encoding="utf-8")
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps([{**decisions[0], "model": "other"}]), encoding="utf-8")
    monkeypatch.setattr("storage.db.get_engine", lambda: session_factory.kw["bind"])

    assert main([str(good)]) == 0
    assert main([str(bad)]) == 1


# Report-level decisions made before validation learned row_not_extracted (#82): the extraction
# is the same, but the run now has an issue the reviewer didn't answer, so they are refused until
# someone looks at them again on the screen and runs scripts.export_reviews (#104).
# Empty this once the file is exported again; the test then fails if anything else is refused.
KNOWN_STALE = {("GTM", None), ("NJR", None)}


@pytest.mark.parametrize("_", [None], ids=["committed file"])
def test_the_committed_decisions_apply_to_a_clean_load(_, session_factory, s3):
    """data/review_decisions.json against the corpus as the deploy loads it: none refused.

    If this fails after a change to extraction or validation, the decisions were made on other rows
    or issues: review them again on the screen and run scripts.export_reviews, rather than editing
    the file.
    """
    decisions = json.loads((ROOT / "data/review_decisions.json").read_text(encoding="utf-8"))
    funds = sorted({d["fund_code"] for d in decisions})
    store = ObjectStore(s3, "documents")
    with session_factory() as session:
        ingest_corpus(session, store, read_corpus(ROOT / "data/corpus.csv", funds))
        ingest_recordings(session, store, read_recordings(funds))

        results = import_decisions(session, decisions)

    refused = {
        (r.decision["fund_code"], r.decision["row_no"]): r.detail
        for r in results
        if r.outcome is not Outcome.APPLIED
    }
    assert set(refused) == KNOWN_STALE, refused
    assert all("now" in detail and "row_not_extracted" in detail for detail in refused.values())


def test_scope_and_outcome_survive_the_round_trip(session_factory, tmp_path):
    """#71: which issues a note was about, and what the reviewer found, come back as they were."""
    with session_factory() as session:
        run = _reviewed_report(session)
        run.issues = [*run.issues, {"code": "quote_not_found", "message": "m", "row_no": 2}]
        session.commit()
        corrections.add_resolution(
            session,
            run,
            2,
            issue_codes=["quote_not_found"],
            outcome="pdf_wrong",
            note="satır PDF'te bozuk basılmış",
            created_by="Akif",
        )
        decisions, _ = export(session, _corpus(tmp_path))
        _forget_decisions(session)

        import_decisions(session, decisions)

        kept = session.scalars(select(Correction).order_by(Correction.id)).all()
        assert [(c.issue_codes, c.outcome) for c in kept] == [
            (None, "value_fixed"),
            (None, "checked"),
            (None, "checked"),
            (["quote_not_found"], "pdf_wrong"),
        ]
