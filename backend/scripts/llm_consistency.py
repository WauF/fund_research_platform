"""Ask one model for the same reports several times and compare the answers (#56).

    uv run python -m scripts.llm_consistency SUA GPZ EIB ZBJ NJR --times 3

We use one model instead of several with a judge, so we have to show that it is steady enough. Needs
LLM_* (environment or .env). Every answer is kept in evaluations/results/consistency/ (git-ignored),
and what a run cost is printed with it.

Two runs are compared row by row, on the fields look-through uses: page, ISIN (or name), type, fund
code, currency, value and weight. "Agree" is the share of rows found in every run with the same
fields. That is consistency, not accuracy: a model can be wrong the same way three times.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field

from extraction.llm import LLMClient, LLMExtraction, extract_with_llm, validate_extraction
from extraction.llm_client import LLMNotConfigured, OpenAICompatibleClient
from extraction.ocr import is_ocr
from extraction.pdf_text import document_text
from schemas.holding import Holding
from scripts.ingest_corpus import ROOT, _meta, read_corpus

RESULTS = ROOT / "backend" / "evaluations" / "results" / "consistency"


def row_key(h: Holding) -> tuple:
    who = h.isin or " ".join(h.name.casefold().split())
    return (
        h.page,
        who,
        h.asset_type,
        h.held_fund_code,
        h.currency,
        h.value,
        h.weight,
        h.weight_basis,
    )


@dataclass
class Report:
    fund: str
    runs: list[LLMExtraction] = field(default_factory=list)
    flagged: list[bool] = field(default_factory=list)  # did validation send the run to review?
    failures: list[str] = field(default_factory=list)

    @property
    def agree(self) -> float | None:
        """Rows every run has, out of all different rows any run has. Repeated lots count.

        None without two runs to compare. A run that failed agrees with nothing.
        """
        if len(self.runs) + len(self.failures) < 2:
            return None
        if self.failures:
            return 0.0
        counts = [Counter(row_key(h) for h in run.holdings) for run in self.runs]
        everywhere, anywhere = counts[0], counts[0]
        for c in counts[1:]:
            everywhere, anywhere = everywhere & c, anywhere | c
        return everywhere.total() / anywhere.total() if anywhere else 0.0

    def line(self) -> str:
        agree = "-" if self.agree is None else f"{self.agree:.1%}"
        rows = "/".join(str(len(r.holdings)) for r in self.runs) or "-"
        totals = {r.summary.total_value if r.summary else None for r in self.runs}
        used = [r.usage for r in self.runs if r.usage]
        seconds = "/".join(f"{u.seconds:.0f}" for u in used) or "-"
        tokens = "/".join(f"{u.completion_tokens}{'+?' * bool(u.unmeasured)}" for u in used)
        return (
            f"{self.fund:5} agree {agree:>6}  rows {rows}  same total: "
            f"{'yes' if len(totals) == 1 else 'NO'}  to review {sum(self.flagged)}/"
            f"{len(self.runs)}  failed {len(self.failures)}  seconds {seconds}  "
            f"answer tokens {tokens or '-'}"
        )


def ask(fund: str, client: LLMClient, times: int) -> Report:
    [row] = read_corpus(ROOT / "data" / "corpus.csv", [fund])
    pages, source = document_text(ROOT / row["local_path"])
    report = Report(fund)
    for _ in range(times):
        try:
            run = extract_with_llm(pages, _meta(row), client)
        except (OSError, ValueError, KeyError, IndexError) as exc:
            report.failures.append(f"{type(exc).__name__}: {exc}")
            continue
        report.runs.append(run)
        report.flagged.append(not validate_extraction(run, pages, ocr=is_ocr(source)).ok)
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("funds", nargs="+", type=str.upper)
    parser.add_argument("--times", type=int, default=3)
    args = parser.parse_args(argv)
    if args.times < 2:
        parser.error("--times must be at least 2")
    known = {r["fund_code"] for r in read_corpus(ROOT / "data" / "corpus.csv")}
    if missing := [f for f in args.funds if f not in known]:
        parser.error(f"not in data/corpus.csv: {', '.join(missing)}")
    try:
        client = OpenAICompatibleClient.from_env()
    except LLMNotConfigured as exc:
        print(exc, file=sys.stderr)
        return 1
    RESULTS.mkdir(parents=True, exist_ok=True)
    print(f"{client.model}, {args.times} times each")
    for fund in args.funds:
        report = ask(fund, client, args.times)
        print(report.line(), flush=True)
        for failure in report.failures:
            print(f"      {failure}")
        out = RESULTS / f"{fund}_{client.model.replace('/', '_')}.json"
        answers = [{"errors": r.errors, "raw_output": r.raw_output} for r in report.runs]
        saved = {"agree": report.agree, "failures": report.failures, "runs": answers}
        out.write_text(json.dumps(saved, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
