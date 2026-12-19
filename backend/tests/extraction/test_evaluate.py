"""The evaluation counts each kind of mistake the way criterion 1 defines it.

The gold rows here are built from the IRF baseline and then broken on purpose, so every expected
number is known in advance. (The real gold drafts are not used: they were pre-filled from the
baseline, so scoring against them would be circular.)
"""

import csv
from dataclasses import replace
from decimal import Decimal

import pytest

from extraction.baseline import parse_report
from extraction.evaluate import GoldRow, read_gold, score
from schemas.holding import AssetType
from scripts.ingest_corpus import ROOT
from tests.extraction.test_baseline import IRF_META, IRF_PAGES


@pytest.fixture(scope="module")
def irf():
    return parse_report(IRF_PAGES, IRF_META).holdings


def gold_from(holdings, draft=False):
    return [
        GoldRow(
            row_no=h.row_no,
            name=h.name,
            isin=h.isin,
            instrument_code=h.instrument_code,
            currency=h.currency,
            value=h.value,
            weight=h.weight,
            weight_basis=h.weight_basis.value,
            asset_type=h.asset_type.value,
            held_fund_code=h.held_fund_code,
            draft=draft,
        )
        for h in holdings
    ]


def test_perfect_extraction(irf):
    s = score(irf, gold_from(irf))
    assert (s.f1, s.matched, s.correct) == (1.0, 23, 23)
    assert s.max_weight_error_pp == 0 and s.mistakes == [] and s.gold_verified


def test_missed_row_lowers_recall(irf):
    s = score(irf[:-1], gold_from(irf))
    assert (s.correct, s.precision, s.recall) == (22, 1.0, 22 / 23)
    assert s.mistakes == ["gold row 23: missed (TRYZIPO00394, 32373504.00)"]


def test_wrong_value_is_an_invented_and_a_missed_row(irf):
    wrong = [*irf[:-1], irf[-1].model_copy(update={"value": Decimal("3237350.40")})]
    s = score(wrong, gold_from(irf))
    assert (s.matched, s.correct, s.predicted_rows, s.gold_rows) == (22, 22, 23, 23)
    assert len(s.mistakes) == 2


def test_wrong_fund_code_matches_but_is_not_correct(irf):
    wrong = [h.model_copy(update={"held_fund_code": "DLY"}) if h.row_no == 4 else h for h in irf]
    s = score(wrong, gold_from(irf))
    assert (s.matched, s.correct) == (23, 22)
    assert "wrong held_fund_code" in s.mistakes[0]


def test_weight_error_in_points(irf):
    off = [
        h.model_copy(update={"weight": h.weight + Decimal("0.0015")}) if h.row_no == 4 else h
        for h in irf
    ]
    s = score(off, gold_from(irf))
    assert s.correct == 23  # the weight does not decide correctness: it has its own target
    assert s.max_weight_error_pp == Decimal("0.15")


def test_repeated_lots_are_counted_one_by_one(irf):
    lot = irf[0]
    gold = gold_from([lot, lot.model_copy(update={"row_no": 2})])
    s = score([lot], gold)
    assert (s.matched, s.recall) == (1, 0.5)


def test_other_basis_is_not_scored_for_weight(irf):
    gold = [replace(g, weight_basis="total") for g in gold_from(irf)]
    s = score(irf, gold)
    assert (s.basis_mismatches, s.weight_errors_pp) == (23, [])


def test_draft_gold_is_marked_unverified(irf):
    assert not score(irf, gold_from(irf, draft=True)).gold_verified


@pytest.fixture(scope="module")
def deposit(irf):
    # TEB deposit: no ISIN and no instrument code (a bank is not a code), so only the name tells
    # the instrument apart.
    assert (irf[1].isin, irf[1].instrument_code) == (None, None)
    return irf[1]


def test_row_without_isin_needs_the_right_name(deposit):
    # Review on #23: a row without an ISIN used to match on its value alone.
    gold = gold_from([deposit])
    s = score([deposit.model_copy(update={"name": "TOTALLY WRONG BANK"})], gold)
    assert (s.matched, s.correct, s.f1) == (0, 0, 0.0)
    assert s.mistakes == [
        f"row 2: not in gold (TOTALLY WRONG BANK, {deposit.value})",
        f"gold row 2: missed (TEB A.Ş., {deposit.value})",
    ]


def test_row_without_isin_needs_the_right_currency(deposit):
    assert (
        score([deposit.model_copy(update={"currency": "USD"})], gold_from([deposit])).correct == 0
    )


def test_name_spelling_is_not_a_mistake(deposit):
    assert deposit.name == "TEB A.Ş."
    respelled = deposit.model_copy(update={"name": " teb  a ş "})
    assert score([respelled], gold_from([deposit])).correct == 1


@pytest.mark.parametrize(
    ("name", "same"),
    [
        ("TEB A.Ş. mevduat (vade 01/10/26)", True),  # the recorded LLM run's style
        ("Mevduat: TEB A.Ş.", True),
        ("GARANTİ A.Ş.", False),  # shares "A.Ş." but is another bank
        ("TEBA A.Ş.", False),  # whole words only
    ],
)
def test_longer_name_with_the_same_words_matches(deposit, name, same):
    s = score([deposit.model_copy(update={"name": name})], gold_from([deposit]))
    assert s.correct == int(same)


def test_instrument_code_decides_over_name(irf):
    # The labelling guide writes the full company name (NETGL -> NET GLOBAL ...); the code still
    # identifies the row. NETGL has an ISIN, so the ISIN is dropped here to test the code path.
    netgl = irf[0].model_copy(update={"isin": None})
    gold = gold_from([netgl])
    gold = [replace(gold[0], name="NET GLOBAL ENDÜSTRİYEL YATIRIMLAR AŞ")]
    assert score([netgl], gold).correct == 1
    other_code = netgl.model_copy(update={"instrument_code": "OTHER"})
    assert score([other_code], gold).correct == 0


def test_candidate_order_does_not_decide_correctness(irf):
    # Two gold rows with the same key, the wrong one first: the right one must still be picked.
    lot = irf[3]  # BGP fund row
    right = gold_from([lot])[0]
    wrong = replace(right, row_no=99, held_fund_code="DLY")
    s = score([lot], [wrong, right])
    assert (s.matched, s.correct) == (1, 1)
    assert s.mistakes == [f"gold row 99: missed ({lot.isin}, {lot.value})"]


def test_single_ratio_reports_get_a_weight_error(irf):
    """#57: labels say "unknown", the extractor works the base out; the number is the same one."""
    gold = [replace(g, weight_basis="unknown") for g in gold_from(irf)]
    off = [
        h.model_copy(update={"weight": h.weight + Decimal("0.0015")}) if h.row_no == 4 else h
        for h in irf
    ]
    s = score(off, gold)
    assert (len(s.weight_errors_pp), s.basis_mismatches) == (23, 0)
    assert s.max_weight_error_pp == Decimal("0.15")


def test_a_row_nobody_can_find_in_the_report_is_not_correct(irf):
    s = score(irf, gold_from(irf), bad_quotes={4})
    assert (s.matched, s.correct) == (23, 22)
    assert "wrong quote" in s.mistakes[0]


def test_a_fund_code_the_report_does_not_print(irf):
    """Empty is accepted there and counted; a wrong code never is."""
    gold = gold_from(irf)
    i = next(i for i, g in enumerate(gold) if g.held_fund_code)
    empty = [h.model_copy(update={"held_fund_code": None}) if h is irf[i] else h for h in irf]
    assert score(empty, gold).correct == 22  # printed, so it should have been read

    gold[i] = replace(gold[i], fund_code_printed=False)
    s = score(empty, gold)
    assert (s.correct, s.unlinked_funds) == (23, 1)
    wrong = [h.model_copy(update={"held_fund_code": "ZZZ"}) if h is irf[i] else h for h in irf]
    assert score(wrong, gold).correct == 22


def test_gold_files_know_which_codes_are_printed():
    gold = read_gold(ROOT / "data/gold/TPC_2026-09.csv")
    gmstr = next(g for g in gold if g.held_fund_code == "FGS")
    assert gmstr.fund_code_printed  # its ticker is, GMSTR


# --- Astra's review -------------------------------------------------------------------------------


def test_the_score_does_not_depend_on_the_order_of_the_rows(irf):
    good, copy = irf[3], irf[3].model_copy(update={"row_no": 99})
    for rows in ([good, copy], [copy, good]):
        s = score(rows, gold_from([good]), bad_quotes={99})
        assert (s.correct, s.predicted_rows) == (1, 2)
    other_type = copy.model_copy(update={"asset_type": AssetType.EQUITY, "held_fund_code": None})
    for rows in ([good, other_type], [other_type, good]):
        assert score(rows, gold_from([good])).correct == 1


def test_rows_that_could_not_be_read_cost_precision(irf):
    s = score(irf, gold_from(irf), dropped=2)
    assert (s.correct, s.predicted_rows, s.recall) == (23, 25, 1.0)
    assert s.precision == 23 / 25


def test_an_empty_gold_file_verifies_nothing(irf):
    assert not score(irf, []).gold_verified


@pytest.mark.parametrize(
    ("quote", "note", "printed"),
    [
        ("BGP-AK PORTFÖY 1,00", "", True),
        ("", "", True),  # no quote was found: that proves nothing
        ("AK PORTFÖY 1,00", "etiketlendi (...): PDF'ten elle; kod KAP'tan", False),
        ("AK PORTFÖY 1,00", "kod KAP’tan", False),  # Excel's curly apostrophe
        ("BGP-AK PORTFÖY 1,00", "kod KAP'tan", True),  # it is printed after all
    ],
)
def test_only_the_labeller_says_a_code_is_not_printed(tmp_path, quote, note, printed):
    with open(ROOT / "data/gold/IRF_2026-09.csv", encoding="utf-8") as f:
        fields = next(csv.DictReader(f))
    fields |= {"held_fund_code": "BGP", "asset_type": "fund", "quote": quote, "notes": note}
    path = tmp_path / "x.csv"
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(fields))
        writer.writeheader()
        writer.writerow(fields)
    assert read_gold(path)[0].fund_code_printed is printed


def test_a_vague_row_does_not_take_the_only_match_of_a_specific_one(irf):
    """TPC's two silver options are both worth 0 and differ only in their names."""
    base = irf[1].model_copy(update={"value": Decimal(0)})
    names = ("SLV NOV2026 65 C", "SLV OCT2026 63 C")
    gold = gold_from(
        [base.model_copy(update={"name": n, "row_no": i}) for i, n in enumerate(names, 1)]
    )
    vague = base.model_copy(update={"name": "SLV", "row_no": 1})
    exact = base.model_copy(update={"name": names[0], "row_no": 2})
    for rows in ([vague, exact], [exact, vague]):
        assert score(rows, gold).correct == 2


def test_a_second_copy_of_a_row_does_not_decide_the_weight_error(irf):
    copy = irf[0].model_copy(update={"row_no": 99, "weight": Decimal("0.5")})
    for rows in ([*irf, copy], [copy, *irf]):
        s = score(rows, gold_from(irf))
        assert (s.correct, s.predicted_rows, s.max_weight_error_pp) == (23, 24, 0)
