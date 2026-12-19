"""Saved exposure results (#68, #93): one JSON document per result, next to the PDFs.

A result is always computed from today's state; a snapshot keeps one as it was, with everything it
used (runs, the reviewers' decisions on them, KAP sources, dates, settings, code version), so an
earlier result can still be inspected after a report is corrected or a value is fixed. Snapshots
are written once and never changed. Key: snapshots/<FUND>/<id>.json, where id sorts by time.
"""

from __future__ import annotations

import io
import json
import re
import secrets
from datetime import UTC, datetime
from typing import Any

from storage.objects import MissingObject, ObjectStore

PREFIX = "snapshots"
SNAPSHOT_ID = re.compile(r"^\d{8}T\d{12}Z-[0-9a-f]{6}$")


def _key(fund_code: str, snapshot_id: str) -> str:
    return f"{PREFIX}/{fund_code}/{snapshot_id}.json"


def new_id(now: datetime | None = None) -> str:
    """Sorts by time (to the microsecond); the random tail keeps two API processes apart."""
    moment = (now or datetime.now(UTC)).astimezone(UTC)
    return f"{moment:%Y%m%dT%H%M%S%fZ}-{secrets.token_hex(3)}"


def save(store: ObjectStore, fund_code: str, document: dict[str, Any]) -> str:
    """Write the snapshot; returns its id (also put into the document)."""
    snapshot_id = new_id()
    body = json.dumps({**document, "id": snapshot_id}, ensure_ascii=False, indent=1, default=str)
    store.put(_key(fund_code, snapshot_id), io.BytesIO(body.encode()), "application/json")
    return snapshot_id


def load(store: ObjectStore, fund_code: str, snapshot_id: str) -> dict[str, Any] | None:
    if not SNAPSHOT_ID.match(snapshot_id):
        return None
    try:
        body, _ = store.open(_key(fund_code, snapshot_id))
    except MissingObject:
        return None
    return json.loads(body.read())


def list_ids(store: ObjectStore, fund_code: str) -> list[str]:
    """The fund's snapshot ids, newest first."""
    prefix = f"{PREFIX}/{fund_code}/"
    ids = [key.removeprefix(prefix).removesuffix(".json") for key in store.keys(prefix)]
    return sorted((i for i in ids if SNAPSHOT_ID.match(i)), reverse=True)
