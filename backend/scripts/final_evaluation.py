"""The final accuracy table (criterion 1): baseline, LLM and the whole pipeline, one command.

    uv run python -m scripts.final_evaluation development          # the 4 reports we built on
    uv run python -m scripts.final_evaluation held-out             # only once the rules are frozen
    uv run python -m scripts.final_evaluation held-out --llm live  # calls the model in LLM_*

The rules are docs/notes/olcum-kurallari.md; this file follows them. The held-out set is refused
while the rules are not frozen, a label file is missing or still has TASLAK rows, or the code has
uncommitted changes: a number nobody can reproduce, or rules written after seeing it, prove nothing.

A report an extractor can't read is not skipped: it counts as zero rows found. The result goes to
data/evaluation/<set>_<commit>.json with the hash of every input, next to a Markdown table, and is
never overwritten.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from extraction.baseline import UnsupportedTemplate, parse_report
from extraction.evaluate import GoldRow, Score, read_gold, score
from extraction.llm import PROMPT_VERSION, LLMClient, extract_with_llm, validate_extraction
from extraction.llm_client import OpenAICompatibleClient
from extraction.pdf_text import document_text
from extraction.validation import validate_report
from schemas.holding import Holding
from scripts.ingest_corpus import ROOT, _meta, read_corpus
from scripts.llm_manual import replay

SETS = {
    "development": ("IRF", "TPC", "ICH", "IRB"),
    "held-out": ("GPB", "PGD", "PPI", "DSP"),
}
EXTRACTORS = ("baseline", "llm", "pipeline")
RULES = Path("docs/notes/olcum-kurallari.md")
FROZEN = re.compile(r"^- \*\*Donduruldu:\*\* (\d{4}-\d{2}-\d{2})", re.MULTILINE)
QUOTE_ISSUES = {"quote_not_found", "page_out_of_range"}


class NotReady(SystemExit):
    """The set can't be scored yet; the message says why."""


@dataclass
class Prediction:
    status: str  # ok | unsupported | failed | no_run
    holdings: list[Holding]
    issues: list[dict]
    detail: str = ""
    model: str = ""
    raw_output: str = ""


def _read(status: str, detail: str) -> Prediction:
    return Prediction(status, [], [], detail)


def run_baseline(row: dict[str, str], root: Path) -> Prediction:
    pages, _ = document_text(root / row["local_path"])
    try:
        result = parse_report(pages, _meta(row))
    except UnsupportedTemplate as exc:
        return _read("unsupported", str(exc))
    check = validate_report(result.holdings, result.summary, pages)
    return Prediction("ok", result.holdings, [asdict(i) for i in check.issues], model="baseline")


def run_llm(row: dict[str, str], root: Path, client: LLMClient | None) -> Prediction:
    """The live model if there is a client, else the recorded answer."""
    if client is None:
        paths = sorted((root / "backend/tests/recorded").glob(f"{row['fund_code']}_*.json"))
        if not paths:
            return _read("no_run", "no recorded answer")
        recording = json.loads(paths[-1].read_text(encoding="utf-8"))
        extraction, check = replay(recording)
    else:
        pages, _ = document_text(root / row["local_path"])
        try:
            extraction = extract_with_llm(pages, _meta(row), client)
        except (OSError, ValueError, KeyError, IndexError) as exc:
            return _read("failed", f"{type(exc).__name__}: {exc}")
        check = validate_extraction(extraction, pages)
    if not extraction.holdings:
        return _read("failed", "; ".join(extraction.errors)[:300] or "no rows")
    return Prediction(
        "ok",
        extraction.holdings,
        [asdict(i) for i in check.issues],
        model=extraction.model,
        raw_output=extraction.raw_output,
    )


def predict_all(row: dict[str, str], root: Path, client: LLMClient | None) -> dict[str, Prediction]:
    baseline, llm = run_baseline(row, root), run_llm(row, root, client)
    # What research_fund does: the rules where they can read the template, the model elsewhere.
    return {
        "baseline": baseline,
        "llm": llm,
        "pipeline": baseline if baseline.status == "ok" else llm,
    }


def score_prediction(p: Prediction, gold: Sequence[GoldRow]) -> tuple[Score, set[int]]:
    bad = {i["row_no"] for i in p.issues if i["code"] in QUOTE_ISSUES}
    return score(p.holdings, gold, bad), bad


def pooled(scores: Sequence[Score]) -> Score:
    """All reports as one list of rows, so a report that wasn't read costs all its rows."""
    total = Score(0, 0, 0, 0)
    for s in scores:
        total.gold_rows += s.gold_rows
        total.predicted_rows += s.predicted_rows
        total.matched += s.matched
        total.correct += s.correct
        total.weight_errors_pp += s.weight_errors_pp
        total.basis_mismatches += s.basis_mismatches
        total.unlinked_funds += s.unlinked_funds
    return total


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _git(root: Path, *args: str) -> str:
    out = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True)
    return out.stdout.strip()


def gold_file(fund: str, root: Path) -> Path:
    return root / "data" / "gold" / f"{fund}_2026-09.csv"


def check_ready(name: str, root: Path, dirty: str) -> None:
    """Refuse a held-out run that couldn't be defended (the rules file, §1)."""
    problems = []
    corpus = {r["fund_code"] for r in read_corpus(root / "data" / "corpus.csv")}
    for fund in SETS[name]:
        if fund not in corpus:
            problems.append(f"{fund}: not in data/corpus.csv")
        path = gold_file(fund, root)
        if not path.is_file():
            problems.append(f"{fund}: no labels ({path.relative_to(root)})")
        elif drafts := sum(g.draft for g in read_gold(path)):
            problems.append(f"{fund}: {drafts} TASLAK rows")
    if name == "held-out":
        if not FROZEN.search((root / RULES).read_text(encoding="utf-8")):
            problems.append(f"{RULES} is not frozen yet ('Donduruldu:' has no date)")
        if dirty:
            problems.append("uncommitted changes: the result could not be reproduced")
        if problems:
            raise NotReady("held-out is not scored:\n  " + "\n  ".join(problems))
    for problem in problems:
        print(f"  UNVERIFIED  {problem}")


def evaluate(
    name: str,
    root: Path = ROOT,
    client: LLMClient | None = None,
    predict: Callable[..., dict[str, Prediction]] = predict_all,
) -> dict:
    reports, scores = [], {e: [] for e in EXTRACTORS}
    for fund in SETS[name]:
        [row] = read_corpus(root / "data" / "corpus.csv", [fund])
        path = gold_file(fund, root)
        gold = read_gold(path)
        entry = {
            "fund": fund,
            "gold_rows": len(gold),
            "gold_sha256": _sha256(path),
            "gold_verified": not any(g.draft for g in gold),
            "pdf_sha256": _sha256(root / row["local_path"]),
            "runs": {},
        }
        for extractor, p in predict(row, root, client).items():
            s, bad = score_prediction(p, gold)
            scores[extractor].append(s)
            entry["runs"][extractor] = {
                "status": p.status,
                "detail": p.detail,
                "model": p.model,
                **_numbers(s),
                "quotes_on_page": s.predicted_rows - len(bad),
                "mistakes": s.mistakes,
                "validation_issues": p.issues,
                "raw_output_sha256": hashlib.sha256(p.raw_output.encode()).hexdigest()
                if p.raw_output
                else None,
            }
        reports.append(entry)
    return {
        "set": name,
        "commit": _git(root, "rev-parse", "HEAD"),
        "scored_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "prompt_version": PROMPT_VERSION,
        "rules_sha256": _sha256(root / RULES),
        "reports": reports,
        "total": {
            e: {
                **_numbers(pooled(scores[e])),
                "reports_read": sum(r["runs"][e]["status"] == "ok" for r in reports),
                "lowest_f1": min(r["runs"][e]["f1"] for r in reports),
            }
            for e in EXTRACTORS
        },
    }


def _numbers(s: Score) -> dict:
    def points(x) -> float | None:
        return None if x is None else round(float(x), 4)

    return {
        "gold_rows": s.gold_rows,
        "predicted_rows": s.predicted_rows,
        "correct": s.correct,
        "precision": round(s.precision, 4),
        "recall": round(s.recall, 4),
        "f1": round(s.f1, 4),
        "max_weight_error_pp": points(s.max_weight_error_pp),
        "mean_weight_error_pp": points(s.mean_weight_error_pp),
        "weights_compared": len(s.weight_errors_pp),
        "basis_mismatches": s.basis_mismatches,
        "unlinked_funds": s.unlinked_funds,
    }


def table(result: dict) -> str:
    """The result as Markdown: one line per report and extractor, then the totals."""

    def cells(n: dict) -> str:
        error = n["max_weight_error_pp"]
        weight = "-" if error is None else f"{error:.2f} / {n['mean_weight_error_pp']:.2f}"
        return (
            f"{n['correct']}/{n['gold_rows']} | {n['precision']:.3f} | {n['recall']:.3f} | "
            f"{n['f1']:.3f} | {weight} ({n['weights_compared']})"
        )

    lines = [
        f"# {result['set']}, {result['scored_at'][:10]}, commit {result['commit'][:10]}",
        "",
        f"Prompt {result['prompt_version']}. Weight error: largest / mean, in percentage points "
        "(rows compared).",
        "",
        "| Report | Extractor | Read | Correct rows | Precision | Recall | F1 | Weight error |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in result["reports"]:
        for e, n in r["runs"].items():
            mark = "" if r["gold_verified"] else " (labels unverified)"
            lines.append(f"| {r['fund']}{mark} | {e} | {n['status']} | {cells(n)} |")
    for e, n in result["total"].items():
        read = f"{n['reports_read']} of {len(result['reports'])}"
        lines.append(f"| **All** | **{e}** | {read} | {cells(n)} |")
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("set", choices=SETS)
    parser.add_argument("--llm", choices=("recorded", "live"), default="recorded")
    args = parser.parse_args(argv)

    dirty = _git(ROOT, "status", "--porcelain", "--untracked-files=no")
    check_ready(args.set, ROOT, dirty)
    client = OpenAICompatibleClient.from_env() if args.llm == "live" else None
    result = evaluate(args.set, client=client)
    text = table(result)
    print(text)
    if dirty:
        print("not saved: uncommitted changes")
        return 0
    out = ROOT / "data" / "evaluation" / f"{args.set}_{args.llm}_{result['commit'][:10]}.json"
    if out.exists():
        print(f"not saved: {out.relative_to(ROOT)} is already there")
        return 0
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    out.with_suffix(".md").write_text(text, encoding="utf-8")
    print(f"saved: {out.relative_to(ROOT)} and .md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
