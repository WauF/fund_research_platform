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
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

from extraction.baseline import UnsupportedTemplate, parse_report
from extraction.evaluate import GoldRow, Score, read_gold, score
from extraction.llm import PROMPT_VERSION, LLMClient, extract_with_llm, validate_extraction
from extraction.llm_client import OpenAICompatibleClient, RecordedClient, StaleRecording
from extraction.pdf_text import document_text
from extraction.validation import validate_report, value_in_quote
from schemas.holding import Holding
from scripts.evaluate_extraction import HELD_OUT
from scripts.gold_spot_check import second_check
from scripts.ingest_corpus import ROOT, _meta, read_corpus

SETS = {
    "development": ("IRF", "TPC", "ICH", "IRB"),
    "held-out": HELD_OUT,
}
EXTRACTORS = ("baseline", "llm", "pipeline")
RULES = Path("docs/notes/olcum-kurallari.md")
MIN_F1 = 0.95
MAX_WEIGHT_ERROR_PP = Decimal("0.10")
FROZEN = re.compile(r"^- \*\*Donduruldu:\*\* (\S+)", re.MULTILINE)
DRAFT = re.compile(r"^- \*\*Durum:\*\*.*taslak", re.MULTILINE | re.IGNORECASE)
INPUTS = ("backend", "data/gold", "data/corpus.csv", "data/raw", "docs/notes")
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
    dropped: int = 0  # rows in the answer that could not be converted


def _read(
    status: str, detail: str, model: str = "", raw_output: str = "", dropped: int = 0
) -> Prediction:
    return Prediction(status, [], [], detail, model, raw_output, dropped)


def run_baseline(row: dict[str, str], root: Path) -> Prediction:
    pages, _ = document_text(root / row["local_path"])
    try:
        result = parse_report(pages, _meta(row))
    except UnsupportedTemplate as exc:
        return _read("unsupported", str(exc))
    if not result.holdings:  # as in extraction.ingest: the right title, but no table it can read
        return _read("unsupported", "no rows found in the portfolio table")
    check = validate_report(result.holdings, result.summary, pages)
    return Prediction("ok", result.holdings, [asdict(i) for i in check.issues], model="baseline")


def run_llm(row: dict[str, str], root: Path, client: LLMClient | None) -> Prediction:
    """The live model if there is a client, else the recorded answer for exactly this PDF."""
    pdf = root / row["local_path"]
    if client is None:
        sha256 = _sha256(pdf)
        answers = []
        for path in sorted((root / "backend/tests/recorded").glob(f"{row['fund_code']}_*.json")):
            recording = json.loads(path.read_text(encoding="utf-8"))
            if (recording["fund_code"], recording["pdf_sha256"]) == (row["fund_code"], sha256):
                answers.append(recording)
        if not answers:
            return _read("no_run", "no recorded answer for this PDF")
        if len(answers) > 1:
            raise NotReady(
                f"{row['fund_code']}: {len(answers)} recorded answers, which one counts?"
            )
        client = RecordedClient(answers[0])
    pages, _ = document_text(pdf)
    try:
        extraction = extract_with_llm(pages, _meta(row), client)
    except StaleRecording as exc:  # it answered another prompt or another text of this PDF
        return _read("no_run", str(exc), client.model)
    except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        return _read("failed", f"{type(exc).__name__}: {exc}", client.model)
    dropped = sum(e.startswith("row ") and " not converted" in e for e in extraction.errors)
    if not extraction.holdings:
        why = "; ".join(extraction.errors)[:300] or "no rows"
        return _read("failed", why, extraction.model, extraction.raw_output, dropped)
    check = validate_extraction(extraction, pages)
    return Prediction(
        "ok",
        extraction.holdings,
        [asdict(i) for i in check.issues],
        model=extraction.model,
        raw_output=extraction.raw_output,
        dropped=dropped,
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
    bad |= {h.row_no for h in p.holdings if not _shows_value(h)}
    return score(p.holdings, gold, bad, p.dropped), bad


def _shows_value(h: Holding) -> bool:
    """Is the value printed in the quote? "TL" is on every page and shows nothing.

    As a number of its own, or with the next column glued to it ('15,439,556.31100.00%',
    veri-bulgulari §5.20): that is the report's fault, not a wrong quote.
    """
    if value_in_quote(h.value, h.quote):
        return True
    whole, cents = f"{abs(h.value):,.2f}".split(".")
    printed = (f"{whole}.{cents}", f"{whole.replace(',', '.')},{cents}")
    glued = (rf"(?<![\d.,]){re.escape(text)}\d{{1,3}}[.,]\d\d" for text in printed)
    return h.value != 0 and any(re.search(pattern, h.quote) for pattern in glued)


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
        total.weights_printed += s.weights_printed
        total.unlinked_funds += s.unlinked_funds
    return total


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _git(root: Path, *args: str) -> str:
    out = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True)
    return out.stdout.strip()


def gold_file(fund: str, root: Path) -> Path:
    return root / "data" / "gold" / f"{fund}_2026-09.csv"


def frozen_on(rules: str) -> date | None:
    """The date the rules were frozen; None while they are a draft or the date isn't one."""
    match = FROZEN.search(rules)
    if match is None or DRAFT.search(rules):
        return None
    try:
        return date.fromisoformat(match.group(1).rstrip(",;"))
    except ValueError:
        return None


def check_ready(name: str, root: Path, dirty: str) -> None:
    """Refuse a held-out run that couldn't be defended (the rules file, §1)."""
    problems = []
    corpus = {r["fund_code"] for r in read_corpus(root / "data" / "corpus.csv")}
    for fund in SETS[name]:
        if fund not in corpus:
            problems.append(f"{fund}: not in data/corpus.csv")
        path = gold_file(fund, root)
        gold = read_gold(path) if path.is_file() else []
        if not gold:
            problems.append(f"{fund}: no labels ({path.relative_to(root)})")
            continue
        if drafts := sum(g.draft for g in gold):
            problems.append(f"{fund}: {drafts} TASLAK rows")
        if name == "held-out" and not second_check(fund, root):
            problems.append(f"{fund}: no second person checked this file (scripts.gold_spot_check)")
    if name == "held-out":
        if frozen_on((root / RULES).read_text(encoding="utf-8")) is None:
            problems.append(f"{RULES} is not frozen yet ('Durum' and 'Donduruldu')")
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
                "dropped_rows": p.dropped,
                "raw_output_sha256": hashlib.sha256(p.raw_output.encode()).hexdigest()
                if p.raw_output
                else None,
            }
        reports.append(entry)
    return {
        "set": name,
        "llm": "recorded" if client is None else client.model,
        "commit": _git(root, "rev-parse", "HEAD"),
        "scored_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "prompt_version": PROMPT_VERSION,
        "rules_sha256": _sha256(root / RULES),
        "reports": reports,
        "total": {
            e: {
                **_numbers(pooled(scores[e])),
                "f1_target": "met" if pooled(scores[e]).f1 >= MIN_F1 else "missed",  # not rounded
                "weight_target": weight_target(pooled(scores[e])),
                "reports_read": sum(r["runs"][e]["status"] == "ok" for r in reports),
                "lowest_f1": min(r["runs"][e]["f1"] for r in reports),
            }
            for e in EXTRACTORS
        },
    }


def weight_target(s: Score) -> str:
    """Criterion 1's second half. Not measurable if a matched row's ratio was on another base: the
    rows left out could be the worst ones."""
    if s.basis_mismatches or not s.weight_errors_pp:
        return "not measurable"
    return "met" if s.max_weight_error_pp <= MAX_WEIGHT_ERROR_PP else "missed"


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
        "weights_printed": s.weights_printed,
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
            f"{n['f1']:.3f} | {weight} "
            f"({n['weights_compared']} of {n['weights_printed']})"
        )

    lines = [
        f"# {result['set']}, {result['scored_at'][:10]}, commit {result['commit'][:10]}",
        "",
        f"Prompt {result['prompt_version']}. Weight error: largest / mean, in percentage points "
        "(rows compared, of those with a printed ratio).",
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
    n = result["total"]["pipeline"]
    lines += [
        "",
        f"Target for the pipeline: F1 {n['f1_target']}, weight error {n['weight_target']}.",
    ]
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("set", choices=SETS)
    parser.add_argument("--llm", choices=("recorded", "live"), default="recorded")
    args = parser.parse_args(argv)

    dirty = _git(ROOT, "status", "--porcelain", "--", *INPUTS)  # new files count too
    check_ready(args.set, ROOT, dirty)
    commit = _git(ROOT, "rev-parse", "HEAD")
    # Held-out has one attempt per commit, whichever model answers: two would leave a choice.
    kind = args.set if args.set == "held-out" else f"{args.set}_{args.llm}"
    out = ROOT / "data" / "evaluation" / f"{kind}_{commit[:10]}.json"
    if not dirty:
        if out.exists():
            print(f"{out.relative_to(ROOT)} is already there: one attempt per commit")
            return 1
        # Written before the model is asked, so an attempt that was stopped half-way shows too.
        out.parent.mkdir(exist_ok=True)
        out.write_text(json.dumps({"set": args.set, "commit": commit, "state": "started"}) + "\n")
    client = OpenAICompatibleClient.from_env() if args.llm == "live" else None
    result = evaluate(args.set, client=client)
    text = table(result)
    print(text)
    if dirty:
        print("not saved: uncommitted changes")
        return 0
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    out.with_suffix(".md").write_text(text, encoding="utf-8")
    print(f"saved: {out.relative_to(ROOT)} and .md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
