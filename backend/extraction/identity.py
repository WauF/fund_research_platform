"""Is a row the instrument the report prints? Checks of ISIN, asset type and currency (#55).

The numbers of a row are checked against its quote (extraction.validation). A wrong ISIN or type
with the right numbers passed all of that, and look-through then merged the row with another
instrument, or never opened a fund (GMSTR as a plain equity in SUA and USY).

Each row is tied to its own printed lines: from its quote to the next row's quote. Checking the
whole page instead would miss two rows that swapped their ISINs. The type is checked against the
heading of the section the row is in ("C) DEVLET TAHVİLİ VE BONOLAR", "TERS REPO"). Headings that
don't decide a type (AÇIĞA SATIŞ, DİĞER) or aren't known check nothing: this module only speaks up
when the report says something else.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

from extraction import isin as isin_mod
from extraction.fund_codes import ETF_TICKERS
from schemas.holding import AssetType, Holding

MAX_ROW_LINES = 12  # a name wraps over up to 6 lines; a page footer must not become part of it

_FOLD = str.maketrans("çğıöşüâîû", "cgiosuaiu")


def fold(text: str) -> str:
    """Lower case without Turkish letters or OCR/encoding variants of them: 'İŞ' -> 'is'."""
    text = unicodedata.normalize("NFKC", text).replace("İ", "i").replace("I", "ı").lower()
    return re.sub(r"\s+", " ", text.translate(_FOLD)).strip()


def _squash(text: str) -> str:
    return fold(text).replace(" ", "")


@dataclass(frozen=True)
class PrintedRow:
    lines: tuple[str, ...]  # from the quote's line to the line before the next row
    heading: str | None  # the known heading of its section, as printed
    types: frozenset[AssetType] | None  # what that heading allows; None: it doesn't say


_T = AssetType
_EQUITY = frozenset({_T.EQUITY, _T.ETF})  # ETFs are traded like shares: SUA prints GMSTR there
_BOND = frozenset({_T.BOND})
_REPO = frozenset({_T.REPO})
_DEPOSIT = frozenset({_T.DEPOSIT})
_FUNDS = frozenset({_T.FUND, _T.ETF})
_DERIVATIVE = frozenset({_T.DERIVATIVE})
_CASH = frozenset({_T.CASH})

# Headings of the six template families, folded. The first pattern that matches the whole heading
# decides, so the narrow ones (nakit teminat, altın mevduat) come before the general ones.
_HEADINGS: tuple[tuple[str, frozenset[AssetType] | None], ...] = (
    (r".*nakit teminat.*", _CASH),
    (r"doviz|dvz", _CASH),
    (r"(altin )?vadeli mevduat|(h\. ?)?mevduat|mevdt", _DEPOSIT),
    (r"katil(im|ma) hesab[iı]|katilma hesaplari|kathes", _DEPOSIT),
    (r"(t\.? ?|ters )?repo( ?/ ?ters repo)?|tpp|satis vaadiyle alis", _REPO),
    (r"(takasbank )?(borsa )?para piyasasi( satis)?", _REPO),
    (r"hisse senetleri|hisse (turk|yabanci)|yabanci hisse senetleri|pay", _EQUITY),
    (r"devlet tahvili( ve (hazine )?bono(lar|lari)?)?|hazine bonosu|bono|tahvil|eurobond", _BOND),
    (r"borclanma (senetleri|araclari)|(ozel sektor|ost\.?|kamu) ?(borclanma araclari)", _BOND),
    (r"ozel sektor( tahvilleri| kira sertifikalari)?|finansman bonolari|vdm", _BOND),
    (r"(kamu kesimi )?kira sertifika(lari|si)( kiymetler)?|dovize endeksli tahviller", _BOND),
    (r"varliga dayali menkul kiymet(ler)?", _BOND),
    # A bare "YATIRIM FONU" is not here: it is also how a long fund name wraps (USY, under GMSTR).
    (r"katilma (belgeleri|paylari)|yatirim fonu katilma paylari", _FUNDS),
    (r"y\.fonu (turk|yabanci)|((yerli|yabanci) )?borsa y(atirim |\.)fonu.*", _FUNDS),
    (r"viop islemleri|opsiyon( sozlesmeleri)?|(vob|viop) sozlesmeleri|turev|futures", _DERIVATIVE),
    (r"option|(call|put) (alim|satim)|swap", _DERIVATIVE),
    # Known headings that don't fix a type; they also end the section above them.
    (r"aciga satis|odunc alma|diger( varliklar)?|varantlar|d\.maden|kiymetli maden", None),
    (r"altin ve (kiymetli|diger degerli) madenler|gayrimenkul sertifikasi", None),
    (r"alis vaadiyle satis|yp ters repo satis", None),
    (r"yabanci (sabit getirili )?menkul kiymetler|gelir ortakligi senedi", None),
)
_TOTAL = re.compile(r"(GRUP |ARA )?TOPLAM(I)?\b", re.IGNORECASE)
_COLUMNS = re.compile(r" ihracci nominal.*$")  # Ziraat prints the column names on the same line


def heading_types(line: str) -> tuple[bool, frozenset[AssetType] | None]:
    """(is it a known section heading?, the types it allows). 'C) DEVLET TAHVİLİ' -> bond."""
    text = _COLUMNS.sub("", fold(line)).rstrip(" :")
    for candidate in (text, _strip_label(text)):
        for pattern, types in _HEADINGS:
            if re.fullmatch(pattern, candidate):
                return True, types
    return False, None


def _strip_label(text: str) -> str:
    """Without the list label: 'a) ', 'b - ', 'b.1.', 'b1.', 'g.1.', 'h.'."""
    return re.sub(r"^[a-z]{1,2}(?:\)|\.?\d*\.| ?-) ?(?:\d+\.)?\s*", "", text)


def printed_rows(holdings: Sequence[Holding], pages: Sequence[str]) -> dict[int, PrintedRow]:
    """row_no -> its printed lines and heading. A row whose quote isn't on its page is left out:
    validation flags it for that."""
    lines = [(no, line) for no, page in enumerate(pages, 1) for line in page.splitlines()]
    squashed = [_squash(line) for _, line in lines]
    first_of_page: dict[int, int] = {}
    for i, (no, _) in enumerate(lines):
        first_of_page.setdefault(no, i)

    start: dict[int, int] = {}  # row_no -> line index
    used: set[int] = set()
    for h in holdings:
        quote = _squash(h.quote)
        if not quote or h.page not in first_of_page:
            continue
        end = first_of_page.get(h.page + 1, len(lines))
        for i in range(first_of_page[h.page], end):
            if i not in used and squashed[i] and _starts_in(quote, squashed, i):
                start[h.row_no] = i
                used.add(i)
                break

    ordered = sorted(used)
    following = dict(zip(ordered, [*ordered[1:], len(lines)], strict=False))  # both empty: no rows
    headings: dict[int, tuple[str, frozenset[AssetType] | None] | None] = {}
    current = None
    for i, (_, line) in enumerate(lines):
        if i in used:
            headings[i] = current
        else:
            known, types = heading_types(line)
            if known:
                current = (line.strip(), types)
            elif _TOTAL.match(line.strip()):
                current = None  # the section is over; the next heading may be one we don't know
    out = {}
    for row_no, i in start.items():
        stop = min(following[i], i + MAX_ROW_LINES)
        own = [lines[i][1]]
        for j in range(i + 1, stop):
            if heading_types(lines[j][1])[0]:
                break
            own.append(lines[j][1])
        heading = headings[i]
        out[row_no] = PrintedRow(tuple(own), *(heading or (None, None)))
    return out


def _starts_in(quote: str, squashed: Sequence[str], i: int) -> bool:
    """Does the quote start on line i? It may run over the following lines."""
    text, j = "", i
    while j < len(squashed) and len(text) < len(quote) + len(squashed[i]):
        text += squashed[j]
        j += 1
    return 0 <= text.find(quote) < len(squashed[i])


_SAYS_ETF = re.compile(r"\bborsa ?y(atirim |\.) ?fonu\b|\bbyf\b")
# Collateral and cash lines often stand after the last section, without a heading of their own.
_SAYS_CASH = re.compile(r"\b(nakit|teminat\w*)\b")
# Printed currency columns and what they mean. Only whole words: F_XAUUSD1026 is not USD.
_CURRENCY_WORDS = {
    "TL": "TRY", "TRY": "TRY", "USD": "USD", "EUR": "EUR", "EURO": "EUR", "AVRO": "EUR",
    "GBP": "GBP", "CHF": "CHF", "CAD": "CAD", "JPY": "JPY",
}  # fmt: skip


def _currencies(text: str) -> set[str]:
    words = re.findall(r"[A-ZÇĞİÖŞÜ]+", text)
    return {_CURRENCY_WORDS[w] for w in words if w in _CURRENCY_WORDS}


def check_identity(
    h: Holding, printed: PrintedRow, *, headings: bool = True
) -> list[tuple[str, str]]:
    """(code, message) for everything the printed row contradicts.

    headings: False for OCR text. It loses headings (NJR keeps only "Tahvil" of six sections), and
    then the last one that was read would speak for rows of other sections.
    """
    found: list[tuple[str, str]] = []
    in_row = isin_mod.find_in_lines(printed.lines)
    if h.isin is None:
        if in_row:
            found.append(("isin_missing", f"the row prints {', '.join(sorted(in_row))}"))
    elif isin_mod.is_valid(h.isin) and h.isin not in in_row:
        says = f"; it prints {', '.join(sorted(in_row))}" if in_row else ""
        found.append(("isin_not_in_row", f"{h.isin} is not printed in this row{says}"))

    ticker = h.instrument_code in ETF_TICKERS
    if h.asset_type is AssetType.EQUITY and (
        ticker or _SAYS_ETF.search(fold(" ".join([h.name, *printed.lines])))
    ):
        found.append(("type_mismatch", "equity, but the row says it is an exchange-traded fund"))
    elif (
        headings
        and printed.types is not None
        and h.asset_type not in printed.types
        and not (h.asset_type is AssetType.CASH and _SAYS_CASH.search(fold(printed.lines[0])))
    ):
        found.append(
            ("type_mismatch", f"{h.asset_type}, but it is printed under {printed.heading}")
        )

    own = _currencies(printed.lines[0])
    near = own | _currencies(" ".join([*printed.lines, printed.heading or ""]))
    if h.currency != "TRY":
        foreign_isin = h.isin is not None and h.isin[:2] == h.currency[:2]  # US... for USD
        if h.currency not in near and not foreign_isin:
            found.append(("currency_not_in_row", f"{h.currency} is not printed in this row"))
    elif own and "TRY" not in own:
        found.append(("currency_mismatch", f"TRY, but the row prints {', '.join(sorted(own))}"))
    return found
