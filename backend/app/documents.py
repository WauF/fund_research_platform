"""Document API: upload (SHA-256 de-duplication), listing, lookup and the stored PDF."""

import hashlib
from collections.abc import Iterator
from datetime import date, datetime
from typing import Annotated, BinaryIO
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response, UploadFile, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from schemas.holding import Status
from storage import corrections, documents, extractions
from storage.db import get_session
from storage.models import Document, DocumentSource
from storage.objects import MissingObject, ObjectStore, get_object_store

router = APIRouter(prefix="/documents", tags=["documents"])

PDF_MAGIC = b"%PDF-"
# KAP serves report files as a Java-serialized byte[] (decision 0011): this fixed class header,
# the array length (4 bytes, big-endian), then the PDF itself. PDF readers skip it.
KAP_WRAPPER_HEADER = bytes.fromhex("aced0005757200025b42acf317f8060854e00200007870")
KAP_WRAPPER_SIZE = len(KAP_WRAPPER_HEADER) + 4
CHUNK_SIZE = 1024 * 1024


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    sha256: str
    original_filename: str
    size_bytes: int
    storage_key: str
    created_at: datetime
    # What the document is (#98): from its KAP listing, else from its latest extraction.
    fund_code: str | None = None
    period_end: date | None = None
    # The latest run's status after review; None: not extracted yet.
    latest_status: Status | None = None


class DocumentPage(BaseModel):
    items: list[DocumentOut]
    total: int
    limit: int
    offset: int


def _described(session: Session, document: Document) -> DocumentOut:
    """The document with its fund, period and latest status (#98)."""
    out = DocumentOut.model_validate(document)
    source = session.scalars(
        select(DocumentSource)
        .where(DocumentSource.document_id == document.id)
        .order_by(DocumentSource.published_at.desc())
    ).first()
    run = extractions.latest_run(session, document.id)
    record = None
    if run is not None:
        record = run.summary or (run.holdings[0] if run.holdings else None)
    out.fund_code = source.fund_code if source else (record.fund_code if record else None)
    out.period_end = source.period_end if source else (record.period_end if record else None)
    out.latest_status = corrections.effective_status(run) if run is not None else None
    return out


@router.get("")
def list_documents(
    session: Annotated[Session, Depends(get_session)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    fund_code: Annotated[str | None, Query(pattern=r"^[A-Z0-9]{2,6}$")] = None,
    needs_review: Annotated[
        bool, Query(description="Only documents whose latest run still needs review")
    ] = False,
) -> DocumentPage:
    """Uploaded documents, newest first, with their fund, period and latest status."""
    if fund_code is None and not needs_review:
        items, total = documents.list_documents(session, limit=limit, offset=offset)
        return DocumentPage(
            items=[_described(session, d) for d in items], total=total, limit=limit, offset=offset
        )
    # A filter on derived fields: the corpus is tens of documents, so filter them here.
    every, _ = documents.list_documents(session, limit=None, offset=0)
    described = [_described(session, d) for d in every]
    matching = [
        d
        for d in described
        if (fund_code is None or d.fund_code == fund_code)
        and (not needs_review or d.latest_status is Status.NEEDS_REVIEW)
    ]
    return DocumentPage(
        items=matching[offset : offset + limit], total=len(matching), limit=limit, offset=offset
    )


@router.get(
    "/{document_id}",
    responses={status.HTTP_404_NOT_FOUND: {"description": "No such document"}},
)
def get_document(
    document_id: int, session: Annotated[Session, Depends(get_session)]
) -> DocumentOut:
    document = documents.get_document(session, document_id)
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"document {document_id} not found")
    return DocumentOut.model_validate(document)


@router.get(
    "/{document_id}/pdf",
    response_class=StreamingResponse,
    responses={
        status.HTTP_200_OK: {"content": {"application/pdf": {}}, "description": "The PDF"},
        status.HTTP_404_NOT_FOUND: {"description": "No such document"},
    },
)
def get_pdf(
    document_id: int,
    session: Annotated[Session, Depends(get_session)],
    store: Annotated[ObjectStore, Depends(get_object_store)],
) -> StreamingResponse:
    """The document's PDF, streamed from object storage, for the review screen (REQ-10).

    A file in the KAP wrapper is served without it (decision 0011): the stored object stays as
    uploaded, so its hash still matches data/corpus.csv, but a client gets a strict PDF and does
    not have to rely on a reader skipping 27 bytes of Java serialization.
    """
    document = documents.get_document(session, document_id)
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"document {document_id} not found")
    try:
        body, size = store.open(document.storage_key)
    except MissingObject:
        # The row exists but the file does not: a storage fault, not a missing document.
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            f"the PDF of document {document_id} is missing from object storage",
        ) from None
    # Upload only stores a plain PDF or a whole wrapper around one, so the header is enough here.
    head = body.read(KAP_WRAPPER_SIZE)
    if head.startswith(KAP_WRAPPER_HEADER):
        head, size = b"", size - KAP_WRAPPER_SIZE

    def chunks() -> Iterator[bytes]:
        try:
            if head:
                yield head
            yield from body.iter_chunks(CHUNK_SIZE)
        finally:
            body.close()

    name = quote(document.original_filename)
    return StreamingResponse(
        chunks(),
        media_type="application/pdf",
        headers={
            "Content-Length": str(size),
            "Content-Disposition": (
                f"inline; filename=\"document-{document_id}.pdf\"; filename*=UTF-8''{name}"
            ),
        },
    )


def not_a_pdf() -> HTTPException:
    return HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "File is not a PDF")


def hash_pdf(stream: BinaryIO, max_bytes: int) -> tuple[str, int]:
    """Validate that the stream is a PDF within the size limit; return (sha256 hex, size).

    A PDF in the KAP wrapper is accepted as it is: the hash and the size are those of the file
    as uploaded, so they match data/corpus.csv (decision 0011).
    """
    head = stream.read(KAP_WRAPPER_SIZE + len(PDF_MAGIC))
    wrapped_length: int | None = None
    if not head.startswith(PDF_MAGIC):
        if not (
            head.startswith(KAP_WRAPPER_HEADER) and head[KAP_WRAPPER_SIZE:].startswith(PDF_MAGIC)
        ):
            raise not_a_pdf()
        wrapped_length = int.from_bytes(head[len(KAP_WRAPPER_HEADER) : KAP_WRAPPER_SIZE], "big")
    stream.seek(0)
    digest = hashlib.sha256()
    size = 0
    while chunk := stream.read(CHUNK_SIZE):
        size += len(chunk)
        if size > max_bytes:
            raise HTTPException(
                status.HTTP_413_CONTENT_TOO_LARGE, f"PDF is larger than {max_bytes} bytes"
            )
        digest.update(chunk)
    # The wrapper gives the PDF's length: a cut-off download does not match it.
    if wrapped_length is not None and wrapped_length != size - KAP_WRAPPER_SIZE:
        raise not_a_pdf()
    stream.seek(0)
    return digest.hexdigest(), size


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={status.HTTP_200_OK: {"model": DocumentOut, "description": "Already uploaded"}},
)
def upload_document(
    file: UploadFile,
    response: Response,
    session: Annotated[Session, Depends(get_session)],
    store: Annotated[ObjectStore, Depends(get_object_store)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> DocumentOut:
    """Upload a PDF, plain or in the KAP wrapper (decision 0011).

    201 if new; 200 with the existing record if the same content was seen.
    """
    sha256, size = hash_pdf(file.file, settings.max_upload_mb * 1024 * 1024)

    if existing := documents.get_by_sha256(session, sha256):
        response.status_code = status.HTTP_200_OK
        return DocumentOut.model_validate(existing)

    # Content-addressed key: a concurrent upload of the same file writes the same object,
    # so the object store never holds duplicates either.
    storage_key = f"pdfs/{sha256}.pdf"
    store.put(storage_key, file.file, "application/pdf")
    document, created = documents.add_document(
        session,
        sha256=sha256,
        original_filename=(file.filename or "document.pdf")[:255],
        size_bytes=size,
        storage_key=storage_key,
    )
    if not created:
        response.status_code = status.HTTP_200_OK
    return DocumentOut.model_validate(document)
