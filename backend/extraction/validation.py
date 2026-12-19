"""Check extracted records against the document and the report's own totals.

Nothing here rejects a record. A failed check adds an Issue and sets status = needs_review, so the
record is kept out of results but is still there for the review screen (presentation, slide 10).
The LLM proposes; this module verifies (slide 9).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence, Set
from dataclasses import dataclass, field
from decimal import Decimal

from extraction import isin as isin_mod
from extraction.identity import check_identity, fund_code_in, printed_rows, unused_rows
from extraction.numbers import parse_number
from extraction.parts import tables
from schemas.holding import FUND_LIKE, AssetType, Holding, ReportSummary, Status, WeightBasis

# Tolerances. The weight tolerance is the ±3% from the presentation; the TL tolerances absorb
# rounding of printed values (two decimals per row).
WEIGHT_TOLERANCE = Decimal("0.03")
SUMMARY_ABS_TOLERANCE = Decimal("1.00")
# Rows sum vs portfolio value. Measured on the 23 standard-template reports of September 2026:
# the largest gap is 0.009% (IRB), so 0.02% leaves 2x headroom and still catches a dropped row of
# 0.05% (ICN in IRF). Revisit when the LLM covers the other templates.
VALUE_REL_TOLERANCE = Decimal("0.0002")
# One row's weight vs value / base value, as a fraction (0.0005 = 0.05 percentage points).
# Measured: clean rows differ by at most 0.00028 (PBI). Two rows printed wrong by the report itself
# exceed it and are flagged on purpose (BGP deposit 6,05 for 5,71%; TPC USD collateral).
ROW_WEIGHT_TOLERANCE = Decimal("0.0005")


@dataclass(frozen=True)
class Issue:
    code: str
    message: str
    row_no: int | None = None  # None: the issue concerns the whole report


@dataclass
class ValidationResult:
    holdings: list[Holding]
    summary: ReportSummary | None
    issues: list[Issue] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.issues


def normalize_text(text: str) -> str:
    """Casefold, unify Unicode forms and collapse all whitespace to single spaces.

    The LLM may re-wrap a quote, and PDF text breaks lines mid-cell, so quotes are compared on this
    form. Characters are not otherwise changed: a quote must still be verbatim.
    """
    text = unicodedata.normalize("NFKC", text).replace("İ", "i").replace("I", "ı")
    return re.sub(r"\s+", " ", text.casefold()).strip()


def quote_in_page(quote: str, page_text: str) -> bool:
    """Is the quote on the page? Whitespace and line breaks are ignored on both sides."""
    q = normalize_text(quote)
    return bool(q) and q.replace(" ", "") in normalize_text(page_text).replace(" ", "")


def _numbers_in(quote: str) -> set[Decimal]:
    """Every number in the quote, read as tr (1.234,56) and as en (1,234.56), as signed there.

    Compared as numbers, not text: a value read back from the database (NUMERIC(24,6), so
    977400.000000) must still match the printed 977.400,00 (review on #19).
    """
    found: set[Decimal] = set()
    for token in quote.split():
        for fmt in ("tr", "en"):
            try:
                number = parse_number(token, fmt)
            except ValueError:
                continue  # not a number in this format
            if number is not None:
                found.add(number)
    return found


def value_in_quote(value: Decimal, quote: str) -> bool:
    """Is the value printed as one of the numbers in the quote? Signs and brackets are ignored.

    x10 or /10 changes the number itself, so it is still caught.
    """
    return abs(value) in {abs(n) for n in _numbers_in(quote)}


def sign_printed(value: Decimal, lines: Sequence[str]) -> bool:
    """Is the value printed with this sign? A short position turned long keeps its digits.

    Read from the document's own lines, not from the quote: quotes are compared without spaces, so
    '- 22.260,00' would pass for '-22.260,00'. Where the document itself prints the minus apart, it
    can't be told from a dash after a name ('IOO - İŞ'), so both signs are accepted.
    """
    text = " ".join(" ".join(lines).split())
    joined = re.sub(r"(?<!\S)([-−–(]) (?=\d)", r"\1", text)
    printed = _numbers_in(text) | _numbers_in(joined)
    return value in printed or -value not in printed


def fund_code_in_quote(code: str, quote: str) -> bool:
    return fund_code_in(code, quote)


def _check_holding(h: Holding, pages: Sequence[str], known_isins: set[str] | None) -> list[Issue]:
    issues: list[Issue] = []

    def add(code: str, message: str) -> None:
        issues.append(Issue(code, message, h.row_no))

    if h.page > len(pages):
        add("page_out_of_range", f"page {h.page} does not exist (document has {len(pages)})")
    elif not quote_in_page(h.quote, pages[h.page - 1]):
        add("quote_not_found", f"quote not found on page {h.page}")

    # The quote is checked against the page, so the numbers and the fund code must come from it.
    # Only the quote counts, not name: name is the extractor's own reading.
    if not value_in_quote(h.value, h.quote):
        add("value_not_in_quote", f"value {h.value} is not printed in the quote")
    if h.held_fund_code is not None and not fund_code_in_quote(h.held_fund_code, h.quote):
        add("fund_code_not_in_quote", f"{h.held_fund_code} does not appear in the quote")

    if h.isin is not None:
        if not isin_mod.is_valid(h.isin):
            add("isin_check_digit", f"{h.isin} fails the ISIN check digit")
        elif known_isins is not None and h.isin not in known_isins:
            match = isin_mod.resolve_against_known(h.isin, known_isins)
            hint = f"; did you mean {match}?" if match else ""
            add("isin_unknown", f"{h.isin} is not a known ISIN{hint}")

    if _fund_code_missing(h):
        add("fund_code_missing", FUND_CODE_MISSING)
    return issues


FUND_CODE_MISSING = "fund or ETF row without held_fund_code: look-through stops here"


def _fund_code_missing(h: Holding) -> bool:
    """A domestic fund or ETF needs its KAP code for look-through; a foreign ETF is a leaf."""
    domestic = h.isin is None or h.isin.startswith("TR")
    return h.asset_type in FUND_LIKE and domestic and h.held_fund_code is None


def check_corrected_row(h: Holding, summary: ReportSummary | None) -> list[Issue]:
    """The checks a reviewer's correction can change, run again on the corrected row (#71).

    Only checks that read the corrected fields and nothing but the row and the report's totals:
    the ISIN's check digit, a fund row's KAP code, and the weight against value / base. The checks
    against the PDF's text (quote, printed value, sign) stay as extracted: a reviewer may correct a
    value on purpose because the PDF itself is wrong. storage.corrections.RECHECKED lists which
    corrected field reruns which of these.
    """
    issues = []
    if h.isin is not None and not isin_mod.is_valid(h.isin):
        issues.append(Issue("isin_check_digit", f"{h.isin} fails the ISIN check digit", h.row_no))
    if _fund_code_missing(h):
        issues.append(Issue("fund_code_missing", FUND_CODE_MISSING, h.row_no))
    if summary is not None:
        issues.extend(_check_row_weights([h], summary))
    return issues


def _check_signs(h: Holding, lines: Sequence[str]) -> list[Issue]:
    if not sign_printed(h.value, lines):
        return [Issue("sign_mismatch", f"value {h.value} is printed with the other sign", h.row_no)]
    if h.value * h.weight < 0:
        message = f"value {h.value} and weight {h.weight} have different signs"
        return [Issue("sign_mismatch", message, h.row_no)]
    return []


def _check_row_weights(holdings: Sequence[Holding], summary: ReportSummary) -> list[Issue]:
    """Each row's weight must match value / base: the portfolio value for FPD, total for FTD.

    Catches a weight misread on a row too small to move the weight total (IRF TMV is 0.08%).
    Skipped where the weight is not value / base: derivatives (notional value), 0-weight currency
    rows (counted under cash equivalents) and rows with an unknown base.
    The message also says which number on the printed line does explain the weight, if one does
    (_explain_weight), so a reviewer sees at once whether the report or the extraction is wrong.
    """
    base = {WeightBasis.PORTFOLIO: summary.portfolio_value, WeightBasis.TOTAL: summary.total_value}
    issues = []
    for h in holdings:
        value_base = base.get(h.weight_basis)
        if not value_base or h.asset_type is AssetType.DERIVATIVE or h.weight == 0:
            continue
        implied = h.value / value_base
        if abs(implied - h.weight) > ROW_WEIGHT_TOLERANCE:
            message = f"weight {h.weight:.4f}, but value / {h.weight_basis} value is {implied:.4f}"
            if hint := _explain_weight(h, base):
                message = f"{message}. {hint}"
            issues.append(Issue("weight_value_mismatch", message, h.row_no))
    return issues


# A number as the standard template prints it: 1.234,56 or 0,07 (no %, no en format).
_TR_NUMBER = re.compile(r"^-?\d{1,3}(?:\.\d{3})*,\d+$")


def _tr_number(token: str) -> Decimal | None:
    """The token as a tr number (1.234,56), or None if it is not one (a name, a date)."""
    try:
        return parse_number(token, "tr")
    except ValueError:
        return None


def _percent_text(fraction: Decimal) -> str:
    return f"{fraction * 100:.2f}".replace(".", ",")


def _explain_weight(h: Holding, bases: dict[WeightBasis, Decimal]) -> str | None:
    """Which number on the printed line explains a weight that value / base does not.

    States facts only; the reviewer decides whether the report or the extraction is wrong:
    - another printed weight of the row is value / its base: the value agrees with the report's
      other weight, so the weight that was read looks misprinted (BGP Ziraat: FPD 6,05 printed,
      but the printed FTD 5,72 is value / total value);
    - the weight is another number on the line / base: TPC's 0,02 is its USD nominal 835.998,44 /
      portfolio value. The same hint shows an extraction error: after a value misread x10, the
      weight is the real value on the line / base.
    If the weight that was read is not among the printed percentages at all, that is said first:
    then the extraction misread it, whatever else agrees.
    Percentages are compared as printed, to 2 decimals.

    Only lines in the standard template's shape get a hint: ending with at least three
    tr-format numbers (<value> <group %> <FPD %> [<FTD %>]). Other layouts (Garanti's
    "0.07% 0.06%", a single "%0,07" column) would make a correctly read weight look misread,
    so they keep the plain message (review on #32).
    """
    tokens = h.quote.split()
    trailing = 0
    for token in reversed(tokens):
        if not _TR_NUMBER.match(token):
            break
        trailing += 1
    if trailing < 3:
        return None
    numbers = [(t, n) for t in tokens if (n := _tr_number(t)) is not None]
    # The last three numbers are group %, FPD, FTD on a line with an FTD column. On a line without
    # one (TPC's USD collateral: nominal, value, group %, FPD) they are value, group %, FPD: the
    # value is then among them, so the "another number on the line" hint below can't point at it.
    percents = {_percent_text(n / 100) for _, n in numbers[-3:]}
    printed = _percent_text(h.weight)
    if printed not in percents:
        return f"{printed} is not one of the row's printed percentages: it was misread"
    for basis, base in bases.items():
        if basis is h.weight_basis or not base:
            continue
        other = _percent_text(h.value / base)
        if other in percents and other != printed:
            return f"The printed {other} is value / {basis} value: the row's other weight agrees"
    for text, n in numbers[:-3]:
        if n != abs(h.value) and _percent_text(n / bases[h.weight_basis]) == printed:
            return f"{printed}% is {text} / {h.weight_basis} value (another number on the line)"
    return None


def _check_totals(holdings: Sequence[Holding], summary: ReportSummary) -> list[Issue]:
    issues: list[Issue] = []

    gap = summary.components_gap()
    if abs(gap) > SUMMARY_ABS_TOLERANCE:
        issues.append(
            Issue("summary_components_mismatch", f"summary components differ from total by {gap}")
        )

    # Rows outside the portfolio value: derivatives carry a notional value, and foreign currency
    # rows with a 0 portfolio weight are counted under cash equivalents (IDY, ECA, TPC).
    valued = [h for h in holdings if h.asset_type is not AssetType.DERIVATIVE and h.weight != 0]
    value_sum = sum((h.value for h in valued), Decimal(0))
    if summary.portfolio_value and valued:
        rel = abs(value_sum - summary.portfolio_value) / summary.portfolio_value
        if rel > VALUE_REL_TOLERANCE:
            issues.append(
                Issue(
                    "holdings_value_mismatch",
                    f"rows sum to {value_sum}, portfolio value is {summary.portfolio_value}"
                    f" ({rel:.3%} apart)",
                )
            )

    # The weights of all rows must add up to what their base implies: 1 for portfolio weights,
    # FPD / FTD for total weights. Rows with an unknown base cannot be checked this way.
    expected = {
        WeightBasis.PORTFOLIO: Decimal(1),
        WeightBasis.TOTAL: summary.portfolio_share(),
    }
    bases = {h.weight_basis for h in holdings}
    if len(bases) == 1 and (basis := bases.pop()) in expected:
        weight_sum = sum((h.weight for h in holdings), Decimal(0))
        if abs(weight_sum - expected[basis]) > WEIGHT_TOLERANCE:
            issues.append(
                Issue(
                    "weights_mismatch",
                    f"{basis} weights sum to {weight_sum:.4f}, expected {expected[basis]:.4f}",
                )
            )
    return issues


def check_corrected_totals(
    holdings: Sequence[Holding], summary: ReportSummary
) -> tuple[list[Issue], set[str]]:
    """The report totals a reviewer's value or weight correction can change, run again (#71).

    Returns the issues found and the codes that could be checked at all: the weight total needs one
    known weight basis, the value total a portfolio value. A code that can't be checked keeps its
    original issue (storage.corrections), rather than disappearing because nothing looked.
    """
    found = [
        issue
        for issue in _check_totals(holdings, summary)
        if issue.code in ("holdings_value_mismatch", "weights_mismatch")
    ]
    checked = set()
    valued = [h for h in holdings if h.asset_type is not AssetType.DERIVATIVE and h.weight != 0]
    if summary.portfolio_value and valued:
        checked.add("holdings_value_mismatch")
    bases = {h.weight_basis for h in holdings}
    if len(bases) == 1 and next(iter(bases)) in (WeightBasis.PORTFOLIO, WeightBasis.TOTAL):
        checked.add("weights_mismatch")
    return found, checked


def validate_report(
    holdings: Sequence[Holding],
    summary: ReportSummary | None,
    pages: Sequence[str],
    known_isins: set[str] | None = None,
    *,
    known_funds: Set[str] | None = None,
    ocr: bool = False,
) -> ValidationResult:
    """Validate one report's records.

    pages: the document text, one string per page (as the extractor saw it).
    known_isins: ISINs known from the corpus; enables the OCR-safe check.
    known_funds: every fund code on KAP; a held fund that isn't one of them is flagged.
    ocr: the pages were read by OCR, so a missing section heading proves nothing.

    A row-level issue marks that row needs_review. A report-level issue (totals) marks every row
    and the summary needs_review, because we cannot tell which row is wrong.
    """
    issues: list[Issue] = []
    printed = printed_rows(holdings, pages)
    for h in holdings:
        issues.extend(_check_holding(h, pages, known_isins))
        if h.row_no in printed:
            found = check_identity(h, printed[h.row_no], headings=not ocr)
            issues.extend(Issue(code, message, h.row_no) for code, message in found)
            issues.extend(_check_signs(h, printed[h.row_no].lines))
        elif h.page <= len(pages) and quote_in_page(h.quote, pages[h.page - 1]):
            # Every printed line answers for one row. Repeated lots are printed repeatedly.
            message = "another row already uses this printed line: the row is a duplicate"
            issues.append(Issue("duplicate_row", message, h.row_no))
        if known_funds is not None and h.held_fund_code not in {None, *known_funds}:
            message = f"KAP lists no fund with the code {h.held_fund_code}"
            issues.append(Issue("fund_code_unknown", message, h.row_no))

    table, totals = tables(pages)
    if totals:  # otherwise the table's end is unknown, and other tables would look like lost rows
        # A row whose quote wasn't found is flagged for that; its real line is not lost as well.
        unplaced = [abs(h.value) for h in holdings if h.row_no not in printed]
        for line in unused_rows([row.text for row in table], printed.values()):
            values = {abs(n) for n in _numbers_in(line)}
            if (its := next((v for v in unplaced if v in values), None)) is not None:
                unplaced.remove(its)  # one such row excuses one line
                continue
            issues.append(Issue("row_not_extracted", f"printed, but not extracted: {line}"))

    if summary is None:
        issues.append(Issue("summary_missing", "no fund total value table: totals not checked"))
    else:
        if summary.page > len(pages) or not quote_in_page(summary.quote, pages[summary.page - 1]):
            issues.append(Issue("summary_quote_not_found", "summary quote not found"))
        issues.extend(_check_row_weights(holdings, summary))
        issues.extend(_check_totals(holdings, summary))

    return ValidationResult(*mark_flagged(holdings, summary, issues), issues)


def mark_flagged(
    holdings: Sequence[Holding], summary: ReportSummary | None, issues: Sequence[Issue]
) -> tuple[list[Holding], ReportSummary | None]:
    """The records with status needs_review where an issue applies: its row, or everything."""
    report_level = any(i.row_no is None for i in issues)
    flagged_rows = {i.row_no for i in issues if i.row_no is not None}

    def mark(record):
        return record.model_copy(update={"status": Status.NEEDS_REVIEW})

    out_holdings = [mark(h) if report_level or h.row_no in flagged_rows else h for h in holdings]
    out_summary = mark(summary) if summary is not None and report_level else summary
    return out_holdings, out_summary


def check_total_weights(
    holdings: Sequence[Holding],
    summary: ReportSummary | None,
    validated: Sequence[Holding] = (),
) -> list[Issue]:
    """Each stored (FTD) weight against value / total value.

    validate_report runs on the portfolio weights. The standard template prints the total weight in
    its own column, and that one is stored, so a misprint there must be caught here. Measured on
    the September 2026 corpus: none of its 2539 rows is off by more than 0.0003.

    validated: the same rows on the basis validation saw. A derivative's value is notional, so its
    stored weight is compared with its portfolio weight instead.
    """
    if summary is None or not summary.total_value:
        return []
    portfolio = {h.row_no: h.weight for h in validated if h.weight_basis is WeightBasis.PORTFOLIO}
    issues = []
    for h in holdings:
        if h.weight_basis is not WeightBasis.TOTAL:
            continue
        implied, what = h.value / summary.total_value, "value / total value"
        if h.asset_type is AssetType.DERIVATIVE:
            if h.row_no not in portfolio:
                continue
            implied = portfolio[h.row_no] * summary.portfolio_share()
            what = "its portfolio weight x portfolio / total value"
        # A small weight can turn its sign within the tolerance.
        if abs(implied - h.weight) > ROW_WEIGHT_TOLERANCE or implied * h.weight < 0:
            message = f"weight {h.weight:.4f}, but {what} is {implied:.4f}"
            issues.append(Issue("total_weight_mismatch", message, h.row_no))
    return issues
