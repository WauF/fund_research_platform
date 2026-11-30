"""Corrections and resolutions (#33): kept apart from the extraction, applied in the effective view.

Cases from the corpus: BGP 263 and TPC 6 are KAP's own misprints on rows whose stored values are
right (resolve the row); ZBJ and EIB have report-level flags (resolve the report). Records here are
the IRF rows of tests/test_extractions.py.
"""

from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select

from schemas.holding import Status
from storage import corrections, extractions
from storage.models import Correction, CorrectionField, HoldingRow
from tests.test_extractions import document_id, holding, save, session, summary  # noqa: F401

ROW_ISSUE = {"code": "weight_value_mismatch", "message": "weight 0.0605 ...", "row_no": 1}
REPORT_ISSUE = {"code": "weight_total", "message": "weights add up to 97,82 %", "row_no": None}
WHO = {"note": "KAP basım hatası: saklanan FTD değerle tutarlı", "created_by": "Ahmet Emre"}


def flagged_run(session, document_id, issues, flagged_rows=(1,), report_level=False):  # noqa: F811
    run_id = uuid4()
    rows = [
        holding(
            run_id, n, status=Status.NEEDS_REVIEW if report_level or n in flagged_rows else "ok"
        )
        for n in (1, 2)
    ]
    status = Status.NEEDS_REVIEW if report_level else Status.OK
    return save(
        session,
        document_id,
        run_id,
        holdings=rows,
        summary=summary(run_id, status=status),
        issues=issues,
    )


def base(document_id, run) -> str:  # noqa: F811
    return f"/documents/{document_id}/runs/{run.id}"


# --- effective state ------------------------------------------------------------------------------


def test_resolving_a_row_makes_the_run_ok_for_look_through(session, document_id) -> None:  # noqa: F811
    run = flagged_run(session, document_id, [ROW_ISSUE])
    assert extractions.latest_run(session, document_id, only_ok=True) is None

    corrections.add_resolution(session, run, 1, **WHO)

    assert extractions.latest_run(session, document_id, only_ok=True).id == run.id
    view = corrections.effective_run(run)
    assert view.status is Status.OK
    assert view.open_issues == []
    assert [h.status for h in view.holdings] == [Status.OK, Status.OK]
    # The extraction itself is untouched: evaluation keeps scoring what was extracted.
    session.expire_all()
    assert run.status is Status.NEEDS_REVIEW
    assert run.issues == [ROW_ISSUE]
    assert session.scalars(select(HoldingRow.status).order_by(HoldingRow.row_no)).all() == [
        Status.NEEDS_REVIEW,
        Status.OK,
    ]


def test_a_report_level_issue_needs_a_report_resolution(session, document_id) -> None:  # noqa: F811
    run = flagged_run(session, document_id, [REPORT_ISSUE], report_level=True)

    corrections.add_resolution(session, run, 1, **WHO)  # resolving one row is not enough
    assert corrections.effective_status(run) is Status.NEEDS_REVIEW

    corrections.add_resolution(session, run, None, **WHO)
    view = corrections.effective_run(run)
    assert view.status is Status.OK
    assert view.summary.status is Status.OK
    assert all(h.status is Status.OK for h in view.holdings)


def test_row_and_report_issues_both_need_review(session, document_id) -> None:  # noqa: F811
    run = flagged_run(session, document_id, [ROW_ISSUE, REPORT_ISSUE], report_level=True)

    corrections.add_resolution(session, run, None, **WHO)
    view = corrections.effective_run(run)
    assert view.status is Status.NEEDS_REVIEW
    assert view.open_issues == [ROW_ISSUE]
    assert [h.status for h in view.holdings] == [Status.NEEDS_REVIEW, Status.OK]

    corrections.add_resolution(session, run, 1, **WHO)
    assert corrections.effective_status(run) is Status.OK


def test_a_field_correction_is_applied_and_reviews_the_row(session, document_id) -> None:  # noqa: F811
    run = flagged_run(session, document_id, [ROW_ISSUE])

    first = corrections.add_correction(session, run, 1, CorrectionField.WEIGHT, "0.1200", **WHO)
    second = corrections.add_correction(session, run, 1, CorrectionField.WEIGHT, "0.1201", **WHO)

    assert (first.old_value, first.new_value) == ("0.1202", "0.12")
    assert (second.old_value, second.new_value) == ("0.12", "0.1201")  # the latest one wins
    view = corrections.effective_run(run)
    assert view.holdings[0].weight == Decimal("0.1201")
    assert view.status is Status.OK
    assert session.get(HoldingRow, run.holdings[0].id).weight == Decimal("0.1202")


def test_a_newer_flagged_run_is_skipped_until_it_is_resolved(session, document_id) -> None:  # noqa: F811
    older = save(session, document_id)
    newer = flagged_run(session, document_id, [ROW_ISSUE])
    assert extractions.latest_run(session, document_id, only_ok=True).id == older.id

    corrections.add_resolution(session, newer, 1, **WHO)

    assert extractions.latest_run(session, document_id, only_ok=True).id == newer.id


def test_an_unexplained_flag_needs_a_decision_on_that_row(session, document_id) -> None:  # noqa: F811
    # Row 2 is flagged, but no issue names it and the report has no report-level issue: resolving
    # row 1 doesn't clear it; only a decision on row 2 itself does.
    run = flagged_run(session, document_id, [ROW_ISSUE], flagged_rows=(1, 2))
    corrections.add_resolution(session, run, 1, **WHO)
    assert corrections.effective_status(run) is Status.NEEDS_REVIEW
    corrections.add_resolution(session, run, 2, **WHO)
    assert corrections.effective_status(run) is Status.OK


BASIS_ISSUE = {
    "code": "weight_basis_unknown",
    "message": "weights not converted to the total basis",
    "row_no": None,
}


def test_weights_on_an_unknown_basis_can_not_be_reviewed_away(session, document_id) -> None:  # noqa: F811
    # ZBJ before decision 0013: a report-level resolution must not send weights of an unknown basis
    # to look-through, where they would be mixed with FTD weights.
    run_id = uuid4()
    rows = [holding(run_id, n, weight_basis="unknown") for n in (1, 2)]
    run = save(
        session,
        document_id,
        run_id,
        holdings=rows,
        summary=summary(run_id, status=Status.NEEDS_REVIEW),
        issues=[REPORT_ISSUE, BASIS_ISSUE],
    )

    corrections.add_resolution(session, run, None, **WHO)  # clears weight_total only

    view = corrections.effective_run(run)
    assert view.status is Status.NEEDS_REVIEW
    assert view.open_issues == [BASIS_ISSUE]
    assert extractions.latest_run(session, document_id, only_ok=True) is None


def test_an_unknown_basis_alone_can_not_be_resolved(session, document_id) -> None:  # noqa: F811
    run = flagged_run(session, document_id, [BASIS_ISSUE], report_level=True)
    with pytest.raises(corrections.NothingToResolve, match="weight_basis_unknown"):
        corrections.add_resolution(session, run, None, **WHO)


def test_deleting_a_run_deletes_its_corrections(session, document_id) -> None:  # noqa: F811
    run = flagged_run(session, document_id, [ROW_ISSUE])
    corrections.add_resolution(session, run, 1, **WHO)
    session.delete(run)
    session.commit()
    assert session.scalars(select(Correction)).all() == []


# --- API ------------------------------------------------------------------------------------------


def test_resolve_a_row_through_the_api(client, session, document_id) -> None:  # noqa: F811
    run = flagged_run(session, document_id, [ROW_ISSUE])

    response = client.post(f"{base(document_id, run)}/holdings/1/resolutions", json=WHO)

    assert response.status_code == 201
    body = response.json()
    assert (body["row_no"], body["field"], body["old_value"], body["new_value"]) == (
        1,
        None,
        None,
        None,
    )
    assert (body["note"], body["created_by"]) == (WHO["note"], WHO["created_by"])
    listed = client.get(f"{base(document_id, run)}/corrections").json()
    assert [c["id"] for c in listed] == [body["id"]]
    holdings = client.get(f"/documents/{document_id}/holdings", params={"only_ok": True}).json()
    assert holdings["run"]["status"] == "needs_review"  # what validation said
    assert holdings["run"]["effective_status"] == "ok"  # after review


def test_correct_a_field_through_the_api(client, session, document_id) -> None:  # noqa: F811
    run = flagged_run(session, document_id, [ROW_ISSUE])

    response = client.post(
        f"{base(document_id, run)}/holdings/1/corrections",
        json={"field": "value", "value": "40073740.00", **WHO},
    )

    assert response.status_code == 201
    assert (response.json()["old_value"], response.json()["new_value"]) == (
        "40073740.62",
        "40073740",
    )
    url = f"/documents/{document_id}/holdings"
    raw = client.get(url, params={"run_id": str(run.id)}).json()
    effective = client.get(url, params={"run_id": str(run.id), "effective": True}).json()
    assert raw["holdings"][0]["value"] == "40073740.62"
    assert raw["holdings"][0]["status"] == "needs_review"
    assert effective["holdings"][0]["value"] == "40073740"
    assert effective["holdings"][0]["status"] == "ok"
    assert effective["holdings"][0]["weight"] == "0.1202"  # unchanged, without column padding
    assert effective["summary"]["total_value"] == "378395976.36"


def test_resolve_the_report_through_the_api(client, session, document_id) -> None:  # noqa: F811
    run = flagged_run(session, document_id, [REPORT_ISSUE], report_level=True)
    response = client.post(f"{base(document_id, run)}/resolutions", json=WHO)
    assert response.status_code == 201
    assert response.json()["row_no"] is None
    runs = client.get(f"/documents/{document_id}/runs").json()
    assert runs[0]["effective_status"] == "ok"


@pytest.mark.parametrize(
    "path,payload,code",
    [
        ("holdings/9/corrections", {"field": "weight", "value": "0.1"}, 404),
        ("holdings/9/resolutions", {}, 404),
        ("holdings/2/resolutions", {}, 409),  # row 2 has no issue
        ("resolutions", {}, 409),  # no report-level issue
        ("holdings/1/corrections", {"field": "weight", "value": "2"}, 422),  # not a fraction
        ("holdings/1/corrections", {"field": "value", "value": "1.234,56"}, 422),  # tr format
        ("holdings/1/corrections", {"field": "isin", "value": "TRYAKPO00626"}, 422),  # check digit
        ("holdings/1/corrections", {"field": "asset_type", "value": "stock"}, 422),
        ("holdings/1/corrections", {"field": "name", "value": "x"}, 422),  # not correctable
    ],
)
def test_invalid_requests_are_refused(client, session, document_id, path, payload, code) -> None:  # noqa: F811
    run = flagged_run(session, document_id, [ROW_ISSUE])
    response = client.post(f"{base(document_id, run)}/{path}", json={**payload, **WHO})
    assert response.status_code == code, response.json()
    assert corrections.list_corrections(session, run.id) == []


def test_held_fund_code_only_on_fund_rows(client, session, document_id) -> None:  # noqa: F811
    run = flagged_run(session, document_id, [ROW_ISSUE])
    url = f"{base(document_id, run)}/holdings/1/corrections"
    to_equity = {"field": "asset_type", "value": "equity", **WHO}
    # Row 1 is a fund with held_fund_code BGP: an equity can't keep a fund code.
    assert client.post(url, json=to_equity).status_code == 422


@pytest.mark.parametrize("missing", ["note", "created_by"])
def test_a_review_needs_a_note_and_a_name(client, session, document_id, missing) -> None:  # noqa: F811
    run = flagged_run(session, document_id, [ROW_ISSUE])
    payload = {k: v for k, v in WHO.items() if k != missing}
    response = client.post(f"{base(document_id, run)}/holdings/1/resolutions", json=payload)
    assert response.status_code == 422


def test_a_run_of_another_document_is_not_found(client, session, document_id) -> None:  # noqa: F811
    run = flagged_run(session, document_id, [ROW_ISSUE])
    response = client.post(f"/documents/{document_id + 1}/runs/{run.id}/resolutions", json=WHO)
    assert response.status_code == 404
