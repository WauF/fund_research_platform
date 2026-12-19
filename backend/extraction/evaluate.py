"""Score extracted rows against a hand-labelled gold file (success criterion 1).

Gold files: data/gold/<CODE>_2026-09.csv, one row per printed row of the portfolio table
(docs/notes/gold-set-rehberi.md). Rows are compared as the report prints them: weights on the basis
the gold file uses (FPD), before the conversion to total value.

How rows are matched and scored:
- A predicted row matches a gold row with the same ISIN (or both without one) and the same value.
  Rows without an ISIN (deposits, cash, repo, ...) must also be the same instrument: same currency,
  and the same instrument code if both have one, otherwise the same name (case, punctuation and
  spacing ignored; one name may contain the other as whole words, e.g. "TEB A.Ş." in
  "TEB A.Ş. mevduat"). Without that, any row with the right value would pass, whatever its name.
  Each gold row is matched at most once, so repeated lots (Garanti) are counted one by one; among
  equal candidates the one with the right asset type and fund code is taken first.
  A wrong value or ISIN therefore counts twice: a row the extractor invented and a row it missed.
- A matched row is correct if asset type and fund code also agree, and its quote shows it in the
  report (bad_quotes): a row nobody can find there is not evidence. Precision = correct /
  predicted, recall = correct / gold, F1 their harmonic mean.
- A fund code the report doesn't print is in the label because the labeller looked it up on KAP and
  says so in the note ("kod KAP'tan").
  Extractors are told to leave it empty, so empty is accepted there and counted (unlinked_funds);
  a wrong code is still wrong.
- Weight error is reported separately, in percentage points, over matched rows (target: at most
  0.10 points). Both sides are the ratio as printed. A report with one ratio column is labelled
  "unknown", because the labeller doesn't work out its base; the extractor may (weights.infer_basis)
  and that doesn't change the number, so those are compared too. FPD against FTD is not: that is a
  basis mismatch, counted on its own.
The rules for the final numbers: docs/notes/olcum-kurallari.md.
A gold file that still has draft rows (notes starting with TASLAK) is reported as unverified: its
numbers are not an accuracy measurement.
"""

from __future__ import annotations

import csv
import re
from collections import defaultdict
from collections.abc import Sequence, Set
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from extraction.validation import fund_code_in_quote
from schemas.holding import Holding, WeightBasis

DRAFT_MARK = "TASLAK"


@dataclass(frozen=True)
class GoldRow:
    row_no: int
    name: str
    isin: str | None
    instrument_code: str | None
    currency: str
    value: Decimal
    weight: Decimal | None  # None: the report prints no ratio on this row
    weight_basis: str
    asset_type: str
    held_fund_code: str | None
    draft: bool
    fund_code_printed: bool = True


@dataclass
class Score:
    gold_rows: int
    predicted_rows: int
    matched: int
    correct: int
    weight_errors_pp: list[Decimal] = field(default_factory=list)
    basis_mismatches: int = 0
    weights_printed: int = 0  # gold rows with a ratio
    unlinked_funds: int = 0  # correct rows whose fund code is on KAP but not in the report
    mistakes: list[str] = field(default_factory=list)  # human-readable, for the review
    gold_verified: bool = True

    @property
    def precision(self) -> float:
        return self.correct / self.predicted_rows if self.predicted_rows else 0.0

    @property
    def recall(self) -> float:
        return self.correct / self.gold_rows if self.gold_rows else 0.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if p + r else 0.0

    @property
    def max_weight_error_pp(self) -> Decimal | None:
        return max(self.weight_errors_pp, default=None)

    @property
    def mean_weight_error_pp(self) -> Decimal | None:
        errors = self.weight_errors_pp
        return sum(errors, Decimal(0)) / len(errors) if errors else None


def _from_kap(row: dict[str, str]) -> bool:
    """Did the labeller say that the report doesn't print the fund code ("kod KAP'tan")?

    Only that counts. A quote without the code proves nothing: it can be missing or wrapped.
    """
    note = (row.get("notes") or "").replace("’", "'").casefold()
    printed = fund_code_in_quote(row["held_fund_code"], row["quote"])
    return bool(row["held_fund_code"]) and "kod kap'tan" in note and not printed


def read_gold(path: Path) -> list[GoldRow]:
    with open(path, encoding="utf-8") as f:
        return [
            GoldRow(
                row_no=int(r["row_no"]),
                name=r["name"],
                isin=r["isin"] or None,
                instrument_code=r["instrument_code"] or None,
                currency=r["currency"],
                value=Decimal(r["value"]),
                weight=Decimal(r["weight"]) if r["weight"] else None,
                weight_basis=r["weight_basis"],
                asset_type=r["asset_type"],
                held_fund_code=r["held_fund_code"] or None,
                draft=(r.get("notes") or "").startswith(DRAFT_MARK),
                fund_code_printed=not _from_kap(r),
            )
            for r in csv.DictReader(f)
        ]


def _key(isin: str | None, value: Decimal) -> tuple[str, Decimal]:
    return (isin or "", value.quantize(Decimal("0.01")))


def _words(name: str) -> list[str]:
    # Turkish dotted/dotless I first, or "İŞ" and "iş" would not compare equal after lower().
    lowered = name.replace("İ", "i").replace("I", "ı").lower()
    return re.findall(r"\w+", lowered)


def _same_name(a: str, b: str) -> bool:
    """Equal, or one name appears inside the other as whole words, in order.

    "TEB A.Ş." and "TEB A.Ş. mevduat (vade 01/10/26)" name the same deposit; criterion 1 is about
    getting the right rows, not one naming style. A different bank still fails.
    """
    short, long = sorted((_words(a), _words(b)), key=len)
    n = len(short)
    return n > 0 and any(long[i : i + n] == short for i in range(len(long) - n + 1))


def _same_instrument(h: Holding, g: GoldRow) -> bool:
    """For rows without an ISIN, the value alone does not say which instrument it is."""
    if h.isin or g.isin:
        return True  # the ISIN is already part of the key
    if h.currency != g.currency:
        return False
    if h.instrument_code and g.instrument_code:
        return h.instrument_code.upper() == g.instrument_code.upper()
    return _same_name(h.name, g.name)


def _unlinked(h: Holding, g: GoldRow) -> bool:
    return h.held_fund_code is None and g.held_fund_code is not None and not g.fund_code_printed


def _wrong_fields(h: Holding, g: GoldRow) -> list[str]:
    wrong = []
    if h.asset_type.value != g.asset_type:
        wrong.append("asset_type")
    if h.held_fund_code != g.held_fund_code and not _unlinked(h, g):
        wrong.append("held_fund_code")
    return wrong


def _most_pairs(options: dict[int, list[GoldRow]]) -> dict[int, GoldRow]:
    """Prediction -> gold row, each gold row once, for as many predictions as possible: a later one
    may move an earlier one to another of its options, never push it out."""
    taken: dict[int, int] = {}  # gold row_no -> prediction
    rows = {g.row_no: g for gold in options.values() for g in gold}

    def place(i: int, seen: set[int]) -> bool:
        for g in options[i]:
            if g.row_no in seen:
                continue
            seen.add(g.row_no)
            if g.row_no not in taken or place(taken[g.row_no], seen):
                taken[g.row_no] = i
                return True
        return False

    for i in options:
        place(i, set())
    return {i: rows[row_no] for row_no, i in taken.items()}


def score(
    predicted: Sequence[Holding],
    gold: Sequence[GoldRow],
    bad_quotes: Set[int] = frozenset(),
    dropped: int = 0,
) -> Score:
    """bad_quotes: row numbers of predicted rows whose quote doesn't show the row in the report.
    dropped: rows the extractor gave that could not even be read; they count as wrong ones."""
    unmatched: dict[tuple[str, Decimal], list[GoldRow]] = defaultdict(list)
    for g in gold:
        unmatched[_key(g.isin, g.value)].append(g)

    result = Score(
        len(gold),
        len(predicted) + dropped,
        0,
        0,
        weights_printed=sum(g.weight is not None for g in gold),
        gold_verified=bool(gold) and not any(g.draft for g in gold),
    )

    def candidates(h: Holding) -> list[GoldRow]:
        return [g for g in unmatched.get(_key(h.isin, h.value), []) if _same_instrument(h, g)]

    # Rows that are right in everything are matched first, as many as possible. Otherwise a wrong
    # copy, or a row with a vaguer name, could take the gold row of another, and the score would
    # depend on the order. Among equals the earlier row of the report (row_no) counts.
    order = sorted(range(len(predicted)), key=lambda i: predicted[i].row_no)
    right = {
        i: [g for g in candidates(predicted[i]) if not _wrong_fields(predicted[i], g)]
        for i in order
        if predicted[i].row_no not in bad_quotes
    }
    pairs = _most_pairs(right)
    for g in pairs.values():
        unmatched[_key(g.isin, g.value)].remove(g)
    for i in order:
        if i not in pairs and (left := candidates(predicted[i])):
            g = next((c for c in left if not _wrong_fields(predicted[i], c)), left[0])
            unmatched[_key(g.isin, g.value)].remove(g)
            pairs[i] = g

    for i, h in enumerate(predicted):
        g = pairs.get(i)
        if g is None:
            result.mistakes.append(f"row {h.row_no}: not in gold ({h.isin or h.name}, {h.value})")
            continue
        result.matched += 1
        wrong = _wrong_fields(h, g)
        if h.row_no in bad_quotes:
            wrong.append("quote")
        if wrong:
            result.mistakes.append(f"row {h.row_no} (gold {g.row_no}): wrong {', '.join(wrong)}")
        else:
            result.correct += 1
            result.unlinked_funds += _unlinked(h, g)
        if g.weight is None:
            continue  # nothing printed to compare with
        if g.weight_basis in (h.weight_basis.value, WeightBasis.UNKNOWN.value):
            result.weight_errors_pp.append(abs(h.weight - g.weight) * 100)
        else:
            result.basis_mismatches += 1
    if dropped:
        result.mistakes.append(f"{dropped} row(s) given but not readable")
    for rows in unmatched.values():
        result.mistakes.extend(
            f"gold row {g.row_no}: missed ({g.isin or g.name}, {g.value})" for g in rows
        )
    return result
