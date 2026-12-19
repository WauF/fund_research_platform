"""DB'deki başarılı extraction run'larından üretilen exposure HTTP API'si."""

from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session, sessionmaker

from schemas.holding import AssetType, Holding, ReportKind, ReportSummary, Status, WeightBasis
from storage import corrections, documents, extractions
from storage.models import CorrectionField


def _document(session: Session, code: str, marker: str) -> int:
    document, _ = documents.add_document(
        session,
        sha256=marker * 64,
        original_filename=f"{code}_2026-09.pdf",
        size_bytes=1,
        storage_key=f"pdfs/{marker * 64}.pdf",
    )
    return document.id


def _holding(
    run_id: UUID,
    fund_code: str,
    period_end: date,
    row_no: int,
    name: str,
    asset_type: AssetType,
    weight: str,
    *,
    isin: str | None = None,
    held_fund_code: str | None = None,
    currency: str = "TRY",
) -> Holding:
    return Holding(
        fund_code=fund_code,
        period_start=period_end.replace(day=1),
        period_end=period_end,
        report_kind=ReportKind.MONTHLY,
        page=1,
        quote=f"{name} fixture satırı",
        extraction_run_id=run_id,
        row_no=row_no,
        name=name,
        asset_type=asset_type,
        isin=isin,
        held_fund_code=held_fund_code,
        value=Decimal("1"),
        currency=currency,
        weight=Decimal(weight),
        weight_basis=WeightBasis.TOTAL,
    )


def _save(
    session: Session,
    code: str,
    period_end: date,
    rows: list[dict],
    marker: str,
    *,
    issues: list[dict] | None = None,
    summary_values: tuple[str, str] | None = None,
):
    run_id = uuid4()
    holdings = [
        _holding(run_id, code, period_end, row_no, **fields)
        for row_no, fields in enumerate(rows, start=1)
    ]
    summary = None
    if summary_values:
        portfolio_value, total_value = summary_values
        summary = ReportSummary(
            fund_code=code,
            period_start=period_end.replace(day=1),
            period_end=period_end,
            report_kind=ReportKind.MONTHLY,
            page=2,
            quote="Fon toplam değer tablosu",
            extraction_run_id=run_id,
            portfolio_value=Decimal(portfolio_value),
            total_value=Decimal(total_value),
        )
    return extractions.save_extraction_run(
        session,
        run_id=run_id,
        document_id=_document(session, code, marker),
        model="baseline",
        holdings=holdings,
        summary=summary,
        issues=issues or [],
    )


@pytest.fixture
def session(session_factory: sessionmaker[Session]):
    with session_factory() as value:
        yield value


def _seed_three_funds(session: Session) -> None:
    _save(
        session,
        "FA",
        date(2026, 9, 30),
        [
            {
                "name": "Fon B",
                "asset_type": AssetType.FUND,
                "held_fund_code": "FB",
                "weight": "0.4",
            },
            {
                "name": "ASELSAN",
                "asset_type": AssetType.EQUITY,
                "isin": "TRAASELS91H2",
                "weight": "0.4",
            },
            {
                "name": "A Bankası Vadeli Mevduat",
                "asset_type": AssetType.DEPOSIT,
                "weight": "0.1",
            },
            {
                "name": "VİOP Nakit Teminatı",
                "asset_type": AssetType.CASH,
                "weight": "0.1",
            },
        ],
        "a",
    )
    _save(
        session,
        "FB",
        date(2026, 9, 29),
        [
            {
                "name": "ASELSAN ELEKTRONİK",
                "asset_type": AssetType.EQUITY,
                "isin": "TRAASELS91H2",
                "weight": "0.5",
            },
            {
                "name": "Hazine ve Maliye Bakanlığı",
                "asset_type": AssetType.BOND,
                "isin": "TRT061228T16",
                "weight": "0.5",
            },
        ],
        "b",
    )
    _save(
        session,
        "FC",
        date(2026, 9, 30),
        [
            {
                "name": "ASELSAN",
                "asset_type": AssetType.EQUITY,
                "isin": "TRAASELS91H2",
                "weight": "0.5",
            },
            {
                "name": "C Bankası Vadeli Mevduat",
                "asset_type": AssetType.DEPOSIT,
                "weight": "0.5",
            },
        ],
        "c",
    )


def test_exposure_api_opens_subfund_and_returns_analytics(client, session) -> None:
    _seed_three_funds(session)

    response = client.get(
        "/funds/FA/exposure", params={"include_graph": True, "compare_with": "FC"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["weight_basis"] == "total"
    assert body["total"] == pytest.approx(1.0)
    assert body["coverage"] == pytest.approx(1.0)
    weights = {row["key"]: row["weight"] for row in body["exposures"]}
    assert weights == pytest.approx(
        {"ISIN:TRAASELS91H2": 0.6, "ISIN:TRT061228T16": 0.2, "CASH:TRY": 0.2}
    )
    labels = {row["key"]: row["label"] for row in body["exposures"]}
    assert labels["CASH:TRY"] == "Nakit ve mevduat (TRY)"
    assert labels["ISIN:TRT061228T16"] == "TRT061228T16"
    assert [row["fund_code"] for row in body["inputs"]] == ["FA", "FB"]
    assert body["analytics"]["method_comparison"]["matches"] is True
    assert body["analytics"]["method_comparison"]["max_abs_difference"] <= 1e-9
    assert body["analytics"]["hhi"] == pytest.approx(
        {"direct": 0.36, "lookthrough": 0.44, "change": 0.08}
    )
    assert body["overlap"]["fund_code"] == "FC"
    assert body["overlap"]["score"] == pytest.approx(0.7)
    assert body["graph"]["nodes"]
    assert body["graph"]["edges"]


def test_subfund_report_closest_to_root_date_is_selected(client, session) -> None:
    _save(
        session,
        "FA",
        date(2026, 9, 30),
        [
            {
                "name": "Fon B",
                "asset_type": AssetType.FUND,
                "held_fund_code": "FB",
                "weight": "1",
            }
        ],
        "d",
    )
    _save(
        session,
        "FB",
        date(2026, 9, 1),
        [
            {
                "name": "Eski varlık",
                "asset_type": AssetType.OTHER,
                "weight": "1",
            }
        ],
        "e",
    )
    newest = _save(
        session,
        "FB",
        date(2026, 10, 2),
        [
            {
                "name": "Yakın varlık",
                "asset_type": AssetType.OTHER,
                "weight": "1",
            }
        ],
        "f",
    )

    body = client.get("/funds/FA/exposure").json()

    selected = next(row for row in body["inputs"] if row["fund_code"] == "FB")
    assert selected["period_end"] == "2026-10-02"
    assert selected["extraction_run_id"] == str(newest.id)
    assert {row["key"] for row in body["exposures"]} == {"NAME:YAKIN VARLIK"}
    assert body["graph"] is None


def test_only_successful_runs_are_used_and_missing_root_is_404(client, session) -> None:
    _save(
        session,
        "FA",
        date(2026, 9, 30),
        [
            {
                "name": "Doğrulanmış",
                "asset_type": AssetType.OTHER,
                "weight": "1",
            }
        ],
        "g",
    )
    _save(
        session,
        "FA",
        date(2026, 10, 31),
        [
            {
                "name": "İnceleme bekliyor",
                "asset_type": AssetType.OTHER,
                "weight": "1",
            }
        ],
        "h",
        issues=[{"code": "fixture", "message": "review"}],
    )
    _save(
        session,
        "FX",
        date(2026, 9, 30),
        [
            {
                "name": "Sorunlu",
                "asset_type": AssetType.OTHER,
                "weight": "1",
            }
        ],
        "i",
        issues=[{"code": "fixture", "message": "review"}],
    )

    body = client.get("/funds/FA/exposure").json()

    assert body["reference_date"] == "2026-09-30"
    assert body["exposures"][0]["key"] == "NAME:DOĞRULANMIŞ"
    missing = client.get("/funds/FX/exposure")
    assert missing.status_code == 404
    assert "başarılı extraction run" in missing.json()["detail"]


def test_missing_comparison_report_keeps_root_exposure_available(client, session) -> None:
    _save(
        session,
        "FA",
        date(2026, 9, 30),
        [{"name": "Kök varlık", "asset_type": AssetType.OTHER, "weight": "1"}],
        "l",
    )

    _save(
        session,
        "FB",
        date(2026, 9, 30),
        [{"name": "Sorunlu", "asset_type": AssetType.OTHER, "weight": "1"}],
        "q",
        issues=[{"code": "fixture", "message": "review"}],
    )

    response = client.get("/funds/FA/exposure", params={"compare_with": "FB"})

    assert response.status_code == 200
    body = response.json()
    assert body["root_fund"] == "FA"
    assert body["overlap"] is None
    assert body["warnings"] == [
        "FB için inceleme sonrası başarılı rapor yok; overlap hesaplanamadı."
    ]


def test_unknown_comparison_fund_says_the_code_has_no_reports(client, session) -> None:
    _save(
        session,
        "FA",
        date(2026, 9, 30),
        [{"name": "Kök varlık", "asset_type": AssetType.OTHER, "weight": "1"}],
        "r",
    )

    response = client.get("/funds/FA/exposure", params={"compare_with": "ZZZ"})

    assert response.status_code == 200
    body = response.json()
    assert body["overlap"] is None
    assert body["warnings"] == [
        "ZZZ için kayıtlı rapor yok; fon kodunu kontrol edin. Overlap hesaplanamadı."
    ]


def test_fund_level_residual_makes_report_total_explicit(client, session) -> None:
    _save(
        session,
        "FA",
        date(2026, 9, 30),
        [{"name": "Portföy varlığı", "asset_type": AssetType.OTHER, "weight": "0.8"}],
        "m",
        summary_values=("80", "100"),
    )

    body = client.get("/funds/FA/exposure", params={"include_graph": True}).json()

    weights = {row["key"]: row["weight"] for row in body["exposures"]}
    residual = "NAME:FA FON DUZEYI DIGER VARLIK VE YUKUMLULUKLER"
    assert body["total"] == pytest.approx(1.0)
    assert weights == pytest.approx({"NAME:PORTFÖY VARLIĞI": 0.8, residual: 0.2})
    labels = {row["key"]: row["label"] for row in body["exposures"]}
    assert labels[residual] == "Fon düzeyi diğer varlık ve yükümlülükler (FA)"


def test_rows_below_portfolio_value_get_a_separate_unexplained_line(client, session) -> None:
    # FPD/FTD = 0,90; satırlar yalnız 0,80 → 0,10 fon düzeyi kalem + 0,10 tabloda açıklanmayan.
    _save(
        session,
        "FA",
        date(2026, 9, 30),
        [
            {"name": "Hisse A", "asset_type": AssetType.EQUITY, "weight": "0.6"},
            {"name": "Hisse B", "asset_type": AssetType.EQUITY, "weight": "0.2"},
        ],
        "n",
        summary_values=("90", "100"),
    )

    body = client.get("/funds/FA/exposure").json()

    rows = {row["key"]: row for row in body["exposures"]}
    fund_level = "NAME:FA FON DUZEYI DIGER VARLIK VE YUKUMLULUKLER"
    unexplained = "NAME:FA TABLODA ACIKLANMAYAN FARK"
    assert rows[fund_level]["weight"] == pytest.approx(0.1)
    assert rows[unexplained]["weight"] == pytest.approx(0.1)
    assert rows[unexplained]["label"] == "Tabloda açıklanmayan fark (FA)"
    assert rows[unexplained]["asset_type"] is None
    assert body["total"] == pytest.approx(1.0)
    # HHI yalnız enstrümanlar üzerinden: 0,6 ve 0,2 → 0,75² + 0,25².
    expected_hhi = 0.75**2 + 0.25**2
    assert body["analytics"]["hhi"]["direct"] == pytest.approx(expected_hhi)
    assert body["analytics"]["hhi"]["lookthrough"] == pytest.approx(expected_hhi)


def test_rows_above_portfolio_value_show_a_negative_unexplained_line(client, session) -> None:
    # Bir satır hem tabloda hem HAZIR DEĞERLER'de sayılırsa (NLK) satırlar FPD'yi aşar.
    _save(
        session,
        "FA",
        date(2026, 9, 30),
        [{"name": "Hisse A", "asset_type": AssetType.EQUITY, "weight": "0.95"}],
        "o",
        summary_values=("90", "100"),
    )

    body = client.get("/funds/FA/exposure").json()

    weights = {row["key"]: row["weight"] for row in body["exposures"]}
    assert weights["NAME:FA FON DUZEYI DIGER VARLIK VE YUKUMLULUKLER"] == pytest.approx(0.1)
    assert weights["NAME:FA TABLODA ACIKLANMAYAN FARK"] == pytest.approx(-0.05)
    assert body["total"] == pytest.approx(1.0)
    assert body["analytics"]["hhi"]["lookthrough"] == pytest.approx(1.0)


def test_rounding_gap_below_threshold_gets_no_unexplained_line(client, session) -> None:
    # %0,04'lük fark satır yuvarlamasıdır; ayrı satır açılmaz.
    _save(
        session,
        "FA",
        date(2026, 9, 30),
        [{"name": "Hisse A", "asset_type": AssetType.EQUITY, "weight": "0.8996"}],
        "p",
        summary_values=("90", "100"),
    )

    body = client.get("/funds/FA/exposure").json()

    keys = {row["key"] for row in body["exposures"]}
    assert "NAME:FA TABLODA ACIKLANMAYAN FARK" not in keys
    assert "NAME:FA FON DUZEYI DIGER VARLIK VE YUKUMLULUKLER" in keys


def test_review_resolution_makes_a_flagged_run_available_to_exposure(client, session) -> None:
    run = _save(
        session,
        "FX",
        date(2026, 9, 30),
        [{"name": "Çözülen varlık", "asset_type": AssetType.OTHER, "weight": "1"}],
        "j",
        issues=[{"code": "fixture", "message": "review", "row_no": None}],
    )

    assert client.get("/funds/FX/exposure").status_code == 404
    corrections.add_resolution(
        session,
        run,
        None,
        note="Rapor incelendi ve doğrulandı",
        created_by="Akif",
    )

    response = client.get("/funds/FX/exposure")
    assert response.status_code == 200
    assert response.json()["exposures"][0]["key"] == "NAME:ÇÖZÜLEN VARLIK"
    session.expire_all()
    assert run.status is Status.NEEDS_REVIEW


def test_exposure_uses_corrected_weight_without_changing_raw_row(client, session) -> None:
    run = _save(
        session,
        "FY",
        date(2026, 9, 30),
        [{"name": "Düzeltilen varlık", "asset_type": AssetType.OTHER, "weight": "0.8"}],
        "k",
        issues=[{"code": "fixture", "message": "review", "row_no": 1}],
    )
    corrections.add_correction(
        session,
        run,
        1,
        CorrectionField.WEIGHT,
        "0.25",
        note="KAP raporundaki doğru FTD payı",
        created_by="Akif",
    )

    response = client.get("/funds/FY/exposure")
    assert response.status_code == 200
    assert response.json()["exposures"][0]["weight"] == pytest.approx(0.25)
    session.expire_all()
    assert run.holdings[0].weight == Decimal("0.8")


def _seed_september_and_november(session: Session) -> dict[str, object]:
    """FA'nın Eylül ve Kasım raporları; FB'nin yalnız Eylül raporu (#92: as_of)."""
    september = _save(
        session,
        "FA",
        date(2026, 9, 30),
        [
            {"name": "Fon B", "asset_type": AssetType.FUND, "held_fund_code": "FB", "weight": "1"},
        ],
        "g",
    )
    november = _save(
        session,
        "FA",
        date(2026, 11, 30),
        [
            {"name": "Fon B", "asset_type": AssetType.FUND, "held_fund_code": "FB", "weight": "1"},
        ],
        "h",
    )
    _save(
        session,
        "FB",
        date(2026, 9, 30),
        [{"name": "Eylül varlığı", "asset_type": AssetType.OTHER, "weight": "1"}],
        "i",
    )
    return {"september": september, "november": november}


def test_newest_root_report_without_as_of_leaves_old_subfund_unresolved(client, session) -> None:
    runs = _seed_september_and_november(session)

    body = client.get("/funds/FA/exposure").json()

    assert body["reference_date"] == "2026-11-30"
    assert body["params"]["as_of"] is None
    root = next(row for row in body["inputs"] if row["fund_code"] == "FA")
    assert root["extraction_run_id"] == str(runs["november"].id)
    assert body["coverage"] == pytest.approx(0.0)  # Eylül'ün FB'si 60 gün uzakta: açılmaz


def test_as_of_picks_the_root_report_closest_to_the_date(client, session) -> None:
    runs = _seed_september_and_november(session)

    body = client.get("/funds/FA/exposure", params={"as_of": "2026-10-02"}).json()

    assert body["params"]["as_of"] == "2026-10-02"
    assert body["reference_date"] == "2026-09-30"
    root = next(row for row in body["inputs"] if row["fund_code"] == "FA")
    assert root["extraction_run_id"] == str(runs["september"].id)
    assert body["coverage"] == pytest.approx(1.0)
    assert {row["key"] for row in body["exposures"]} == {"NAME:EYLÜL VARLIĞI"}


def test_as_of_far_from_every_root_report_is_404_with_the_periods(client, session) -> None:
    _seed_september_and_november(session)

    response = client.get("/funds/FA/exposure", params={"as_of": "2026-03-31"})

    assert response.status_code == 404
    detail = response.json()["detail"]
    assert "2026-03-31" in detail
    assert "2026-09-30, 2026-11-30" in detail


def test_compare_fund_is_opened_on_the_same_as_of(client, session) -> None:
    _seed_september_and_november(session)

    body = client.get(
        "/funds/FA/exposure", params={"as_of": "2026-11-30", "compare_with": "FB"}
    ).json()

    assert body["overlap"] is None
    assert any("FB için 2026-11-30" in warning for warning in body["warnings"])


def test_periods_lists_each_usable_period_once_newest_first(client, session) -> None:
    runs = _seed_september_and_november(session)
    flagged = _save(
        session,
        "FA",
        date(2026, 10, 31),
        [{"name": "Fon B", "asset_type": AssetType.FUND, "held_fund_code": "FB", "weight": "1"}],
        "j",
        issues=[{"code": "holdings_total_mismatch", "message": "toplam tutmuyor"}],
    )

    body = client.get("/funds/FA/periods").json()

    assert body["fund_code"] == "FA"
    assert [row["period_end"] for row in body["periods"]] == ["2026-11-30", "2026-09-30"]
    assert body["periods"][0]["extraction_run_id"] == str(runs["november"].id)
    assert str(flagged.id) not in {row["extraction_run_id"] for row in body["periods"]}
    assert client.get("/funds/ZZ/periods").json() == {"fund_code": "ZZ", "periods": []}


def test_the_not_reviewed_yet_view_opens_flagged_reports_and_says_so(client, session) -> None:
    """Decision 0017: a live research shows its tree before review, never as the reviewed result."""
    _save(
        session,
        "FA",
        date(2026, 9, 30),
        [
            {
                "name": "Fon B",
                "asset_type": AssetType.FUND,
                "held_fund_code": "FB",
                "weight": "0.5",
            },
            {"name": "Diğer", "asset_type": AssetType.OTHER, "weight": "0.5"},
        ],
        "m",
        issues=[{"code": "weight_value_mismatch", "message": "review", "row_no": 2}],
    )
    _save(
        session,
        "FB",
        date(2026, 9, 30),
        [{"name": "B varlığı", "asset_type": AssetType.OTHER, "weight": "1"}],
        "n",
    )

    reviewed = client.get("/funds/FA/exposure")
    draft = client.get("/funds/FA/exposure", params={"include_unreviewed": True})

    assert reviewed.status_code == 404  # the root itself needs review: nothing reviewed to show
    body = draft.json()
    assert draft.status_code == 200
    assert body["status"] == "not_ready"
    assert body["params"]["include_unreviewed"] is True
    assert {i["fund_code"]: i["reviewed"] for i in body["inputs"]} == {"FA": False, "FB": True}
    assert body["warnings"][0].startswith("Henüz incelenmemiş 1 rapor kullanıldı (FA)")
    assert body["coverage"] == pytest.approx(1.0)
    periods = client.get("/funds/FA/periods", params={"include_unreviewed": True}).json()
    assert [p["period_end"] for p in periods["periods"]] == ["2026-09-30"]
    assert client.get("/funds/FA/periods").json()["periods"] == []


def test_a_reviewed_report_wins_over_an_unreviewed_one_of_the_same_period(client, session) -> None:
    reviewed = _save(
        session,
        "FA",
        date(2026, 9, 30),
        [{"name": "Eski okuma", "asset_type": AssetType.OTHER, "weight": "1"}],
        "o",
    )
    _save(
        session,
        "FA",
        date(2026, 9, 30),
        [{"name": "Yeni okuma", "asset_type": AssetType.OTHER, "weight": "1"}],
        "p",
        issues=[{"code": "x", "message": "review", "row_no": 1}],
    )

    body = client.get("/funds/FA/exposure", params={"include_unreviewed": True}).json()

    root = body["inputs"][0]
    assert root["extraction_run_id"] == str(reviewed.id) and root["reviewed"] is True
    assert body["status"] == "ready"
