import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from exposure.graph import build_graph, node_key
from schemas.holding import AssetType, Holding, ReportKind, Status, WeightBasis
from storage.models import HoldingRow

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "slide8.json"


def load_holdings() -> list[Holding]:
    """Slayt 8 fixture satırlarını ortak şemayla doğrulayarak yükle."""
    rows = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))["holdings"]
    return [Holding.model_validate(row) for row in rows]


def make_holding(**overrides) -> Holding:
    """Kimlik birim testleri için geçerli bir Holding üret."""
    values = {
        "fund_code": "FA",
        "period_start": date(2026, 9, 1),
        "period_end": date(2026, 9, 30),
        "report_kind": ReportKind.MONTHLY,
        "page": 1,
        "quote": "ASELSAN fixture satırı",
        "extraction_run_id": "2f1d7c9e-5b1a-4c3e-9f0a-3b6d2e8c1a47",
        "row_no": 1,
        "name": "ASELSAN",
        "asset_type": AssetType.EQUITY,
        "isin": "TRAASELS91H2",
        "value": Decimal("0"),
        "weight": Decimal("0.1"),
        "weight_basis": WeightBasis.PORTFOLIO,
    }
    values.update(overrides)
    return Holding.model_validate(values)


def test_node_key_uses_held_fund_code_for_fund() -> None:
    holding = make_holding(asset_type=AssetType.FUND, held_fund_code="FB", isin=None, name="Fund B")
    assert node_key(holding) == "FUND:FB"


def test_node_key_groups_cash_in_try() -> None:
    holding = make_holding(asset_type=AssetType.CASH, isin=None, name="Nakit")
    assert node_key(holding) == "CASH:TRY"


def test_node_key_separates_cash_by_currency() -> None:
    usd = make_holding(
        asset_type=AssetType.DEPOSIT,
        isin=None,
        name="USD Vadeli Mevduat",
        currency="USD",
    )

    assert node_key(usd) == "CASH:USD"


def test_node_key_uses_isin_when_present() -> None:
    holding = make_holding()
    assert node_key(holding) == "ISIN:TRAASELS91H2"


def test_node_key_normalizes_name_without_isin() -> None:
    holding = make_holding(asset_type=AssetType.BOND, isin=None, name="  tr   devlet tahvili  ")
    assert node_key(holding) == "NAME:TR DEVLET TAHVILI"


def test_same_isin_has_same_key_across_funds_and_names() -> None:
    first = make_holding(isin="TRAAKBNK91N6", name="Akbank")
    second = make_holding(isin="TRAAKBNK91N6", name="AKBANK T.A.Ş.")
    assert node_key(first) == node_key(second) == "ISIN:TRAAKBNK91N6"


def test_slide8_edges_and_weights(caplog: pytest.LogCaptureFixture) -> None:
    graph = build_graph(load_holdings())

    assert graph.graph["weight_basis"] == "portfolio"
    assert graph.graph["lookthrough_ready"] is False
    assert graph.graph["weight_basis_warning"] is not None
    assert graph.graph["review_rows"] == []
    assert graph.graph["review_warning"] is None
    assert "total (FTD)" in caplog.text
    assert graph.number_of_edges() == 10
    assert graph["FUND:FA"]["FUND:FB"]["weight"] == pytest.approx(0.40)
    assert graph["FUND:FB"]["FUND:FC"]["weight"] == pytest.approx(0.20)
    assert graph["FUND:FC"]["ISIN:TRATUPRS91E8"]["weight"] == pytest.approx(0.30)
    assert set(graph.predecessors("ISIN:TRAASELS91H2")) == {"FUND:FA", "FUND:FB"}
    assert sum(data["weight"] for _, _, data in graph.out_edges("FUND:FA", data=True)) == (
        pytest.approx(1.0)
    )


def test_slide8_node_kinds_and_unresolved_status() -> None:
    graph = build_graph(load_holdings())

    for fund in ("FUND:FA", "FUND:FB", "FUND:FC", "FUND:FD"):
        assert graph.nodes[fund]["kind"] == "fund"
    for leaf in (
        "ISIN:TRAASELS91H2",
        "ISIN:TRATUPRS91E8",
        "NAME:TR DEVLET TAHVILI",
        "CASH:TRY",
    ):
        assert graph.nodes[leaf]["kind"] == "leaf"

    assert graph.nodes["FUND:FD"]["unresolved"] is True
    assert all(
        graph.nodes[fund]["unresolved"] is False for fund in ("FUND:FA", "FUND:FB", "FUND:FC")
    )


def test_duplicate_edges_are_summed() -> None:
    holdings = [
        make_holding(row_no=1, weight=Decimal("0.10")),
        make_holding(row_no=2, name="ASELSAN ELEKTRONİK", weight=Decimal("0.05")),
    ]

    graph = build_graph(holdings)

    assert graph.number_of_edges() == 1
    assert graph["FUND:FA"]["ISIN:TRAASELS91H2"]["weight"] == pytest.approx(0.15)


def test_grouped_cash_uses_a_generic_label_and_keeps_metadata() -> None:
    holdings = [
        make_holding(
            row_no=1,
            asset_type=AssetType.DEPOSIT,
            isin=None,
            name="A Bankası Vadeli Mevduat",
            weight=Decimal("0.03"),
        ),
        make_holding(
            row_no=2,
            asset_type=AssetType.CASH,
            isin=None,
            name="VİOP Nakit Teminatı",
            weight=Decimal("0.02"),
        ),
    ]

    graph = build_graph(holdings)

    assert graph.nodes["CASH:TRY"]["label"] == "Nakit ve mevduat (TRY)"
    assert graph.nodes["CASH:TRY"]["currency"] == "TRY"
    assert graph["FUND:FA"]["CASH:TRY"]["weight"] == pytest.approx(0.05)


def test_bond_with_isin_uses_isin_as_the_stable_label() -> None:
    bond = make_holding(
        asset_type=AssetType.BOND,
        isin="TRT061228T16",
        name="T.C. Hazine ve Maliye Bakanlığı",
    )

    graph = build_graph([bond])

    assert graph.nodes["ISIN:TRT061228T16"] == {
        "kind": "leaf",
        "label": "TRT061228T16",
        "asset_type": "bond",
        "isin": "TRT061228T16",
        "currency": "TRY",
        "unresolved": False,
    }


def test_empty_holdings_returns_empty_graph() -> None:
    graph = build_graph([])
    assert graph.number_of_nodes() == 0
    assert graph.number_of_edges() == 0
    assert graph.graph["weight_basis"] is None
    assert graph.graph["lookthrough_ready"] is False
    assert graph.graph["weight_basis_warning"] is None
    assert graph.graph["review_rows"] == []
    assert graph.graph["review_warning"] is None


def test_build_graph_rejects_mixed_weight_bases() -> None:
    holdings = [
        make_holding(row_no=1, weight_basis=WeightBasis.PORTFOLIO),
        make_holding(row_no=2, weight_basis=WeightBasis.TOTAL),
    ]

    with pytest.raises(ValueError, match="weight_basis"):
        build_graph(holdings)


def test_build_graph_validates_dictionary_input() -> None:
    row = make_holding().model_dump(mode="json")
    graph = build_graph([row])
    assert graph["FUND:FA"]["ISIN:TRAASELS91H2"]["weight"] == pytest.approx(0.1)


def test_build_graph_accepts_pydantic_holding_and_linked_etf() -> None:
    holding = Holding(
        fund_code="IRF",
        period_start=date(2026, 9, 1),
        period_end=date(2026, 9, 30),
        report_kind=ReportKind.MONTHLY,
        page=2,
        quote="GMSTR BYF satırı",
        extraction_run_id="d679199e-02b5-5d6a-85c9-d0f19ece6716",
        row_no=1,
        name="ALTIN KATILIM BORSA YATIRIM FONU",
        asset_type=AssetType.ETF,
        instrument_code="GMSTR",
        held_fund_code="FGS",
        value=Decimal("105900"),
        weight=Decimal("0.1059"),
        weight_basis=WeightBasis.TOTAL,
    )

    graph = build_graph([holding])

    assert graph.graph["lookthrough_ready"] is True
    assert graph.graph["weight_basis_warning"] is None
    assert graph.graph["review_rows"] == []
    assert graph.graph["review_warning"] is None
    assert graph["FUND:IRF"]["FUND:FGS"]["weight"] == pytest.approx(0.1059)
    assert graph.nodes["FUND:FGS"]["kind"] == "fund"
    assert graph.nodes["FUND:FGS"]["unresolved"] is True


def test_fund_period_end_uses_latest_date_and_unresolved_has_none() -> None:
    holdings = [
        make_holding(
            period_start=date(2026, 1, 1),
            period_end=date(2026, 1, 31),
            asset_type=AssetType.FUND,
            held_fund_code="FX",
            isin=None,
            name="Fund X",
            weight=Decimal("0.5"),
        ),
        make_holding(row_no=2, weight=Decimal("0.5")),
    ]

    graph = build_graph(holdings)

    assert graph.nodes["FUND:FA"]["period_end"] == "2026-09-30"
    assert graph.nodes["FUND:FX"]["period_end"] is None


def test_build_graph_accepts_database_holding_row() -> None:
    holding = make_holding(weight_basis=WeightBasis.TOTAL)
    row = HoldingRow(**holding.model_dump())

    graph = build_graph([row])

    assert graph.graph["lookthrough_ready"] is True
    assert graph["FUND:FA"]["ISIN:TRAASELS91H2"]["weight"] == pytest.approx(0.1)


def test_build_graph_marks_needs_review_rows_not_ready(
    caplog: pytest.LogCaptureFixture,
) -> None:
    holding = make_holding(weight_basis=WeightBasis.TOTAL, status=Status.NEEDS_REVIEW)

    graph = build_graph([holding])

    assert graph.graph["lookthrough_ready"] is False
    assert graph.graph["review_rows"] == [("FA", "2026-09-30", 1)]
    assert graph.graph["review_warning"] is not None
    assert "needs_review" in caplog.text


def test_review_rows_include_period_to_distinguish_reports() -> None:
    holdings = [
        make_holding(
            period_start=date(2026, 1, 1),
            period_end=date(2026, 1, 31),
            weight_basis=WeightBasis.TOTAL,
            status=Status.NEEDS_REVIEW,
        ),
        make_holding(
            period_start=date(2026, 9, 1),
            period_end=date(2026, 9, 30),
            weight_basis=WeightBasis.TOTAL,
            status=Status.NEEDS_REVIEW,
        ),
    ]

    graph = build_graph(holdings)

    assert graph.graph["review_rows"] == [
        ("FA", "2026-01-31", 1),
        ("FA", "2026-09-30", 1),
    ]


def test_build_graph_marks_unknown_weight_basis_not_ready(
    caplog: pytest.LogCaptureFixture,
) -> None:
    holding = make_holding(weight_basis=WeightBasis.UNKNOWN)

    graph = build_graph([holding])

    assert graph.graph["weight_basis"] == "unknown"
    assert graph.graph["lookthrough_ready"] is False
    assert graph.graph["weight_basis_warning"] is not None
    assert "bilinmeyen" in caplog.text


def test_reverse_repo_does_not_merge_with_the_bond_it_is_collateralised_by():
    """Repo satırı teminatın ISIN'ini taşır; gecelik borç tahvilin riskini almamalı (#61)."""
    bond = make_holding(row_no=1, name="TC HAZİNE", asset_type=AssetType.BOND, isin="TRT061228T16")
    repo = make_holding(row_no=2, name="TERS REPO", asset_type=AssetType.REPO, isin="TRT061228T16")
    unnamed = make_holding(row_no=3, name="Ters  repo", asset_type=AssetType.REPO, isin=None)

    graph = build_graph([bond, repo, unnamed])

    assert node_key(bond) == "ISIN:TRT061228T16"
    assert node_key(repo) == "REPO:TRT061228T16"
    assert node_key(unnamed) == "REPO:TERS REPO"
    assert graph["FUND:FA"]["ISIN:TRT061228T16"]["weight"] == pytest.approx(0.1)
    assert graph["FUND:FA"]["REPO:TRT061228T16"]["weight"] == pytest.approx(0.1)
    assert graph.nodes["REPO:TRT061228T16"]["label"] == "Repo (TRT061228T16)"


def test_a_share_printed_without_isin_joins_the_row_that_prints_its_ticker_and_isin():
    """SUA ISIN basmıyor; aynı kod başka bir raporda ISIN'le basılıysa tek yaprak (#61)."""
    with_isin = make_holding(fund_code="FA", instrument_code="GARAN", isin="TRAGARAN91N1")
    without = make_holding(
        fund_code="FB", name="GARANTİ BANKASI", instrument_code="garan.e", isin=None
    )

    graph = build_graph([with_isin, without])

    assert set(graph.successors("FUND:FB")) == {"ISIN:TRAGARAN91N1"}
    assert node_key(without) == "NAME:GARANTİ BANKASI"  # eşleme olmadan ad kalır


def test_a_ticker_printed_with_two_isins_is_not_guessed():
    first = make_holding(row_no=1, instrument_code="XYZ", isin="TRAASELS91H2")
    second = make_holding(row_no=2, instrument_code="XYZ", isin="TRAGARAN91N1")
    bare = make_holding(fund_code="FB", name="XYZ AŞ", instrument_code="XYZ", isin=None)

    graph = build_graph([first, second, bare])

    assert set(graph.successors("FUND:FB")) == {"NAME:XYZ AŞ"}


def test_only_shares_are_matched_by_ticker():
    share = make_holding(instrument_code="GMSTR", isin="TRAASELS91H2")
    bond = make_holding(
        fund_code="FB",
        name="GMSTR BONO",
        asset_type=AssetType.BOND,
        instrument_code="GMSTR",
        isin=None,
    )

    assert set(build_graph([share, bond]).successors("FUND:FB")) == {"NAME:GMSTR BONO"}
