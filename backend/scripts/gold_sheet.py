"""Blank label sheets for the held-out reports, and their conversion to gold files (#64).

    uv run python -m scripts.gold_sheet new PPI       # data/gold/sheets/PPI_2026-09.xlsx, blank
    uv run python -m scripts.gold_sheet check PPI     # read the filled sheet, list the problems
    uv run python -m scripts.gold_sheet convert PPI   # the same, then write the two gold CSVs

The labeller types what the PDF prints, in the PDF's own number format; nothing is converted by
hand. Everything here comes from the sheet and the PDF: no extraction output is read, suggested or
compared, so a label can't be anchored to it. `check` only says where to look again.

Problems are errors (no CSV is written: a missing name, an unreadable number) or warnings (the
report itself may print it like that: a failing ISIN check digit, a total that doesn't add up).
Rules for the labeller: docs/notes/gold-set-rehberi.md, also on the sheet's first tab.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pdfplumber
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from extraction import isin as isin_check
from extraction.evaluate import DRAFT_MARK
from extraction.numbers import NumberFormat, parse_number, parse_percent
from schemas.holding import FUND_CODE, FUND_LIKE, ISIN_SHAPE, AssetType

ROOT = Path(__file__).resolve().parents[2]
PERIOD = "2026-09"
ROWS = 600  # formatted rows on the sheet; more can be typed below them

# The held-out set (docs/notes/gold-set-rehberi.md): KAP page of each report. The PDF's hash comes
# from data/corpus.csv; DSP is not there yet, its PDF has not been opened by anyone.
HELD_OUT = {
    "GPB": "",
    "PGD": "",
    "PPI": "",
    "DSP": "https://kap.org.tr/tr/Bildirim/1672002 (DSP_2026.09.pdf; 'FTD' adlı ikinci ek değil)",
}

NUMBER_FORMATS: dict[str, NumberFormat] = {
    "Türkçe: 1.234.567,89": "tr",
    "İngilizce: 1,234,567.89": "en",
}
RATIOS = {"İki oran: FPD ve FTD": "portfolio", "Tek oran": "unknown"}
ASSET_TYPES = {
    AssetType.EQUITY: "hisse senedi",
    AssetType.BOND: "tahvil, bono, kira sertifikası, VDMK (devlet ve özel sektör)",
    AssetType.FUND: "yatırım fonu katılma payı (GSYF ve GYF dahil)",
    AssetType.ETF: "borsa yatırım fonu (BYF), yerli ve yabancı",
    AssetType.DEPOSIT: "mevduat, katılım hesabı",
    AssetType.REPO: "repo, ters repo, Takasbank para piyasası (TPP)",
    AssetType.DERIVATIVE: "VİOP sözleşmesi, opsiyon, forward",
    AssetType.CASH: "nakit, döviz, nakit teminatı",
    AssetType.OTHER: "kıymetli maden (GUMUS999) ve hiçbirine uymayanlar; nota ne olduğunu yazın",
}

INFO_TAB, ROWS_TAB, SUMMARY_TAB, RULES_TAB = "Bilgi", "Satırlar", "Özet", "Kurallar"
# key, label
INFO = (
    ("fund", "Fon kodu"),
    ("period", "Dönem"),
    ("pdf", "PDF"),
    ("sha256", "PDF sha256"),
    ("kap", "KAP sayfası"),
    ("labeller", "Etiketleyen"),
    ("date", "Tarih (gg.aa.yyyy)"),
    ("numbers", "Rapordaki sayı biçimi"),
    ("ratios", "Rapordaki oran sütunu"),
)
TO_FILL = {"labeller", "date", "numbers", "ratios"}
# key, label, width
COLUMNS = (
    ("page", "Sayfa", 8),
    ("name", "Ad", 44),
    ("asset_type", "Tür", 13),
    ("isin", "ISIN", 17),
    ("instrument_code", "Araç kodu", 13),
    ("held_fund_code", "Fon kodu (KAP)", 15),
    ("currency", "Para birimi", 12),
    ("value", "Değer (basıldığı gibi)", 24),
    ("weight", "Oran % (basıldığı gibi)", 24),
    ("notes", "Not", 44),
)
SUMMARY = (
    ("portfolio_value", "Fon portföy değeri (FPD)"),
    ("cash_equivalents", "Hazır değerler"),
    ("receivables", "Alacaklar"),
    ("other_assets", "Diğer varlıklar"),
    ("liabilities", "Borçlar"),
    ("total_value", "Fon toplam değeri (FTD)"),
)
REQUIRED_SUMMARY = {"portfolio_value", "total_value"}

GOLD_FIELDS = [
    "row_no", "page", "quote", "name", "asset_type", "isin", "instrument_code", "held_fund_code",
    "currency", "value", "weight", "weight_basis", "notes",
]  # fmt: skip
SUMMARY_FIELDS = ["page", "quote", *(key for key, _ in SUMMARY)]

RULES = (
    "Bu dosya yalnızca PDF'e bakılarak doldurulur. Bitene kadar bu fonun çıkarım sonucunu açmayın: "
    "inceleme ekranı, backend/tests/recorded/, docs/notes/veri-bulgulari.md §5. "
    "Yapay zekâya doldurtmayın.",
    "Önce Bilgi sekmesindeki dört boş alanı doldurun.",
    "Fon portföy değeri tablosunda basılı her satır, burada da bir satırdır; sıra rapordaki "
    "gibidir. Aynı kâğıt birkaç kez basılmışsa (alım lotları) her biri ayrı yazılır, toplanmaz.",
    "GRUP TOPLAMI ve ara toplamlar yazılmaz. Alışlar, satışlar, itfalar ve giderler "
    "bölümleri yazılmaz.",
    "Değer ve oran raporda nasıl basılıysa öyle yazılır (977.400,00 ya da 977,400.00). "
    "Çevirmeyin, yuvarlamayın, hesaplamayın. Hücreler metindir, sola yaslanmaları normal.",
    "İşaret: raporda eksi ya da parantez varsa yazın (-64.900,00), yoksa eklemeyin. "
    "Açığa satışta da kural bu. Yalnız Özet'teki borçlarda işaret önemsizdir, program eksi yapar.",
    "Değer sütunu toplam TL değeridir; nominal ya da birim fiyat değil. Para birimi ise "
    "kâğıdın kendi para birimidir (ABD hissesinde USD, değer yine TL).",
    "Vadeli işlemde de değer, oranlardan önceki tutardır: '86.943.780,00 0,00 0,00 0,00' "
    "satırında değer 86.943.780,00'dır, üç sıfır oranlardır.",
    "İki oran varsa (FPD ve FTD): FPD oranını yazın. Satırda yalnız biri basılıysa onu yazın "
    "ve not düşün.",
    "Tek oran varsa: onu yazın, hangi tabana göre olduğunu araştırmayın. Grup içindeki pay "
    "(Grup %) bu oran değildir; 'Grup %' ve 'Toplam %' basan raporda Toplam % yazılır.",
    "Satırda hiç oran basılı değilse oranı boş bırakın ve nota 'oran basılı değil' yazın. "
    "Basılı 0,00 boş değildir, 0,00 yazılır.",
    "Tür: satırın raporda altında durduğu grup başlığına göre (hisse grubundaki altın sertifikası "
    "equity). İstisna: adında 'Borsa Yatırım Fonu' ya da BYF geçen satır, hisse grubunda da "
    "basılsa etf'dir (GMSTR). Açığa satışta ve başlık türü söylemiyorsa kâğıdın kendi türü.",
    "ISIN iki satıra bölünmüşse birleştirin. Raporda basılı değilse boş bırakın: başka yerden "
    "bulup yazmayın. Basılı ISIN hatalı görünüyorsa basılı olanı yazın ve not düşün.",
    "ISIN'siz satırda ad yalnızca kurumun ya da aracın adıdır; tutar, oran, tarih içermez "
    "('TEB A.Ş.', 'VIOP Nakit Teminatı').",
    "Araç kodu: raporda basılı borsa kodu (AEFES, GMSTR). Banka adı kod değildir. Yoksa boş.",
    "Fon kodu: yalnız tür fund ya da etf ise, KAP'taki kod. BYF'de borsa kodundan farklı "
    "olabilir (GMSTR'nin KAP kodu FGS), KAP'tan bakın. Yabancı BYF'de ve bulamazsanız boş "
    "bırakın. Raporda kod basılı değilse nota 'kod KAP'tan' ya da 'kod bulunamadı' yazın.",
    "Döviz ve nakit satırları portföy tablosunda basılıysa, oranı 0 olsa da yazılır. Yalnız "
    "özet tabloda geçen 'hazır değerler' satır olarak yazılmaz.",
    "Emin olmadığınız satırı atlamayın: yazın ve Not sütununda açıklayın. Sonra dönecekseniz not "
    "TASLAK ile başlasın; TASLAK kalan dosya puanlanmaz.",
)


def sheet_path(fund: str, root: Path = ROOT) -> Path:
    return root / "data" / "gold" / "sheets" / f"{fund}_{PERIOD}.xlsx"


def pdf_path(fund: str, root: Path = ROOT) -> Path:
    return root / "data" / "raw" / fund / f"{fund}_{PERIOD}.pdf"


def corpus_row(fund: str, root: Path = ROOT) -> dict[str, str]:
    with open(root / "data" / "corpus.csv", encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r["fund_code"] == fund and r["primary"] == "yes"]
    return rows[0] if rows else {}


# --- the blank sheet ---------------------------------------------------------------------------

_HEAD = PatternFill("solid", fgColor="E7E6E1")
_FILL_IN = PatternFill("solid", fgColor="FFF8DC")
_LINE = Side(style="thin", color="B5B4AE")
_BOX = Border(left=_LINE, right=_LINE, top=_LINE, bottom=_LINE)


def _choices(ws, cells: str, options, message: str) -> None:
    rule = DataValidation(type="list", formula1='"' + ",".join(options) + '"', allow_blank=True)
    rule.error, rule.errorTitle, rule.showErrorMessage = message, "Listeden seçin", True
    ws.add_data_validation(rule)
    rule.add(cells)


def _listed(ws, cell: str, wb: Workbook, column: str, options) -> None:
    """A dropdown whose options contain commas: they have to sit in cells, not in the rule."""
    lists = wb["Listeler"]
    for i, option in enumerate(options, 1):
        lists[f"{column}{i}"] = option
    source = f"Listeler!${column}$1:${column}${len(options)}"
    rule = DataValidation(type="list", formula1=source, allow_blank=True)
    rule.error, rule.errorTitle, rule.showErrorMessage = "Listeden seçin.", "Listeden seçin", True
    ws.add_data_validation(rule)
    rule.add(cell)


def blank_sheet(fund: str, root: Path = ROOT) -> Workbook:
    corpus = corpus_row(fund, root)
    known = {
        "fund": fund,
        "period": PERIOD,
        "pdf": str(pdf_path(fund, root).relative_to(root)),
        "sha256": corpus.get("sha256", ""),
        "kap": corpus.get("kap_url") or HELD_OUT.get(fund, ""),
    }
    wb = Workbook()
    rules = wb.active
    rules.title = RULES_TAB
    rules.column_dimensions["A"].width = 5
    rules.column_dimensions["B"].width = 110
    rules["B1"] = f"{fund}: etiketleme kuralları"
    rules["B1"].font = Font(bold=True, size=14)
    line = 3
    for n, text in enumerate(RULES, 1):
        rules[f"A{line}"], rules[f"B{line}"] = n, text
        rules[f"A{line}"].alignment = Alignment(vertical="top")
        rules[f"B{line}"].alignment = Alignment(wrap_text=True, vertical="top")
        rules.row_dimensions[line].height = 15.5 * (1 + len(text) // 105)
        line += 1
    line += 1
    rules[f"B{line}"] = "Türler"
    rules[f"B{line}"].font = Font(bold=True)
    for kind, meaning in ASSET_TYPES.items():
        line += 1
        rules[f"B{line}"] = f"{kind.value}: {meaning}"

    info = wb.create_sheet(INFO_TAB)
    info.column_dimensions["A"].width = 26
    info.column_dimensions["B"].width = 80
    for i, (key, label) in enumerate(INFO, 1):
        info[f"A{i}"], info[f"B{i}"] = label, known.get(key, "")
        info[f"A{i}"].font = Font(bold=True)
        info[f"B{i}"].number_format = "@"
        info[f"B{i}"].border = _BOX
        if key in TO_FILL:
            info[f"B{i}"].fill = _FILL_IN
            info[f"C{i}"] = "← doldurun"

    table = wb.create_sheet(ROWS_TAB)
    for c, (_, label, width) in enumerate(COLUMNS, 1):
        letter = get_column_letter(c)
        table.column_dimensions[letter].width = width
        head = table[f"{letter}1"]
        head.value, head.font, head.fill = label, Font(bold=True), _HEAD
        head.alignment, head.border = Alignment(wrap_text=True, vertical="center"), _BOX
        for r in range(2, ROWS + 2):
            cell = table[f"{letter}{r}"]
            cell.number_format, cell.border = "@", _BOX
    table.freeze_panes = "C2"
    kinds = get_column_letter([k for k, *_ in COLUMNS].index("asset_type") + 1)
    _choices(
        table, f"{kinds}2:{kinds}{ROWS + 1}", [t.value for t in AssetType],
        "Türlerin anlamı Kurallar sekmesinin sonunda.",
    )  # fmt: skip

    summary = wb.create_sheet(SUMMARY_TAB)
    summary.column_dimensions["A"].width = 30
    summary.column_dimensions["B"].width = 30
    summary.column_dimensions["C"].width = 60
    summary["A1"], summary["B1"] = "Sayfa", ""
    summary["C1"] = "Fon toplam değeri tablosunun sayfası"
    for i, (key, label) in enumerate(SUMMARY, 2):
        summary[f"A{i}"] = label
        if key not in REQUIRED_SUMMARY:
            summary[f"C{i}"] = "raporda yoksa boş bırakın"
    for i in range(1, len(SUMMARY) + 2):
        summary[f"A{i}"].font = Font(bold=True)
        cell = summary[f"B{i}"]
        cell.number_format, cell.border, cell.fill = "@", _BOX, _FILL_IN

    wb.create_sheet("Listeler").sheet_state = "hidden"
    rows = {key: i for i, (key, _) in enumerate(INFO, 1)}
    _listed(info, f"B{rows['numbers']}", wb, "A", list(NUMBER_FORMATS))
    _listed(info, f"B{rows['ratios']}", wb, "B", list(RATIOS))
    return wb


# --- reading a filled sheet --------------------------------------------------------------------


@dataclass
class Labels:
    fund: str
    rows: list[dict[str, str]] = field(default_factory=list)  # GOLD_FIELDS
    summary: dict[str, str] = field(default_factory=dict)  # SUMMARY_FIELDS
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _text(value) -> str:
    return "" if value is None else str(value).strip()


def _typed(value, where: str, errors: list[str]) -> str:
    """A cell as the labeller typed it. One that Excel turned into a number or a date is refused: it
    was read with Excel's own format, so 1,234 may already mean something else, and a code has lost
    its leading zeros. So is a formula."""
    if isinstance(value, str) and value.startswith("="):
        errors.append(f"{where}: hücrede formül var; basılı olanı yazın")
        return ""
    if value is None or isinstance(value, str):
        return _text(value)
    errors.append(f"{where}: Excel bunu sayıya ya da tarihe çevirmiş; hücreyi metin yapıp yazın")
    return ""


def _read_date(value) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    for form in ("%d.%m.%Y", "%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(_text(value), form).date()
        except ValueError:
            continue
    return None


def _money(value: Decimal) -> str:
    return f"{value:.2f}" if value == round(value, 2) else f"{value:f}"


def _plain(value: Decimal) -> str:
    return f"{value:f}"


class _Pages:
    """Printed lines of the PDF, to find each row's quote. A line is given out once."""

    def __init__(self, path: Path) -> None:
        with pdfplumber.open(path) as pdf:
            self.lines = [[ln["text"].strip() for ln in p.extract_text_lines()] for p in pdf.pages]
        self.has_text = any(self.lines)
        self._used: set[tuple[int, int]] = set()

    def quote(self, page: int, typed: str, hints: list[str]) -> tuple[str, str]:
        """(the line that prints `typed`, a doubt about it or "").

        Sure only if the number stands alone, with the same sign, on a line with one of the hints
        (ISIN, code, first word of the name). Anything less is used as well, but said.
        """
        lines = self.lines[page - 1]
        free = [i for i in range(len(lines)) if (page, i) not in self._used]
        words = [h.casefold() for h in hints if h]
        named = {i for i in free if any(w in lines[i].casefold() for w in words)}
        alone = re.compile(rf"(?<![\d.,(\-−–]){re.escape(typed)}(?![.,]?\d)")
        glued = re.compile(rf"(?<![\d.,(\-−–]){re.escape(typed)}")  # GTM: '34,671,034.34100.00%'
        attempts = (
            (alone, named, ""),
            (glued, named, "sayı satırda başka bir sayıya yapışık"),
            (alone, free, "satırda ad, kod ya da ISIN geçmiyor"),
        )
        for pattern, where, doubt in attempts:
            for hit in free:
                if hit in where and pattern.search(lines[hit]):
                    self._used.add((page, hit))
                    return lines[hit], doubt
        return "", ""

    def isins_of(self, page: int, quote: str) -> set[str]:
        """Every ISIN printed on a row's lines: from its quote to the next line with two amounts. A
        split one counts whole ('TRMDLYWWWW' and 'W9' on a later line)."""
        lines = self.lines[page - 1]
        if quote not in lines:
            return set()
        start = lines.index(quote)
        block = [lines[start].upper().split()]
        for line in lines[start + 1 : start + 12]:
            if len(re.findall(r"\d[.,]\d\d(?!\d)", line)) >= 2:
                break
            block.append(line.upper().split())
        whole = {w for words in block for w in words if isin_check.is_valid(w)}
        return whole or {
            head + tail
            for i, words in enumerate(block)
            for head in words
            if re.fullmatch(r"TR[A-Z0-9]{7,9}", head)
            for later in block[i + 1 :]
            for tail in later
            if len(head + tail) == 12 and isin_check.is_valid(head + tail)
        }


def _page(raw, where: str, pages: int, errors: list[str]) -> int | None:
    text = _text(raw)
    if not text.isdigit() or not 1 <= int(text) <= pages:
        errors.append(f"{where}: sayfa 1 ile {pages} arasında bir sayı olmalı, yazılan {text!r}")
        return None
    return int(text)


def read_sheet(path: Path, pdf: Path) -> Labels:
    wb = load_workbook(path)  # formulas as they are: a result Excel never saved would be empty
    info = {key: wb[INFO_TAB][f"B{i}"].value for i, (key, _) in enumerate(INFO, 1)}
    out = Labels(_text(info["fund"]))
    errors, warnings = out.errors, out.warnings

    labeller = _text(info["labeller"])
    labelled_on = _read_date(info["date"])
    fmt = NUMBER_FORMATS.get(_text(info["numbers"]))
    basis = RATIOS.get(_text(info["ratios"]))
    for ok, label in (
        (labeller, "Etiketleyen"),
        (labelled_on, "Tarih (gg.aa.yyyy)"),
        (fmt, "Rapordaki sayı biçimi"),
        (basis, "Rapordaki oran sütunu"),
    ):
        if not ok:
            errors.append(f"Bilgi: '{label}' boş ya da okunamadı")
    digest = hashlib.sha256(pdf.read_bytes()).hexdigest()
    if (expected := _text(info["sha256"])) and expected != digest:
        errors.append(f"{pdf.name} bu sayfanın hazırlandığı PDF değil (sha256 farklı)")
    if errors:
        return out  # without the number format nothing below can be read

    pages = _Pages(pdf)
    if not pages.has_text:
        warnings.append("PDF'te metin yok (taranmış): alıntılar boş kalacak")
    done = f"etiketlendi ({labelled_on.isoformat()}, {labeller}): PDF'ten elle"
    summary, summary_texts = _read_summary(wb[SUMMARY_TAB], fmt, len(pages.lines), out)
    if summary_texts:
        out.summary["quote"], _ = pages.quote(
            int(out.summary["page"]), summary_texts["total_value"], ["toplam"]
        )
        if pages.has_text and not out.summary["quote"]:
            warnings.append("Özet: fon toplam değeri bu sayfanın metninde bulunamadı")

    table = wb[ROWS_TAB]
    values: list[tuple[str, Decimal, Decimal | None]] = []
    for line in table.iter_rows(min_row=2, max_col=len(COLUMNS)):
        cells = dict(zip((k for k, *_ in COLUMNS), (c.value for c in line), strict=True))
        if not any(_text(v) for v in cells.values()):
            continue
        where = f"Satırlar {line[0].row}"
        before = len(errors)
        row = _read_row(cells, where, fmt, len(pages.lines), out)
        if len(errors) > before:
            continue
        value, weight = row["value"], row["weight"]
        typed = _text(cells["value"])
        first_word = (row["name"].split() or [""])[0]
        hints = [row["isin"], row["instrument_code"], first_word]
        quote, doubt = pages.quote(row["page"], typed, hints)
        if pages.has_text and not quote:
            warnings.append(
                f"{where}: {typed} {row['page']}. sayfanın metninde bulunamadı "
                "(işareti de aynı olmalı; ya da aynı satır iki kez yazıldı)"
            )
        elif doubt:
            warnings.append(f"{where}: {doubt}; doğru satır mı, bakın: {quote[:60]}")
        if pages.has_text:
            _check_isin(where, row, quote, pages, warnings)
        values.append((row["asset_type"], value, weight))
        _check_weight(where, row, summary, basis, warnings)
        note = _text(cells["notes"])
        draft = note.upper().startswith(DRAFT_MARK)  # the labeller isn't done with this row
        note = f"{done}; {note}" if note else done
        out.rows.append(
            {
                **{k: str(row[k]) for k in GOLD_FIELDS if k in row},
                "row_no": str(len(out.rows) + 1),
                "quote": quote,
                "value": _money(value),
                "weight": "" if weight is None else _plain(weight),
                "weight_basis": basis,
                "notes": f"{DRAFT_MARK}; {note}" if draft else note,
            }
        )
    if not values and not errors:
        errors.append("Satırlar: hiç satır yok")
    if summary and not errors:
        _check_total(values, summary["portfolio_value"], warnings)
    return out


def _read_row(cells: dict, where: str, fmt: NumberFormat, pages: int, out: Labels) -> dict:
    errors, warnings = out.errors, out.warnings
    labels = {key: label for key, label, _ in COLUMNS}
    for key in ("name", "asset_type", "isin", "instrument_code", "held_fund_code", "currency",
                "notes"):  # fmt: skip
        cells[key] = _typed(cells[key], f"{where}, {labels[key]}", errors)
    row = {
        "page": _page(cells["page"], where, pages, errors),
        "name": " ".join(_text(cells["name"]).split()),
        "asset_type": _text(cells["asset_type"]).lower(),
        "isin": isin_check.normalize(_text(cells["isin"])),
        "instrument_code": _text(cells["instrument_code"]),
        "held_fund_code": _text(cells["held_fund_code"]).upper(),
        "currency": _text(cells["currency"]).upper(),
        "value": None,
        "weight": None,
    }
    note = _text(cells["notes"])
    if not row["name"]:
        errors.append(f"{where}: ad boş")
    if row["asset_type"] not in {t.value for t in AssetType}:
        errors.append(f"{where}: tür {row['asset_type']!r} listede yok")
    if row["currency"] in ("", "TL"):  # reports print TL; ISO says TRY
        row["currency"] = "TRY"
    elif not re.fullmatch(r"[A-Z]{3}", row["currency"]):
        errors.append(f"{where}: para birimi üç harf olmalı (TRY, USD), yazılan {row['currency']}")
    if row["isin"] and not re.fullmatch(ISIN_SHAPE, row["isin"]):
        errors.append(f"{where}: {row['isin']} ISIN biçiminde değil (12 karakter)")
    elif row["isin"] and not isin_check.is_valid(row["isin"]):
        warnings.append(f"{where}: {row['isin']} kontrol hanesi tutmuyor; PDF'e yeniden bakın")
    if code := row["held_fund_code"]:
        if row["asset_type"] not in {t.value for t in FUND_LIKE}:
            errors.append(f"{where}: fon kodu yalnız fund ve etf satırında olur")
        elif not re.fullmatch(FUND_CODE, code):
            errors.append(f"{where}: {code} fon kodu biçiminde değil")
    elif row["asset_type"] == AssetType.FUND.value and not note:
        warnings.append(f"{where}: fon satırında fon kodu yok; bulunamadıysa not düşün")

    for key, label, parse in (("value", "değer", parse_number), ("weight", "oran", parse_percent)):
        before = len(errors)
        typed = _typed(cells[key], f"{where}, {label}", errors)
        try:
            row[key] = parse(typed, fmt)
        except ValueError:
            errors.append(f"{where}: {label} {typed!r} seçilen sayı biçimine uymuyor")
        if len(errors) == before and row[key] is None:
            if key == "value":
                errors.append(f"{where}: değer boş")
            elif "oran basılı değil" not in " ".join(note.casefold().split()):
                errors.append(f"{where}: oran boş; basılı değilse nota 'oran basılı değil' yazın")
    if row["weight"] is not None and abs(row["weight"]) > 1:
        errors.append(f"{where}: oran %100'den büyük")
    return row


def _read_summary(ws, fmt: NumberFormat, pages: int, out: Labels) -> tuple[dict, dict]:
    """The parsed amounts and the texts as typed; both empty if something is wrong."""
    errors = out.errors
    before = len(errors)
    page = _page(ws["B1"].value, "Özet", pages, errors)
    amounts, texts = {}, {}
    for i, (key, label) in enumerate(SUMMARY, 2):
        texts[key] = _typed(ws[f"B{i}"].value, f"Özet, {label}", errors)
        try:
            amount = parse_number(texts[key], fmt)
        except ValueError:
            errors.append(f"Özet: {label} {texts[key]!r} seçilen sayı biçimine uymuyor")
            continue
        if amount is None and key in REQUIRED_SUMMARY:
            errors.append(f"Özet: {label} boş")
            continue
        amounts[key] = amount or Decimal(0)
    if len(errors) > before:
        return {}, {}
    amounts["liabilities"] = -abs(amounts["liabilities"])  # some reports print it as positive
    gap = sum(v for k, v in amounts.items() if k != "total_value") - amounts["total_value"]
    if abs(gap) > 1:
        out.warnings.append(f"Özet: kalemlerin toplamı FTD'den {gap:,.2f} TL farklı")
    out.summary = {"page": str(page), "quote": "", **{k: _money(v) for k, v in amounts.items()}}
    return amounts, texts


def _check_isin(where: str, row: dict, quote: str, pages: _Pages, warnings: list[str]) -> None:
    """The ISIN against the row's own lines: on the page alone, two swapped ones look fine."""
    printed = pages.isins_of(row["page"], quote) if quote else set()
    if printed and row["isin"] not in printed:
        typed = row["isin"] or "boş"
        warnings.append(f"{where}: ISIN {typed}, ama satırda {', '.join(sorted(printed))} basılı")
    elif row["isin"] and quote and not printed:
        warnings.append(f"{where}: {row['isin']} bu satırda bulunamadı; PDF'e yeniden bakın")


def _check_weight(where: str, row: dict, summary: dict, basis: str, warnings: list[str]) -> None:
    """Catches a ratio from the wrong column or line. A hint only: reports have such errors too."""
    weight, value = row["weight"], row["value"]
    if value == 0:
        warnings.append(f"{where}: değer 0; vadeli işlemde değer, üç sıfırın önündeki tutardır")
    if not summary or weight is None or row["asset_type"] == AssetType.DERIVATIVE.value:
        return
    share = {b: value / summary[b] for b in ("portfolio_value", "total_value") if summary[b]}
    if weight == 0:  # normal for a currency row that counts as cash, or a very small one
        if row["asset_type"] != AssetType.CASH.value and any(
            abs(s) >= Decimal("0.0001") for s in share.values()
        ):
            warnings.append(f"{where}: oran 0, ama değeri daha büyük bir orana denk geliyor; bakın")
        return
    if (
        basis == "portfolio"
        and len(share) == 2
        and abs(share["total_value"] - weight) < Decimal("0.00006")  # as printed, two decimals
        and abs(share["portfolio_value"] - weight) > Decimal("0.00006")
    ):
        warnings.append(f"{where}: bu FTD oranı gibi duruyor; FPD sütunundakini yazın")
        return
    bases = ["portfolio_value"] if basis == "portfolio" else ["portfolio_value", "total_value"]
    if all(abs(row["value"] / summary[b] - weight) > Decimal("0.001") for b in bases if summary[b]):
        warnings.append(f"{where}: oran değerle uyuşmuyor; doğru sütun mu, PDF'e yeniden bakın")


def _check_total(values: list, portfolio_value: Decimal, warnings: list[str]) -> None:
    # As in extraction.validation: derivatives and rows with weight 0 are not part of the total.
    counted = [v for kind, v, w in values if kind != AssetType.DERIVATIVE.value and w != 0]
    gap = sum(counted, Decimal(0)) - portfolio_value
    if portfolio_value and abs(gap) / portfolio_value > Decimal("0.005"):
        warnings.append(
            f"Satırların toplamı FPD'den {gap:,.2f} TL "
            f"(%{gap / portfolio_value * 100:.2f}) farklı: "
            "eksik ya da fazla satır var mı, bakın"
        )


# --- commands ----------------------------------------------------------------------------------


def write_gold(labels: Labels, out_dir: Path) -> list[Path]:
    paths = [out_dir / f"{labels.fund}_{PERIOD}{end}.csv" for end in ("", "_summary")]
    for path, fields, rows in (
        (paths[0], GOLD_FIELDS, labels.rows),
        (paths[1], SUMMARY_FIELDS, [labels.summary]),
    ):
        with open(path, "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    return paths


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("new", "check", "convert"))
    parser.add_argument("fund", type=str.upper)
    parser.add_argument("--force", action="store_true", help="overwrite existing gold files")
    args = parser.parse_args(argv)
    sheet, pdf = sheet_path(args.fund, root), pdf_path(args.fund, root)

    if args.command == "new":
        if sheet.exists():  # it may be half filled
            raise SystemExit(f"{sheet} already exists; delete it yourself to start again")
        sheet.parent.mkdir(parents=True, exist_ok=True)
        blank_sheet(args.fund, root).save(sheet)
        print(f"{args.fund}: blank sheet {sheet.relative_to(root)}")
        return 0

    for path in (sheet, pdf):
        if not path.is_file():
            raise SystemExit(f"{path.relative_to(root)} yok")
    labels = read_sheet(sheet, pdf)
    for text in labels.errors:
        print(f"  HATA   {text}")
    for text in labels.warnings:
        print(f"  UYARI  {text}")
    print(
        f"{args.fund}: {len(labels.rows)} satır okundu, "
        f"{len(labels.errors)} hata, {len(labels.warnings)} uyarı"
    )
    if labels.errors:
        return 1
    if args.command == "convert":
        if labels.fund != args.fund:
            raise SystemExit(f"{sheet.name} is for {labels.fund}, not {args.fund}")
        out_dir = root / "data" / "gold"
        existing = [p for p in out_dir.glob(f"{args.fund}_{PERIOD}*.csv")]
        if existing and not args.force:
            raise SystemExit(f"{existing[0].name} already exists; --force overwrites it")
        for path in write_gold(labels, out_dir):
            print(f"  {path.relative_to(root)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
