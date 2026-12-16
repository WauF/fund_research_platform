"""Cut a report into requests a small model can answer (#56).

Two limits matter. The input: SUA has 105 pages, 448,000 characters, and its portfolio table is on
the first two. The answer: a row costs about 430 characters of JSON, so GTM's 418 rows are 180,000.

So only the portfolio table and the total value table are sent. That also keeps the model away from
the tables of what was bought and sold, whose lines look like holdings. They are cut into parts of
at most max_lines printed lines, in front of a section heading where possible, else before a row's
amounts. A later part starts with a line that names the section it continues, because the type of a
row often stands only in that heading. Pages keep their numbers.

Recorded answers are not affected: they answered the whole report and are replayed for exactly that.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from extraction.identity import amounts_in, fold, heading_types

_TABLE_START = re.compile(r"fon portfoy deger\w* tablosu")
_TABLE_END = re.compile(r"toplam deger\w* tablosu")
_TOTAL_VALUE = re.compile(r"^(?:[a-z]\W+)?fon toplam degeri\b.*\d[.,]\d\d")
MIN_LINES = 10  # below this a cut-off answer is not a matter of length


@dataclass(frozen=True)
class Line:
    page: int
    text: str


@dataclass(frozen=True)
class Part:
    lines: tuple[Line, ...]
    continues: str | None = None  # the section the first line is in; None: the part starts it all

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


def table_lines(pages: Sequence[str]) -> list[Line]:
    """The lines from the title of the portfolio table to the fund's total value.

    Whatever isn't found isn't cut: without the first title (Yapı Kredi prints none) the whole
    report is sent, without the total everything after the first title.
    """
    lines = [Line(no, text) for no, page in enumerate(pages, 1) for text in page.splitlines()]
    folded = [fold(line.text) for line in lines]
    start = next((i for i, text in enumerate(folded) if _TABLE_START.search(text)), None)
    if start is None:
        return lines
    title = next((i for i in range(start, len(folded)) if _TABLE_END.search(folded[i])), None)
    if title is None:
        return lines[start:]
    total = next(
        (i for i in range(title + 1, len(folded)) if _TOTAL_VALUE.search(folded[i])), len(lines)
    )
    return lines[start : total + 1]


def split(pages: Sequence[str], max_lines: int) -> list[Part]:
    return cut(Part(tuple(table_lines(pages))), max_lines)


def halve(part: Part) -> list[Part]:
    """The part in two, for an answer that was cut off. One part if it is too short to cut."""
    if len(part.lines) < 2 * MIN_LINES:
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
    headings = [line.text.strip() for line in lines if heading_types(line.text)[0]]
    return headings[-1] if headings else before or ""
