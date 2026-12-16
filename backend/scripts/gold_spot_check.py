"""The second person's check of a label file: 5 random rows against the PDF (#64).

    uv run python -m scripts.gold_spot_check GPB                 # which rows to look at
    uv run python -m scripts.gold_spot_check GPB --ok --by Ahmet # all five were right

The rows follow from the file's hash, so nobody picks them, and a changed file needs a new check.
--ok adds a line to data/gold/kontrol.csv; scripts.final_evaluation asks for it. A wrong row is not
recorded here: tell the labeller, who corrects the sheet and converts it again.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import random
import sys
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from scripts.gold_review import read_rows, scored_fields
from scripts.ingest_corpus import ROOT

FIELDS = ["fund_code", "gold_sha256", "rows", "checked_by", "checked_on"]
ROWS = 5


def rows_to_check(path: Path) -> tuple[str, list[dict[str, str]]]:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    _, rows, _ = read_rows(path)
    picked = random.Random(digest).sample(rows, min(ROWS, len(rows)))
    return digest, sorted(picked, key=lambda r: int(r["row_no"]))


def main(argv: Sequence[str] | None = None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("fund", type=str.upper)
    parser.add_argument("--ok", action="store_true", help="the five rows were right")
    parser.add_argument("--by", help="who checked them (required with --ok)")
    args = parser.parse_args(argv)
    path = root / "data" / "gold" / f"{args.fund}_2026-09.csv"
    if not path.is_file():
        raise SystemExit(f"no label file {path.relative_to(root)}")
    digest, rows = rows_to_check(path)
    if not args.ok:
        for row in rows:
            print(f"\nrow {row['row_no']}, PDF page {row['page']}: {row['name']}")
            for label, value in scored_fields(row):
                print(f"  {label:20} {value}")
        return 0
    if not (args.by or "").strip():
        parser.error("--ok needs --by")
    if any(args.by.casefold() in r["notes"].split(":")[0].casefold() for r in rows):
        raise SystemExit(f"{args.by} labelled this file; a second person has to check it")
    out = root / "data" / "gold" / "kontrol.csv"
    new = not out.exists()
    with open(out, "a", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        if new:
            writer.writerow(FIELDS)
        numbers = " ".join(r["row_no"] for r in rows)
        writer.writerow([args.fund, digest, numbers, args.by.strip(), date.today().isoformat()])
    print(f"{args.fund}: rows {numbers} checked by {args.by.strip()}, see {out.relative_to(root)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
