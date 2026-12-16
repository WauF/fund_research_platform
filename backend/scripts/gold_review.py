"""Check a gold file row by row against the PDF, in the browser.

    uv run python -m scripts.gold_review TPC                  # writes the review page
    uv run python -m scripts.gold_review TPC --apply ~/Downloads/TPC_review.json --by Akif

The page (evaluations/results/gold_review/<FUND>.html, not committed) shows, for every row, the
strip of the PDF where the row is printed next to the fields the evaluator scores, with numbers in
the report's own format. It also draws a box around every gold row on each page, so a printed row
without a box is a missed row. Mark each row correct or wrong; the page saves the verdicts as a
JSON file.

--apply removes TASLAK from the rows marked correct and lists the rows marked wrong with their
notes. It never changes a field: fixing a wrong row is the labeller's decision, in the CSV.
Each verdict carries a fingerprint of its row (the scored fields and the quote). A row edited after
it was reviewed keeps TASLAK until it is looked at again; the other verdicts stay valid, so fixing
two wrong rows means reviewing those two again, not the whole file.
"""

from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import html
import io
import json
import sys
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

import pdfplumber
from PIL import ImageDraw

from extraction.evaluate import DRAFT_MARK

ROOT = Path(__file__).resolve().parents[2]
GOLD = ROOT / "data" / "gold"
CORPUS = ROOT / "data" / "corpus.csv"
OUT = Path(__file__).resolve().parents[1] / "evaluations" / "results" / "gold_review"
STRIP_HEIGHT = 70  # points below a row's first line: enough for the name and ISIN lines under it


@dataclass
class Located:
    row: dict[str, str]
    page: int
    top: float
    bottom: float


def gold_path(fund: str) -> Path:
    return GOLD / f"{fund}_2026-09.csv"


SCORED = ("isin", "value", "weight", "weight_basis", "asset_type", "held_fund_code",
          "currency", "instrument_code", "name", "quote")  # fmt: skip


def fingerprint(row: dict[str, str]) -> str:
    """Changes whenever a field the evaluator reads (or the quote) changes; notes don't count."""
    text = "\x1f".join([row["row_no"], *(row[f] for f in SCORED)])
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def read_rows(path: Path) -> tuple[list[str], list[dict[str, str]], str]:
    """Field names, rows, and the line ending the file uses (kept when it is written back)."""
    newline = "\r\n" if b"\r\n" in path.read_bytes() else "\n"
    with open(path, encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        return list(reader.fieldnames or []), list(reader), newline


def pdf_for(fund: str) -> Path:
    with open(CORPUS, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["fund_code"] == fund and r["primary"] == "yes":
                return ROOT / r["local_path"]
    raise SystemExit(f"{fund}: no primary report in data/corpus.csv")


def tr_number(text: str, places: int = 2) -> str:
    """'977400.00' -> '977.400,00', as the report prints it."""
    value = Decimal(text)
    sign = "-" if value < 0 else ""
    whole, frac = f"{abs(value):.{places}f}".split(".")
    return f"{sign}{int(whole):,}".replace(",", ".") + "," + frac


def tr_percent(fraction: str) -> str:
    return "%" + tr_number(str(Decimal(fraction) * 100), 2)


def locate(pdf: pdfplumber.PDF, rows: list[dict[str, str]]) -> tuple[list[Located], list[str]]:
    """Each row's printed line on its page, by its verbatim quote."""
    lines = {i + 1: p.extract_text_lines() for i, p in enumerate(pdf.pages)}
    located, missing = [], []
    for row in rows:
        page = int(row["page"])
        quote = row["quote"].strip()
        hit = next((ln for ln in lines.get(page, []) if ln["text"].strip() == quote), None)
        if hit is None:
            missing.append(row["row_no"])
            continue
        located.append(Located(row, page, hit["top"], hit["bottom"]))
    return located, missing


def _png(image) -> str:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return base64.b64encode(buffer.getvalue()).decode()


def strips(pdf: pdfplumber.PDF, located: list[Located]) -> dict[str, list[str]]:
    """row_no -> PNGs of the row: its line and the lines under it, up to the next gold row.

    The tables are as wide as a landscape page, so one strip would be shrunk to half size in the
    browser. Each strip is cut into a left half (name, ISIN) and a right half (value, percentages),
    shown one under the other. A box marks the row's own line.
    """
    dpi = 150
    scale = dpi / 72
    out = {}
    for i, loc in enumerate(located):
        page = pdf.pages[loc.page - 1]
        nxt = located[i + 1] if i + 1 < len(located) else None
        end = loc.top + STRIP_HEIGHT
        if nxt and nxt.page == loc.page:
            end = min(end, nxt.top - 1)
        top = max(loc.top - 3, 0)
        box = (0, top, page.width, min(max(end, loc.bottom + 2), page.height))
        image = page.crop(box).to_image(resolution=dpi).original.convert("RGB")
        draw = ImageDraw.Draw(image)
        y0, y1 = (loc.top - 2 - top) * scale, (loc.bottom + 1 - top) * scale
        draw.rectangle((1, y0, image.width - 2, y1), outline=(0, 0, 0), width=2)
        half = image.width // 2
        overlap = int(20 * scale)  # a number cut in the middle shows whole in one of the halves
        out[loc.row["row_no"]] = [
            _png(image.crop((0, 0, half + overlap, image.height))),
            _png(image.crop((half - overlap, 0, image.width, image.height))),
        ]
    return out


def page_overviews(pdf: pdfplumber.PDF, located: list[Located]) -> list[tuple[int, str]]:
    """Each page that has gold rows, with a numbered box around every gold row."""
    scale = 100 / 72
    out = []
    for page_no in sorted({loc.page for loc in located}):
        page = pdf.pages[page_no - 1]
        image = page.to_image(resolution=100).original.convert("RGB")
        draw = ImageDraw.Draw(image)
        for loc in (x for x in located if x.page == page_no):
            y0, y1 = (loc.top - 2) * scale, (loc.bottom + 2) * scale
            draw.rectangle((2, y0, image.width - 3, y1), outline=(0, 0, 0), width=3)
            draw.rectangle((2, y0, 30, y1), fill=(0, 0, 0))
            draw.text((5, y0 + 1), loc.row["row_no"], fill=(255, 255, 255))
        out.append((page_no, _png(image)))
    return out


def scored_fields(row: dict[str, str]) -> list[tuple[str, str]]:
    """The fields the evaluator scores (extraction/evaluate.py), in the report's number format."""
    fields = [
        ("ISIN", row["isin"] or "— (yok)"),
        ("Değer", tr_number(row["value"])),
        (
            f"Oran ({row['weight_basis']})",
            tr_percent(row["weight"]) if row["weight"] else "— (basılı değil)",
        ),
        ("Tür", row["asset_type"]),
        ("Fon kodu", row["held_fund_code"] or "—"),
    ]
    if not row["isin"]:  # rows without an ISIN are matched by currency and code or name
        fields += [
            ("Para birimi", row["currency"]),
            ("Araç kodu", row["instrument_code"] or "—"),
            ("Ad", row["name"]),
        ]
    return fields


def render(fund: str, gold: Path, pdf_path: Path) -> tuple[str, list[str]]:
    _, rows, _ = read_rows(gold)
    with pdfplumber.open(pdf_path) as pdf:
        located, missing = locate(pdf, rows)
        images = strips(pdf, located)
        overviews = page_overviews(pdf, located)
    cards = []
    for row in rows:
        draft = row["notes"].startswith(DRAFT_MARK)
        image = images.get(row["row_no"])
        strip = (
            "".join(
                f'<img alt="Satır {row["row_no"]}, PDF sayfa {row["page"]}, {side} yarı" '
                f'src="data:image/png;base64,{png}">'
                for side, png in zip(("sol", "sağ"), image, strict=True)
            )
            if image
            else '<p class="warn">⚠ Alıntı sayfada bulunamadı: satırı PDF\'te elle bulun.</p>'
        )
        table = "".join(
            f"<tr><th>{html.escape(k)}</th><td>{html.escape(v)}</td></tr>"
            for k, v in scored_fields(row)
        )
        status = "" if draft else '<span class="badge">zaten doğrulanmış</span>'
        cards.append(
            f'<section class="card" data-row="{row["row_no"]}" data-fp="{fingerprint(row)}">'
            f"<h2>Satır {row['row_no']} · sayfa {row['page']} {status}</h2>{strip}"
            f"<table>{table}</table>"
            f'<p class="notes">Not: {html.escape(row["notes"] or "—")}</p>'
            '<div class="actions">'
            '<button class="ok" type="button">✓ Doğru <kbd>D</kbd></button>'
            '<button class="bad" type="button">✗ Yanlış <kbd>Y</kbd></button>'
            '<input class="note" placeholder="Yanlışsa ne yanlış?" aria-label="Not">'
            '<span class="verdict" aria-live="polite"></span></div></section>'
        )
    pages = "".join(
        f'<figure><img alt="Sayfa {n}" src="data:image/png;base64,{png}">'
        f"<figcaption>Sayfa {n}</figcaption></figure>"
        for n, png in overviews
    )
    page = TEMPLATE.format(
        fund=fund,
        n=len(rows),
        drafts=sum(r["notes"].startswith(DRAFT_MARK) for r in rows),
        pdf=html.escape(str(pdf_path.relative_to(ROOT))),
        pages=pages,
        cards="".join(cards),
    )
    return page, missing


def apply(gold: Path, verdicts: dict, by: str, today: date) -> tuple[int, list[str]]:
    """Remove TASLAK from rows marked correct. Returns (rows changed, lines to report)."""
    fields, rows, newline = read_rows(gold)
    marks = verdicts.get("rows", {})
    changed, report = 0, []
    for row in rows:
        mark = marks.get(row["row_no"])
        if not mark:
            continue
        if mark.get("fp") != fingerprint(row):
            report.append(f"row {row['row_no']}: edited since it was reviewed, review it again")
        elif not mark["ok"]:
            report.append(f"row {row['row_no']} wrong: {mark.get('note') or '(no note)'}")
        elif row["notes"].startswith(DRAFT_MARK):
            rest = row["notes"][len(DRAFT_MARK) :].lstrip("; ")
            done = f"doğrulandı ({today.isoformat()}, {by}): PDF ile"
            row["notes"] = f"{done}; {rest}" if rest else done
            changed += 1
    with open(gold, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, lineterminator=newline)
        writer.writeheader()
        writer.writerows(rows)
    return changed, report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("fund")
    parser.add_argument("--apply", type=Path, help="verdicts JSON saved by the review page")
    parser.add_argument("--by", help="who checked the rows (required with --apply)")
    args = parser.parse_args(argv)
    gold = gold_path(args.fund)
    if not gold.exists():
        raise SystemExit(f"no gold file {gold}")

    if args.apply:
        if not args.by:
            raise SystemExit("--by is required with --apply")
        verdicts = json.loads(args.apply.read_text(encoding="utf-8"))
        if verdicts.get("fund") != args.fund:
            raise SystemExit(f"{args.apply} is for {verdicts.get('fund')}, not {args.fund}")
        changed, report = apply(gold, verdicts, args.by, date.today())
        _, rows, _ = read_rows(gold)
        left = sum(r["notes"].startswith(DRAFT_MARK) for r in rows)
        print(f"{args.fund}: {changed} rows marked checked, {left} still {DRAFT_MARK}")
        for line in report:
            print(f"  {line}")
        if report:
            print(f"  fix wrong rows in {gold.name}, make the page again, review those rows again")
        return 0

    page, missing = render(args.fund, gold, pdf_for(args.fund))
    OUT.mkdir(parents=True, exist_ok=True)
    out = OUT / f"{args.fund}.html"
    out.write_text(page, encoding="utf-8")
    print(f"{args.fund}: review page {out.relative_to(ROOT)}")
    if missing:
        print(f"  quote not found on its page for rows {', '.join(missing)}: check them by hand")
    return 0


TEMPLATE = """<!doctype html>
<html lang="tr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{fund} gold kontrolü</title>
<style>
:root {{ --bg:#fafaf8; --fg:#1c1c1a; --muted:#5d5d58; --card:#fff; --line:#d6d5cf; --img:#fff; }}
@media (prefers-color-scheme: dark) {{
  :root {{ --bg:#191917; --fg:#ecebe6; --muted:#a7a69f; --card:#242421; --line:#3d3c38; }}
}}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--bg); color:var(--fg); font:15px/1.45 system-ui,sans-serif; }}
header {{ position:sticky; top:0; z-index:2; background:var(--bg);
  border-bottom:1px solid var(--line); padding:10px 16px;
  display:flex; gap:12px; flex-wrap:wrap; align-items:center; }}
header h1 {{ font-size:17px; margin:0; }}
main {{ max-width:1400px; margin:0 auto; padding:16px; }}
.help {{ color:var(--muted); }}
.card {{ background:var(--card); border:2px solid var(--line); border-radius:8px; padding:12px;
  margin:14px 0; }}
.card.focus {{ outline:3px solid var(--fg); }}
.card[data-verdict=ok] {{ border-style:solid; }}
.card[data-verdict=bad] {{ border-style:dashed; border-width:3px; }}
.card h2 {{ font-size:15px; margin:0 0 8px; }}
.card img {{ display:block; width:100%; background:var(--img); border:1px solid var(--line);
  margin-bottom:4px; }}
table {{ border-collapse:collapse; margin:8px 0; }}
th {{ text-align:left; color:var(--muted); font-weight:500; padding:2px 14px 2px 0; }}
td {{ font:15px ui-monospace,monospace; }}
.notes {{ color:var(--muted); margin:4px 0; }}
.actions {{ display:flex; gap:8px; flex-wrap:wrap; align-items:center; }}
button {{ font:inherit; padding:6px 12px; border-radius:6px; border:2px solid var(--fg);
  background:var(--card); color:var(--fg); cursor:pointer; }}
button[aria-pressed=true] {{ background:var(--fg); color:var(--bg); }}
.note {{ flex:1; min-width:180px; font:inherit; padding:6px; border:1px solid var(--line);
  background:var(--card); color:var(--fg); border-radius:6px; }}
.verdict {{ font-weight:600; }}
.badge {{ font-size:12px; border:1px solid var(--fg); border-radius:10px; padding:1px 8px; }}
.warn {{ font-weight:600; }}
details {{ margin:10px 0; }}
figure {{ margin:10px 0; }}
figure img {{ width:100%; border:1px solid var(--line); background:#fff; }}
kbd {{ font-size:12px; border:1px solid currentColor; border-radius:3px; padding:0 4px; }}
</style></head><body>
<header><h1>{fund} · {n} satır · {drafts} TASLAK</h1>
<span id="progress" aria-live="polite"></span>
<label><input type="checkbox" id="only-open"> sadece bakılmayanlar</label>
<button type="button" id="export">⬇ Kararları kaydet</button></header>
<main>
<p class="help">PDF: <code>{pdf}</code>. Her satırda üstteki PDF şeridini alttaki
alanlarla karşılaştırın; sayılar raporun yazdığı biçimde. Oran FPD'dir: satırda FTD de
basılıysa sondan ikinci yüzde, FTD basılı değilse (ör. VİOP teminatı) sonuncu.
Klavye: <kbd>D</kbd> doğru, <kbd>Y</kbd> yanlış (sonra nota yazın),
<kbd>J</kbd>/<kbd>K</kbd> sonraki / önceki. Bitince "Kararları kaydet", sonra:
<code>uv run python -m scripts.gold_review {fund}
--apply ~/Downloads/{fund}_review.json --by ADINIZ</code></p>
<details><summary><strong>Eksik satır kontrolü</strong>: her gold satırının etrafında
numaralı kutu var; kutusuz bir değer satırı = gold'da eksik satır.</summary>{pages}</details>
{cards}
</main>
<script>
const FUND = "{fund}", KEY = "gold-review:" + FUND;
let state = {{}};
try {{ state = JSON.parse(localStorage.getItem(KEY) || "{{}}"); }} catch (e) {{ state = {{}}; }}
const cards = [...document.querySelectorAll(".card")];
// A verdict belongs to the row as it was reviewed: drop it if the row was edited since.
const fps = Object.fromEntries(cards.map(c => [c.dataset.row, c.dataset.fp]));
for (const row of Object.keys(state)) if (state[row].fp !== fps[row]) delete state[row];
let focus = 0;
function save() {{ try {{ localStorage.setItem(KEY, JSON.stringify(state)); }} catch (e) {{}} }}
function paint(card) {{
  const s = state[card.dataset.row];
  card.dataset.verdict = s ? (s.ok ? "ok" : "bad") : "";
  card.querySelector(".ok").setAttribute("aria-pressed", String(!!s && s.ok));
  card.querySelector(".bad").setAttribute("aria-pressed", String(!!s && !s.ok));
  card.querySelector(".verdict").textContent = s ? (s.ok ? "✓ doğru" : "✗ yanlış") : "";
  if (s && s.note) card.querySelector(".note").value = s.note;
}}
function progress() {{
  const done = Object.keys(state).length, bad = Object.values(state).filter(s => !s.ok).length;
  document.getElementById("progress").textContent =
    done + "/" + cards.length + " bakıldı, " + bad + " yanlış";
  const only = document.getElementById("only-open").checked;
  cards.forEach(c => c.hidden = only && !!state[c.dataset.row]);
}}
function mark(card, ok) {{
  const note = card.querySelector(".note").value.trim();
  state[card.dataset.row] = {{ ok, note, fp: card.dataset.fp }};
  save(); paint(card); progress();
  if (ok) move(1); else card.querySelector(".note").focus();
}}
function move(step) {{
  cards[focus].classList.remove("focus");
  focus = Math.max(0, Math.min(cards.length - 1, focus + step));
  cards[focus].classList.add("focus");
  cards[focus].scrollIntoView({{ block: "center", behavior: "smooth" }});
}}
cards.forEach((card, i) => {{
  card.querySelector(".ok").onclick = () => {{ focus = i; mark(card, true); }};
  card.querySelector(".bad").onclick = () => {{ focus = i; mark(card, false); }};
  card.querySelector(".note").oninput = e => {{
    const s = state[card.dataset.row]; if (s) {{ s.note = e.target.value; save(); }}
  }};
  paint(card);
}});
document.addEventListener("keydown", e => {{
  if (e.target.tagName === "INPUT") {{ if (e.key === "Escape") e.target.blur(); return; }}
  const k = e.key.toLowerCase();
  if (!["d", "y", "j", "k"].includes(k) || e.metaKey || e.ctrlKey || e.altKey) return;
  e.preventDefault();  // or the "y" lands in the note box that marking a row wrong focuses
  if (k === "d") mark(cards[focus], true);
  else if (k === "y") mark(cards[focus], false);
  else if (k === "j") move(1);
  else if (k === "k") move(-1);
}});
document.getElementById("only-open").onchange = progress;
document.getElementById("export").onclick = () => {{
  const blob = new Blob([JSON.stringify({{ fund: FUND, rows: state }}, null, 1)],
    {{ type: "application/json" }});
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = FUND + "_review.json"; a.click();
}};
cards[0].classList.add("focus"); progress();
</script></body></html>
"""


if __name__ == "__main__":
    sys.exit(main())
