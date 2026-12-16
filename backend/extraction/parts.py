"""Cut a report into requests a small model can answer (#56).

Two limits matter. The input: SUA has 105 pages, 448,000 characters, and its portfolio table is on
the first two. The answer: a row costs about 430 characters of JSON, so GTM's 418 rows are 180,000.

So only two tables are sent: the portfolio, cut into parts of at most max_lines printed lines, and
the total value, always whole and on its own. That also keeps the model away from the tables of what
was bought and sold, whose lines look like holdings. A cut falls in front of a section heading where
possible, else in front of a row's amounts. A later part starts with a line that names the section
it continues, because the type of a row often stands only in that heading. Pages keep their numbers.

Recorded answers are not affected: they answered the whole report and are replayed for exactly that.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from extraction.identity import amounts_in, fold, heading_types, is_total

_ROWS_TITLE = re.compile(r"fon\s*portfoy\s*deger\w*?\s*tablosu")
_TOTALS_TITLE = re.compile(r"toplam\s*deger\w*?\s*tablosu")
_TOTAL_VALUE = re.compile(r"^(?:[a-z]\W+)?fon toplam degeri\b.*\d[.,]\d\d")
TOTALS_LINES = 80  # the longest total value table has 37; more means its end wasn't recognised
MIN_LINES = 10  # below this a cut-off answer is not a matter of length


@dataclass(frozen=True)
class Line:
    page: int
    text: str


@dataclass(frozen=True)
class Part:
    lines: tuple[Line, ...]
    continues: str | None = None  # the section the first line is in; None: the part starts it all
    whole: bool = False  # the total value table: its lines mean nothing apart

    def render(self) -> str:
        """The same page markers as a whole report (llm.render_pages)."""
        out = []
        if self.continues is not None:
            section = f", {self.continues}" if self.continues else ""
            out.append(f"(continued: FON PORTFÖY DEĞERİ TABLOSU{section})")
        page = None
        for line in self.lines:
            if line.page != page:
                page = line.page
                out.append(f"=== PAGE {page} ===")
            out.append(line.text)
        return "\n".join(out)


def _title(folded: Sequence[str], pattern: re.Pattern[str], start: int = 0) -> int | None:
    """The line a table title starts on. It may wrap over two lines. A line with amounts is no
    title: Garanti's total value table has a row 'A. FON PORTFÖY DEĞERİ TABLOSU: 973,...'."""
    for i in range(start, len(folded)):
        if amounts_in(folded[i]):
            continue
        if pattern.search(folded[i]):
            return i
        after = folded[i + 1] if i + 1 < len(folded) else ""
        wrapped = folded[i] and not amounts_in(after) and not pattern.search(after)
        if wrapped and pattern.search(f"{folded[i]} {after}"):
            return i
    return None


def tables(pages: Sequence[str]) -> tuple[list[Line], list[Line]]:
    """The lines of the portfolio table and of the total value table.

    Whatever isn't found isn't cut: without the first title the portfolio starts at the top, and
    without the second (Yapı Kredi prints neither) the first list goes on to the end.
    """
    lines = [Line(no, text) for no, page in enumerate(pages, 1) for text in page.splitlines()]
    folded = [fold(line.text) for line in lines]
    start, totals = _title(folded, _ROWS_TITLE), _title(folded, _TOTALS_TITLE)
    if totals is None:
        return lines[start or 0 :], []
    if start is None or start > totals:
        start = 0
    end = totals + TOTALS_LINES
    for i in range(totals + 1, min(end, len(lines))):
        if _TOTAL_VALUE.search(folded[i]):
            end = i + 1
            break
    return lines[start:totals], lines[totals:end]


def split(pages: Sequence[str], max_lines: int) -> list[Part]:
    rows, totals = tables(pages)
    parts = cut(Part(tuple(rows)), max_lines)
    return [*parts, Part(tuple(totals), whole=True)] if totals else parts


def halve(part: Part) -> list[Part]:
    """The part in two, for an answer that was cut off. One part if it is too short to cut."""
    if part.whole or len(part.lines) < 2 * MIN_LINES:
        return [part]
    return cut(part, (len(part.lines) + 1) // 2)


def cut(part: Part, max_lines: int) -> list[Part]:
    """Parts of at most max_lines lines. Every line ends up in exactly one of them, in order."""
    if max_lines < MIN_LINES:
        raise ValueError(f"max_lines must be at least {MIN_LINES}")
    lines, out = part.lines, []
    start, continues = 0, part.continues
    while len(lines) - start > max_lines:
        end = _cut_at(lines, start, start + max_lines)
        out.append(Part(lines[start:end], continues))
        continues = _section(lines[start:end], continues)
        start = end
    out.append(Part(lines[start:], continues))
    return out


def _cut_at(lines: Sequence[Line], start: int, limit: int) -> int:
    """The last heading in the second half of the window, else the last row start in it."""
    window = range(limit, start + (limit - start) // 2, -1)
    for i in window:
        if heading_types(lines[i].text)[0] and not heading_types(lines[i - 1].text)[0]:
            return i
    for i in window:
        if amounts_in(lines[i].text) >= 2:
            return i
    return limit


def _section(lines: Sequence[Line], before: str | None) -> str:
    """The heading that is open after these lines; "" once a total has closed it."""
    section = before or ""
    for line in lines:
        if heading_types(line.text)[0]:
            section = line.text.strip()
        elif is_total(line.text):
            section = ""
    return section
