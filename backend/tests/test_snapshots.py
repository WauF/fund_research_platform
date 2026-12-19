"""Saved results (#93): what a result used is kept with it, and it doesn't change afterwards."""

from datetime import date

import pytest

from schemas.holding import AssetType
from storage import corrections
from storage.models import CorrectionField
from tests.test_exposure_api import _save

WHO = {"note": "TPC 6 düzeltilmeden önce", "created_by": "Ahmet"}


@pytest.fixture
def session(session_factory):
    with session_factory() as value:
        yield value


def _fund(session):
    return _save(
        session,
        "FS",
        date(2026, 9, 30),
        [
            {
                "name": "ASELSAN",
                "asset_type": AssetType.EQUITY,
                "isin": "TRAASELS91H2",
                "weight": "0.6",
            },
            {"name": "Diğer", "asset_type": AssetType.OTHER, "weight": "0.4"},
        ],
        "s",
        issues=[{"code": "weight_value_mismatch", "message": "review", "row_no": 1}],
    )


def test_a_snapshot_keeps_the_result_and_what_it_used(client, session) -> None:
    run = _fund(session)
    corrections.add_resolution(session, run, 1, note="PDF böyle", created_by="Akif")

    saved = client.post("/funds/FS/snapshots", json={**WHO, "as_of": "2026-10-01"})

    assert saved.status_code == 201
    body = saved.json()
    assert body["fund_code"] == "FS" and body["note"] == WHO["note"]
    assert body["as_of"] == "2026-10-01" and body["reference_date"] == "2026-09-30"
    assert body["code_version"] == "dev"
    assert body["result"]["params"]["as_of"] == "2026-10-01"
    (used,) = body["runs"]
    assert used["extraction_run_id"] == str(run.id)
    assert used["pdf_sha256"] == "s" * 64 and used["model"] == "baseline"
    assert [d["note"] for d in used["decisions"]] == ["PDF böyle"]
    assert client.get(f"/funds/FS/snapshots/{body['id']}").json() == body


def test_correct_a_value_recompute_and_compare_before_and_after(client, session) -> None:
    """The demo case: the earlier result is still there, unchanged, next to the new one."""
    run = _fund(session)
    corrections.add_resolution(session, run, 1, note="PDF böyle", created_by="Akif")
    before = client.post("/funds/FS/snapshots", json=WHO).json()

    corrections.add_correction(
        session, run, 2, CorrectionField.WEIGHT, "0.3", note="PDF'te 30", created_by="Akif"
    )
    after = client.post("/funds/FS/snapshots", json={**WHO, "note": "sonra"}).json()

    weight = lambda snap: {r["key"]: r["weight"] for r in snap["result"]["exposures"]}  # noqa: E731
    assert weight(before)["NAME:DIĞER"] == pytest.approx(0.4)
    assert weight(after)["NAME:DIĞER"] == pytest.approx(0.3)
    assert len(after["runs"][0]["decisions"]) == 2
    reread = client.get(f"/funds/FS/snapshots/{before['id']}").json()
    assert weight(reread)["NAME:DIĞER"] == pytest.approx(0.4)  # not recomputed
    listed = client.get("/funds/FS/snapshots").json()
    assert [s["id"] for s in listed] == [after["id"], before["id"]]  # newest first
    assert listed[0]["note"] == "sonra" and "result" not in listed[0]


def test_missing_results_and_snapshots(client, session) -> None:
    assert client.post("/funds/ZZ/snapshots", json=WHO).status_code == 404
    assert client.get("/funds/ZZ/snapshots").json() == []
    assert client.get("/funds/FS/snapshots/20261219T120000000000Z-abcdef").status_code == 404
    assert client.get("/funds/FS/snapshots/..%2F..%2Fpdfs").status_code == 404
    short = client.post("/funds/FS/snapshots", json={"note": "x", "created_by": "A"})
    assert short.status_code == 422
