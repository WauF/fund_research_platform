"""The EVDS data the project uses, as two files: a gzipped CSV and what it is.

evds.csv.gz: one row per day, one column per series, empty where EVDS has no value.
evds.json: source, when it was fetched, the SHA-256 of the unpacked CSV, and each series' name.

It is in the repo, and inside backend/ because the API image only contains that folder. EVDS allows
publishing its data if the source is named (decision 0016).
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
from dataclasses import dataclass
from datetime import date, datetime
from functools import cache
from pathlib import Path

DATA = Path(__file__).parent / "data"
SOURCE = "TCMB EVDS"
CITATION = (
    "Kaynak: Türkiye Cumhuriyet Merkez Bankası, Elektronik Veri Dağıtım Sistemi (EVDS), "
    "https://evds3.tcmb.gov.tr"
)


class SnapshotError(Exception):
    """The snapshot is missing, damaged, or doesn't cover what was asked."""


@dataclass(frozen=True)
class Snapshot:
    names: dict[str, str]  # series code -> EVDS's own name
    values: dict[str, dict[date, float]]  # series code -> {day: value}, days in order
    start: date
    end: date
    fetched_at: datetime
    sha256: str = ""


def _csv(snapshot: Snapshot) -> bytes:
    codes = sorted(snapshot.names)
    days = sorted({day for code in codes for day in snapshot.values.get(code, {})})
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["date", *codes])
    for day in days:
        row = [snapshot.values.get(code, {}).get(day) for code in codes]
        writer.writerow([day.isoformat(), *("" if v is None else repr(v) for v in row)])
    return out.getvalue().encode()


def save(snapshot: Snapshot, folder: Path = DATA) -> str:
    """Write both files; returns the SHA-256."""
    body = _csv(snapshot)
    sha256 = hashlib.sha256(body).hexdigest()
    about = {
        "source": SOURCE,
        "citation": CITATION,
        "fetched_at": snapshot.fetched_at.isoformat(timespec="seconds"),
        "start": snapshot.start.isoformat(),
        "end": snapshot.end.isoformat(),
        "sha256": sha256,
        "series": dict(sorted(snapshot.names.items())),
    }
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "evds.csv.gz").write_bytes(gzip.compress(body, mtime=0))  # same data, same file
    text = json.dumps(about, ensure_ascii=False, indent=1)
    (folder / "evds.json").write_text(text + "\n", encoding="utf-8")
    return sha256


def load(folder: Path = DATA) -> Snapshot:
    try:
        about = json.loads((folder / "evds.json").read_text(encoding="utf-8"))
        body = gzip.decompress((folder / "evds.csv.gz").read_bytes())
    except FileNotFoundError as exc:
        raise SnapshotError(f"no return data: {exc.filename} is missing") from None
    except (ValueError, OSError, EOFError) as exc:
        raise SnapshotError(f"the return data can't be read: {exc}") from None
    if hashlib.sha256(body).hexdigest() != about["sha256"]:
        raise SnapshotError("evds.csv.gz is not the file evds.json describes (SHA-256 differs)")
    rows = csv.reader(io.StringIO(body.decode()))
    codes = next(rows)[1:]
    if set(codes) != set(about["series"]):
        raise SnapshotError("evds.csv.gz and evds.json list different series")
    values: dict[str, dict[date, float]] = {code: {} for code in codes}
    for day, *cells in rows:
        parsed = date.fromisoformat(day)
        for code, cell in zip(codes, cells, strict=True):
            if cell:
                values[code][parsed] = float(cell)
    return Snapshot(
        names=about["series"],
        values=values,
        start=date.fromisoformat(about["start"]),
        end=date.fromisoformat(about["end"]),
        fetched_at=datetime.fromisoformat(about["fetched_at"]),
        sha256=about["sha256"],
    )


@cache
def current() -> Snapshot:
    """The snapshot in the repo, read once per process."""
    return load()
