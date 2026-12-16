"""Review decisions leave the database keyed by PDF, model and row, not by this database's ids."""

import hashlib
import json
from datetime import date
from decimal import Decimal
from uuid import uuid4

from schemas.holding import AssetType, Holding, ReportKind, WeightBasis
from scripts.export_reviews import ROOT, export, fund_codes, rows_sha256
from storage import corrections, documents, extractions
from storage.models import CorrectionField

ISIN = "TRT131032T13"


def _report(session, code: str, sha256: str) -> None:
    document, _ = documents.add_document(
        session, sha256=sha256, original_filename=f"{code}.pdf", size_bytes=1, storage_key=sha256
    )
    run_id = uuid4()
    holding = Holding(
        fund_code=code, period_start=date(2026, 9, 1), period_end=date(2026, 9, 30),
        report_kind=ReportKind.MONTHLY, page=1, quote="satır", extraction_run_id=run_id, row_no=7,
        name="DEVLET TAHVİLİ", asset_type=AssetType.BOND, isin="TRT131032113",
        value=Decimal("12.50"), weight=Decimal("1"), weight_basis=WeightBasis.TOTAL,
    )  # fmt: skip
    run = extractions.save_extraction_run(
        session, document_id=document.id, run_id=run_id, model="baseline", holdings=[holding],
        summary=None,
        issues=[{"code": "x", "message": "m", "row_no": None}],
    )  # fmt: skip
    corrections.add_correction(
        session, run, 7, CorrectionField.ISIN, ISIN, note="görüntüden", created_by="Akif"
    )
    corrections.add_resolution(session, run, None, note="tamam", created_by="Akif")


def _corpus(root, rows: dict[str, str]):
    (root / "data/gold").mkdir(parents=True)
    lines = ["fund_code,sha256", *(f"{code},{sha}" for sha, code in rows.items())]
    (root / "data/corpus.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return root


def test_decisions_are_keyed_by_what_every_database_shares(session_factory, tmp_path):
    root = _corpus(tmp_path, {"a" * 64: "NJR"})
    with session_factory() as session:
        _report(session, "NJR", "a" * 64)
        (fix, whole), held = export(session, root)
    assert held == []
    key = ("fund_code", "pdf_sha256", "model", "prompt_version", "row_no")
    assert [fix[k] for k in key] == ["NJR", "a" * 64, "baseline", None, 7]
    assert fix["row"] == {  # the value reads the same on SQLite and Postgres
        "quote": "satır",
        "name": "DEVLET TAHVİLİ",
        "value": "12.5",
        "isin": "TRT131032113",  # as extracted, not as corrected
    }
    assert (fix["issues"], whole["issues"]) == ([], ["x"])
    assert fix["rows_sha256"] == whole["rows_sha256"] and len(fix["rows_sha256"]) == 64
    assert (fix["field"], fix["old_value"], fix["new_value"]) == ("isin", "TRT131032113", ISIN)
    assert (whole["row_no"], whole["row"], whole["field"]) == (None, None, None)
    assert not {"id", "extraction_run_id", "document_id"} & set(fix)
    json.dumps([fix, whole])


GOLD = ROOT / "data/gold/IRF_2026-09.csv"


def test_a_held_out_report_is_held_back_until_its_labels_are_finished(session_factory, tmp_path):
    root = _corpus(tmp_path, {"b" * 64: "GPB"})
    file = root / "data/gold/GPB_2026-09.csv"
    finished = GOLD.read_text(encoding="utf-8")
    header = finished.splitlines(keepends=True)[0]
    half = finished.replace("portfolio,-", "portfolio,TASLAK", 1)

    def check(text: str) -> None:
        digest = hashlib.sha256(text.encode()).hexdigest()
        lines = (
            f"fund_code,gold_sha256,rows,checked_by,checked_on\nGPB,{digest},1,Ahmet,2026-12-28\n"
        )
        (root / "data/gold/kontrol.csv").write_text(lines, encoding="utf-8")

    one_row = "".join(finished.splitlines(keepends=True)[:2])
    with session_factory() as session:
        _report(session, "GPB", "b" * 64)
        assert export(session, root) == ([], ["GPB", "GPB"])
        check(finished)
        for unfinished in (header, half, one_row):  # one_row: nothing says that rows are missing
            file.write_text(unfinished, encoding="utf-8")
            assert export(session, root) == ([], ["GPB", "GPB"])
        check(half)
        file.write_text(half, encoding="utf-8")
        assert export(session, root) == ([], ["GPB", "GPB"])
        check(finished)
        file.write_text(finished, encoding="utf-8")
        decisions, held = export(session, root)
    assert (len(decisions), held) == (2, [])


def test_another_extraction_of_the_same_report_has_another_fingerprint(session_factory):
    from storage.models import ExtractionRun

    with session_factory() as session:
        _report(session, "NJR", "a" * 64)
        run = session.query(ExtractionRun).one()
        before = rows_sha256(run)
        run.holdings[0].value = Decimal("12.500")
        assert rows_sha256(run) == before  # the same number
        run.holdings[0].weight = Decimal("0.25")
        changed = rows_sha256(run)
        assert changed != before
        run.holdings[0].quote = "başka satır"
        assert rows_sha256(run) not in (before, changed)


def test_the_committed_file_matches_the_corpus():
    decisions = json.loads((ROOT / "data/review_decisions.json").read_text(encoding="utf-8"))
    funds = fund_codes(ROOT)
    assert len(decisions) >= 16
    for d in decisions:
        assert funds[d["pdf_sha256"]] == d["fund_code"]
        assert d["note"] and d["created_by"]
        assert (d["row"] is None) == (d["row_no"] is None)
