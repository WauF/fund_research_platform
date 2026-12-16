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
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from extraction import isin as isin_mod
from extraction.fund_codes import ETF_TICKERS
from schemas.holding import AssetType, Holding

MAX_ROW_LINES = 12  # a name wraps over up to 6 lines; a page footer must not become part of it

_FOLD = str.maketrans("çğıöşüâîû", "cgiosuaiu")


def fold(text: str) -> str:
    """Lower case without Turkish letters or OCR/encoding variants of them: 'İŞ' -> 'is'."""
    text = unicodedata.normalize("NFKC", text).replace("Ġ", "i").replace("ġ", "s")  # ECA's font
    text = text.replace("İ", "i").replace("I", "ı").lower()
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
_ETF = frozenset({_T.ETF})
_DERIVATIVE = frozenset({_T.DERIVATIVE})
_CASH = frozenset({_T.CASH})

# Headings of the six template families, folded. The first pattern that matches the whole heading
# decides, so the narrow ones (nakit teminat, altın mevduat) come before the general ones.
_HEADINGS: tuple[tuple[str, frozenset[AssetType] | None], ...] = (
    (r".*nakit teminat.*", _CASH),
    (r"doviz|dvz", _CASH),
    (r"(altin )?vadeli mevduat|(yp )?mevduat|mevdt", _DEPOSIT),
    (r"katil(im|ma) hesab[iı]|katilma hesaplari|kathes", _DEPOSIT),
    (r"(t\.? ?|ters )?repo( ?/ ?ters repo)?|tpp|satis vaadiyle alis", _REPO),
    (r"(takasbank )?(borsa )?para piyasasi( satis)?", _REPO),
    (r"hisse senetleri|hisse (turk|yabanci)|yabanci hisse senetleri|pay", _EQUITY),
    (r"devlet tahvili( ve (hazine )?bono(lar|lari)?)?|hazine bonosu|bono|tahvil|eurobond", _BOND),
    (r"((ozel sektor|ost\.?|kamu( sektoru)?) ?)?borclanma araclari|borclanma senetleri", _BOND),
    (r"ozel sektor( tahvilleri| kira sertifikalari)?|finansman bono(lari|su)|vdm", _BOND),
    (r"vdmk ?\(.*|dis borclanma araci|yabanci (tahvil|kira ser)|g[oe]s ?\(.*", _BOND),
    (r"(kamu kesimi )?kira sertifika(lari|si)( kiymetler)?|dovize endeksli tahviller", _BOND),
    (r"varliga dayali menkul kiymet(ler)?", _BOND),
    # A bare "YATIRIM FONU" is not here, see _BARE_FUND.
    (r"katilma (belgeleri|paylari)|yatirim fonu katilma paylari", _FUNDS),
    (r"y\.fonu (turk|yabanci)", _FUNDS),
    (r"((yerli|yabanci) )?borsa y(atirim |\.)fon(u|lari)( katilma paylari| turk| yabanci)?", _ETF),
    (r"viop islemleri|opsiyon( sozlesmeleri)?|(vob|viop) sozlesmeleri|turev|futures", _DERIVATIVE),
    (r"option|(call|put) (alim|satim)|swap|forward|turev araclar", _DERIVATIVE),
    (r"viop opsiyon|(viop )?(alim|satim) opsiyonu", _DERIVATIVE),
    # Known headings that don't fix a type; they also end the section above them.
    (r"aciga satis|odunc alma|diger( varliklar)?|varantlar|d\.maden", None),
    (r"yp (varant|hisse)|turev teminat|kiymetli maden", None),
    (r"altin ve (kiymetli|diger (degerli|kiymetli)) madenler|gayrimenkul sertifikasi", None),
    (r"alis vaadiyle satis|yp ters repo satis", None),
    (r"yabanci (sabit getirili )?menkul kiymetler|gelir ortakligi senedi", None),
    (r"yabanci sermaye piyasasi araclari", None),
)
# Two amounts on one line: the next row (perhaps one the extraction missed) or a total. No real
# continuation line in the corpus has more than one.
_AMOUNT = re.compile(
    r"(?<![\d.,/])-?(?:\d{1,3}(?:[.,]\d{3})+|\d+)[.,]\d{2,}(?![.,/]?\d)"  # not a date
)
_TOTAL = re.compile(r"(GRUP |ARA )?TOPLAM(I)?\b", re.IGNORECASE)
# Garanti's heading for fund rows, and also how a long name wraps (USY, under GMSTR). It is a
# heading only right after another heading or a total.
_BARE_FUND = "yatirim fonu"
_COLUMNS = re.compile(r" ihracci nominal.*$")  # Ziraat prints the column names on the same line


def heading_types(line: str) -> tuple[bool, frozenset[AssetType] | None]:
    """(is it a known section heading?, the types it allows). 'C) DEVLET TAHVİLİ' -> bond."""
    if amounts_in(line) >= 2:
        return False, None  # a row: 'VIOP Nakit Teminatı 11.927.534,70 11.927.534,70 100,00 3,58'
    text = _COLUMNS.sub("", fold(line)).rstrip(" :")
    for candidate in (text, _strip_label(text)):
        for pattern, types in _HEADINGS:
            if re.fullmatch(pattern, candidate):
                return True, types
    return False, None


def amounts_in(text: str) -> int:
    """How many decimal numbers a line prints; a row's own line has at least two."""
    return len(_AMOUNT.findall(text))


def is_total(line: str) -> bool:
    """A total, not a row: 'GRUP TOPLAMI 1.250.000,00 ...', 'Tahvil Toplam ...', and the line that
    closes the table, 'FON PORTFÖY DEĞERİ 332.870.561,22 100,00'."""
    return bool(_TOTAL.search(line)) or fold(line).startswith("fon portfoy degeri")


def unused_rows(table: Sequence[str], printed: Iterable[PrintedRow]) -> list[str]:
    """Lines of the portfolio table that print a row's amounts and belong to no extracted row.

    The totals can't show a small loss: GTM's MPARK lot is 0.004% of the fund. Repeated lots are
    counted, so one of two equal lines missing is seen too.
    """
    used = Counter(_squash(line) for row in printed for line in row.lines)
    lost = []
    for line in table:
        # A row has a name; IRB prints a stray '0.00 17750.00' between two of them.
        if amounts_in(line) < 2 or is_total(line) or not re.search(r"[^\W\d_]{2}", line):
            continue
        if used[_squash(line)]:
            used[_squash(line)] -= 1
        else:
            lost.append(line.strip())
    return lost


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
    quoted_to: dict[int, int] = {}  # row_no -> the line its quote ends on
    used: set[int] = set()
    for h in holdings:
        quote = _squash(h.quote)
        if not quote or h.page not in first_of_page:
            continue
        end = first_of_page.get(h.page + 1, len(lines))
        for i in range(first_of_page[h.page], end):
            if i in used or not squashed[i]:
                continue
            if (last := _quote_ends(quote, squashed, i)) is not None:
                start[h.row_no], quoted_to[h.row_no] = i, last
                used.add(i)
                break

    ordered = sorted(used)
    following = dict(zip(ordered, [*ordered[1:], len(lines)], strict=False))  # both empty: no rows
    headings: dict[int, tuple[str, frozenset[AssetType] | None] | None] = {}
    current = None
    after_heading = False
    for i, (_, line) in enumerate(lines):
        if i in used:
            headings[i] = current
            after_heading = False
            continue
        known, types = heading_types(line)
        if after_heading and fold(line) == _BARE_FUND:
            known, types = True, _FUNDS
        total = _TOTAL.match(line.strip())
        if known:
            current = (line.strip(), types)
        elif total:
            current = None  # the section is over; the next heading may be one we don't know
        after_heading = known or bool(total)
    out = {}
    for row_no, i in start.items():
        stop = min(following[i], i + MAX_ROW_LINES)
        own = [lines[i][1]]
        amounts_seen = amounts_in(own[0]) >= 2
        for j in range(i + 1, stop):
            text = lines[j][1]
            # A quote may wrap before its amounts. After them, a line with amounts is another row,
            # also when the quote runs on into it.
            wraps = j <= quoted_to[row_no] and not amounts_seen
            if not wraps and (heading_types(text)[0] or amounts_in(text) >= 2):
                break
            amounts_seen = amounts_seen or amounts_in(text) >= 2
            own.append(lines[j][1])
        heading = headings[i]
        out[row_no] = PrintedRow(tuple(own), *(heading or (None, None)))
    return out


def _quote_ends(quote: str, squashed: Sequence[str], i: int) -> int | None:
    """The line a quote that starts on line i ends on; None if it doesn't start there."""
    text, j = "", i
    while j < len(squashed) and len(text) < len(quote) + len(squashed[i]):
        text += squashed[j]
        j += 1
    at = text.find(quote)
    if not 0 <= at < len(squashed[i]):
        return None
    covered, last = len(squashed[i]), i
    while covered < at + len(quote):
        last += 1
        covered += len(squashed[last])
    return last


_SAYS_ETF = re.compile(r"\bborsa ?y(atirim |\.) ?fonu\b|\bbyf\b|\betf\b")
# Collateral and cash lines often stand after the last section, without a heading of their own.
_SAYS_CASH = re.compile(r"\b(nakit|teminat\w*)\b")
# Printed currency columns and what they mean. Only whole words: F_XAUUSD1026 is not USD.
_CURRENCY_WORDS = {
    "TL": "TRY", "TRY": "TRY", "USD": "USD", "EUR": "EUR", "EURO": "EUR", "AVRO": "EUR",
    "GBP": "GBP", "CHF": "CHF", "CAD": "CAD", "JPY": "JPY",
}  # fmt: skip


def says_etf(lines: Sequence[str]) -> bool:
    """Do a row's printed lines say it is an exchange-traded fund, in words or by a known ticker?

    The numbers are taken out first: they can stand in the middle of a wrapped name (USY prints
    'GMSTR ... GÜMÜŞ BORSA 106.000,00 62.301.500,00 5,18%' and 'YATIRIM FONU' below it).
    """
    words = [w for line in lines for w in line.split() if not re.search(r"\d[.,]\d", w)]
    return known_ticker(lines) is not None or bool(_SAYS_ETF.search(fold(" ".join(words))))


def known_ticker(lines: Sequence[str]) -> str | None:
    """The ticker a row starts with, if fund_codes.ETF_TICKERS knows it.

    Only the first word: a quote that runs into the next row must not turn AEFES into GMSTR.
    """
    first = " ".join(lines).split()[:1]
    return first[0] if first and first[0] in ETF_TICKERS else None


def _currencies(text: str, cash: bool = False) -> set[str]:
    """The currencies a line prints: the words of the table above and, on a cash row, any code
    printed twice at the start ('AUD AUD AUD 142,20 ...'). Other capitals are names: MAD is a fund
    in PBI, not the dirham, and fund rows can start with their code twice too."""
    words = re.findall(r"[A-ZÇĞİÖŞÜ]+", text)
    found = {_CURRENCY_WORDS[w] for w in words if w in _CURRENCY_WORDS}
    first = text.split()[:2]
    if cash and len(first) == 2 and first[0] == first[1] and re.fullmatch(r"[A-Z]{3}", first[0]):
        found.add(_CURRENCY_WORDS.get(first[0], first[0]))
    return found


def fund_code_in(code: str, text: str) -> bool:
    """Is the KAP fund code (or an exchange ticker known for it, GMSTR for FGS) a word in the text?

    'BGP-AK PORTFÖY', '(CKL) YAPI', 'IOO - İŞ' all count; 'BGPX' does not.
    """
    names = {code} | {ticker for ticker, kap in ETF_TICKERS.items() if kap == code}
    return any(re.search(rf"(?<![A-Z0-9]){re.escape(n)}(?![A-Z0-9])", text) for n in names)


def _whole(isin: str, lines: Sequence[str]) -> bool:
    return any(isin in line.upper() for line in lines)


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
        elif h.asset_type is not AssetType.DERIVATIVE and (
            broken := isin_mod.broken_in_lines(printed.lines)
        ):  # options carry codes that only look like ISINs (TROXIST38KV9)
            message = f"the row prints {', '.join(sorted(broken))}, which fails the check digit"
            found.append(("isin_missing", message))
    elif h.isin in in_row and len(in_row) > 1 and not _whole(h.isin, printed.lines):
        message = f"the two halves can be joined as {' or '.join(sorted(in_row))}"
        found.append(("isin_ambiguous", message))
    elif isin_mod.is_valid(h.isin) and h.isin not in in_row:
        says = f"; it prints {', '.join(sorted(in_row))}" if in_row else ""
        found.append(("isin_not_in_row", f"{h.isin} is not printed in this row{says}"))

    if h.held_fund_code is not None:
        code = h.held_fund_code  # not even in the quote: validation says so itself
        if fund_code_in(code, h.quote) and not fund_code_in(code, " ".join(printed.lines)):
            message = f"{h.held_fund_code} is not printed in this row"
            found.append(("fund_code_not_in_row", message))
        elif (
            h.isin and not h.isin.startswith("TR") and h.held_fund_code not in ETF_TICKERS.values()
        ):  # SHE holds the American ETF with the ticker SHE, not itself
            message = f"{h.held_fund_code} is a fund on KAP, but {h.isin} is a foreign security"
            found.append(("fund_code_foreign", message))

    if h.asset_type in (AssetType.EQUITY, AssetType.FUND) and says_etf(printed.lines):
        message = f"{h.asset_type}, but the row says it is an exchange-traded fund"
        found.append(("type_mismatch", message))
    elif (
        headings
        and printed.types is not None
        and h.asset_type not in printed.types
        and not (h.asset_type is AssetType.CASH and _SAYS_CASH.search(fold(printed.lines[0])))
    ):
        found.append(
            ("type_mismatch", f"{h.asset_type}, but it is printed under {printed.heading}")
        )

    own = _currencies(printed.lines[0], cash=h.asset_type is AssetType.CASH)
    if own:
        if h.currency not in own:
            message = f"{h.currency}, but the row prints {', '.join(sorted(own))}"
            found.append(("currency_mismatch", message))
    elif h.currency != "TRY":
        near = _currencies(" ".join([*printed.lines, printed.heading or ""]))
        # SUA prints 'US1921085049 CDE US EQUITY' and no currency column at all.
        from_isin = h.currency == "USD" and (h.isin or "").startswith("US")
        if h.currency not in near and not from_isin:
            found.append(("currency_not_in_row", f"{h.currency} is not printed in this row"))
    return found
