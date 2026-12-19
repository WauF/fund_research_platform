"""/documents: upload + SHA-256 de-duplication, listing and lookup.

Fixtures (SQLite in memory, moto S3 mock): tests/conftest.py.
"""

import hashlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.documents import KAP_WRAPPER_HEADER, KAP_WRAPPER_SIZE
from storage import documents
from storage.models import Document
from tests.conftest import BUCKET


def make_pdf(text: str) -> bytes:
    """Smallest byte string the endpoint accepts as a PDF; content varies with text."""
    return b"%PDF-1.4\n% " + text.encode() + b"\n%%EOF\n"


def upload(client: TestClient, content: bytes, filename: str = "report.pdf"):
    return client.post("/documents", files={"file": (filename, content, "application/pdf")})


def count_documents(session_factory: sessionmaker[Session]) -> int:
    with session_factory() as session:
        return session.scalar(select(func.count()).select_from(Document))


def stored_keys(s3) -> list[str]:
    return [obj["Key"] for obj in s3.list_objects_v2(Bucket=BUCKET).get("Contents", [])]


def test_upload_stores_pdf_and_creates_record(client, session_factory, s3) -> None:
    pdf = make_pdf("irf-2026-09")

    response = upload(client, pdf)

    assert response.status_code == 201
    body = response.json()
    sha256 = hashlib.sha256(pdf).hexdigest()
    assert body["sha256"] == sha256
    assert body["size_bytes"] == len(pdf)
    assert body["original_filename"] == "report.pdf"
    assert body["storage_key"] == f"pdfs/{sha256}.pdf"
    assert s3.get_object(Bucket=BUCKET, Key=body["storage_key"])["Body"].read() == pdf
    assert count_documents(session_factory) == 1


def test_same_pdf_twice_gives_one_record(client, session_factory, s3) -> None:
    pdf = make_pdf("irf-2026-09")

    first = upload(client, pdf, "IRF_Eylul.pdf")
    # Same bytes under another name is still the same document.
    second = upload(client, pdf, "copy.pdf")

    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json() == first.json()
    assert count_documents(session_factory) == 1
    assert len(stored_keys(s3)) == 1


def test_different_pdfs_give_separate_records(client, session_factory, s3) -> None:
    a = upload(client, make_pdf("irf"))
    b = upload(client, make_pdf("tji"))

    assert a.status_code == b.status_code == 201
    assert a.json()["id"] != b.json()["id"]
    assert count_documents(session_factory) == 2
    assert len(stored_keys(s3)) == 2


def test_non_pdf_is_rejected(client, session_factory, s3) -> None:
    response = upload(client, b"hello, not a pdf", "notes.pdf")

    assert response.status_code == 415
    assert count_documents(session_factory) == 0
    assert stored_keys(s3) == []


def kap_wrap(payload: bytes) -> bytes:
    """A file as KAP serves it: a Java-serialized byte[] around the PDF (decision 0011)."""
    return KAP_WRAPPER_HEADER + len(payload).to_bytes(4, "big") + payload


def test_kap_wrapped_pdf_is_stored_as_uploaded(client, session_factory, s3) -> None:
    wrapped = kap_wrap(make_pdf("gtm-2026-09"))

    response = upload(client, wrapped, "GTM_308.pdf")

    assert response.status_code == 201
    body = response.json()
    # The hash and the size are those of the uploaded file, as in data/corpus.csv.
    sha256 = hashlib.sha256(wrapped).hexdigest()
    assert body["sha256"] == sha256
    assert body["size_bytes"] == len(wrapped)
    assert s3.get_object(Bucket=BUCKET, Key=body["storage_key"])["Body"].read() == wrapped
    assert count_documents(session_factory) == 1


def test_kap_wrapper_header_matches_the_corpus() -> None:
    # Every KAP file in data/raw/ starts with this header (checked on all 58 in October 2026).
    raw = Path(__file__).resolve().parents[2] / "data" / "raw" / "GTM" / "GTM_2026-09.pdf"
    if not raw.exists():
        pytest.skip("data/raw/ is not in this checkout")
    content = raw.read_bytes()

    assert content.startswith(KAP_WRAPPER_HEADER)
    assert content[KAP_WRAPPER_SIZE:].startswith(b"%PDF-")


def test_kap_wrapper_without_pdf_is_rejected(client, session_factory, s3) -> None:
    response = upload(client, kap_wrap(b"hello, not a pdf"), "notes.pdf")

    assert response.status_code == 415
    assert count_documents(session_factory) == 0
    assert stored_keys(s3) == []


def test_cut_off_kap_download_is_rejected(client, session_factory, s3) -> None:
    # The length in the wrapper says more bytes than the file has.
    response = upload(client, kap_wrap(make_pdf("gtm-2026-09"))[:-4], "GTM_308.pdf")

    assert response.status_code == 415
    assert count_documents(session_factory) == 0
    assert stored_keys(s3) == []


def test_too_large_pdf_is_rejected(client, session_factory, s3) -> None:
    # max_upload_mb=1 in the client fixture.
    response = upload(client, make_pdf("x" * (1024 * 1024)))

    assert response.status_code == 413
    assert count_documents(session_factory) == 0
    assert stored_keys(s3) == []


def test_add_document_returns_existing_row_on_race(session_factory, monkeypatch) -> None:
    """Two uploads both miss the lookup; the losing insert must return the winner's row."""
    fields = {
        "sha256": "a" * 64,
        "original_filename": "a.pdf",
        "size_bytes": 1,
        "storage_key": f"pdfs/{'a' * 64}.pdf",
    }
    with session_factory() as session:
        winner, created = documents.add_document(session, **fields)
        assert created

    # The loser's pre-insert lookup ran before the winner committed, so it saw nothing.
    real_lookup = documents.get_by_sha256
    calls = iter([None])
    monkeypatch.setattr(documents, "get_by_sha256", lambda *args: next(calls, real_lookup(*args)))

    with session_factory() as session:
        loser, created = documents.add_document(session, **fields)

    assert not created
    assert loser.id == winner.id
    assert count_documents(session_factory) == 1


def test_list_documents_newest_first_with_paging(client) -> None:
    ids = [upload(client, make_pdf(code)).json()["id"] for code in ("irf", "tji", "tej")]

    page = client.get("/documents", params={"limit": 2})
    rest = client.get("/documents", params={"limit": 2, "offset": 2})

    assert page.status_code == 200
    assert [d["id"] for d in page.json()["items"]] == ids[::-1][:2]
    assert page.json()["total"] == 3
    assert [d["id"] for d in rest.json()["items"]] == ids[:1]


def test_list_documents_rejects_bad_paging(client) -> None:
    assert client.get("/documents", params={"limit": 0}).status_code == 422
    assert client.get("/documents", params={"limit": 201}).status_code == 422
    assert client.get("/documents", params={"offset": -1}).status_code == 422


def test_get_document(client) -> None:
    created = upload(client, make_pdf("irf")).json()

    assert client.get(f"/documents/{created['id']}").json() == created
    assert client.get("/documents/999").status_code == 404


# --- GET /documents/{id}/pdf (REQ-10) ------------------------------------------------------------


def test_pdf_is_served_as_stored(client) -> None:
    content = make_pdf("irf-2026-09")
    created = upload(client, content, "IRF_2026-09.pdf").json()

    response = client.get(f"/documents/{created['id']}/pdf")

    assert response.status_code == 200
    assert response.content == content
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-length"] == str(len(content))
    assert response.headers["content-disposition"] == (
        f"inline; filename=\"document-{created['id']}.pdf\"; filename*=UTF-8''IRF_2026-09.pdf"
    )


def test_kap_wrapped_pdf_is_served_without_the_wrapper(client, s3) -> None:
    pdf = make_pdf("gtm-2026-09")
    created = upload(client, kap_wrap(pdf), "GTM_2026-09.pdf").json()

    response = client.get(f"/documents/{created['id']}/pdf")

    assert response.status_code == 200
    assert response.content == pdf  # a strict PDF: starts with %PDF-
    assert response.headers["content-length"] == str(len(pdf))
    # The stored object is not changed: its hash still matches data/corpus.csv (decision 0011).
    stored = s3.get_object(Bucket=BUCKET, Key=created["storage_key"])["Body"].read()
    assert hashlib.sha256(stored).hexdigest() == created["sha256"]


def test_large_wrapped_pdf_is_streamed_whole(client, session_factory, s3) -> None:
    # Larger than the 1 MiB chunk and than the test upload limit, so stored directly.
    pdf = make_pdf("x" * (2 * 1024 * 1024 + 123))
    wrapped = kap_wrap(pdf)
    key = f"pdfs/{hashlib.sha256(wrapped).hexdigest()}.pdf"
    s3.put_object(Bucket=BUCKET, Key=key, Body=wrapped)
    with session_factory() as session:
        document, _ = documents.add_document(
            session,
            sha256=hashlib.sha256(wrapped).hexdigest(),
            original_filename="PPI_2026-09.pdf",
            size_bytes=len(wrapped),
            storage_key=key,
        )

    response = client.get(f"/documents/{document.id}/pdf")

    assert response.status_code == 200
    assert response.content == pdf


def test_turkish_filename_is_encoded(client) -> None:
    created = upload(client, make_pdf("iş"), "İş Portföy_2026-09.pdf").json()

    disposition = client.get(f"/documents/{created['id']}/pdf").headers["content-disposition"]

    assert disposition.endswith("filename*=UTF-8''%C4%B0%C5%9F%20Portf%C3%B6y_2026-09.pdf")


def test_pdf_of_unknown_document_is_404(client) -> None:
    response = client.get("/documents/999/pdf")

    assert response.status_code == 404
    assert response.json()["detail"] == "document 999 not found"


def test_pdf_missing_from_storage_is_a_server_error(client, s3) -> None:
    created = upload(client, make_pdf("lost")).json()
    s3.delete_object(Bucket=BUCKET, Key=created["storage_key"])

    response = client.get(f"/documents/{created['id']}/pdf")

    assert response.status_code == 500
    assert "missing from object storage" in response.json()["detail"]


def test_the_list_says_each_documents_fund_period_and_status(client, session_factory) -> None:
    """#98: the document list shows fund and period, and can show only what needs review."""
    from datetime import date
    from decimal import Decimal
    from uuid import uuid4

    from schemas.holding import AssetType, Holding, ReportKind, WeightBasis
    from storage import documents, extractions

    def report(session, code: str, marker: str, issues: list[dict]) -> int:
        document, _ = documents.add_document(
            session, sha256=marker * 64, original_filename=f"{code}.pdf", size_bytes=1,
            storage_key=marker,
        )  # fmt: skip
        run_id = uuid4()
        row = Holding(
            fund_code=code, period_start=date(2026, 9, 1), period_end=date(2026, 9, 30),
            report_kind=ReportKind.MONTHLY, page=1, quote="q", extraction_run_id=run_id, row_no=1,
            name="Varlık", asset_type=AssetType.OTHER, value=Decimal(1), weight=Decimal(1),
            weight_basis=WeightBasis.TOTAL,
        )  # fmt: skip
        extractions.save_extraction_run(
            session, run_id=run_id, document_id=document.id, model="baseline", holdings=[row],
            summary=None, issues=issues,
        )  # fmt: skip
        return document.id

    with session_factory() as session:
        clean = report(session, "AAA", "1", [])
        flagged = report(session, "BBB", "2", [{"code": "x", "message": "y", "row_no": 1}])
        documents.add_document(
            session, sha256="3" * 64, original_filename="new.pdf", size_bytes=1, storage_key="3"
        )

    every = client.get("/documents").json()
    review = client.get("/documents", params={"needs_review": True}).json()
    one_fund = client.get("/documents", params={"fund_code": "AAA"}).json()

    described = {
        d["id"]: (d["fund_code"], d["period_end"], d["latest_status"]) for d in every["items"]
    }
    assert described[clean] == ("AAA", "2026-09-30", "ok")
    assert described[flagged] == ("BBB", "2026-09-30", "needs_review")
    assert (None, None, None) in described.values()  # not extracted yet
    assert [d["id"] for d in review["items"]] == [flagged] and review["total"] == 1
    assert [d["id"] for d in one_fund["items"]] == [clean]
