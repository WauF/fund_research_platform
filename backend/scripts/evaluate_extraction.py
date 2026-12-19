"""Score extractions against the gold set (success criterion 1): row F1 and weight error.

Run from backend/:
    uv run python -m scripts.evaluate_extraction baseline [FUND ...]
    uv run python -m scripts.evaluate_extraction recorded [FUND ...]   # tests/recorded/ LLM runs
    LLM_BASE_URL=... LLM_API_KEY=... LLM_MODEL=... \
    uv run python -m scripts.evaluate_extraction live [FUND ...]       # calls the model now
Scores every fund that has a gold file in data/gold/. Writes the details to
evaluations/results/eval_<source>.json (git-ignored); for LLM runs that includes the raw output,
prompt version, extraction errors and validation issues. Gold files with draft rows are marked
UNVERIFIED: until each row is checked against the PDF, their scores are not accuracy.
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from extraction.baseline import UnsupportedTemplate, parse_report
from extraction.evaluate import Score, read_gold, score
from extraction.llm import LLMClient, LLMExtraction, extract_with_llm, validate_extraction
from extraction.llm_client import OpenAICompatibleClient
from extraction.pdf_text import extract_pages
from extraction.validation import ValidationResult
from schemas.holding import Holding
from scripts.ingest_corpus import _meta, read_corpus
from scripts.llm_manual import replay

ROOT = Path(__file__).resolve().parents[2]
GOLD = ROOT / "data" / "gold"
RECORDED = ROOT / "backend" / "tests" / "recorded"
RESULTS = ROOT / "backend" / "evaluations" / "results"
HELD_OUT = ("GPB", "PGD", "PPI", "DSP")  # docs/notes/gold-set-rehberi.md


@dataclass
class Run:
    """What an extractor produced for one report.

    For LLM runs (recorded, live) the whole extraction and its validation come along, so a result
    can show the raw output and every validation issue next to the score: a run whose quotes don't
    match the PDF can still match gold on every field, and F1 alone would hide that.
    """

    holdings: list[Holding]
    label: str
    extraction: LLMExtraction | None = None
    validation: ValidationResult | None = None


def predicted(source: str, fund_code: str, client: LLMClient | None = None) -> Run | None:
    """The run an extractor produced for this fund; None if there is none.

    live: one call to the model in LLM_BASE_URL / LLM_API_KEY / LLM_MODEL (or the given client),
    on the report's real page text, then validate_extraction on the same pages. Never in CI:
    tests block the network.
    """
    if source == "live":
        [row] = read_corpus(ROOT / "data" / "corpus.csv", [fund_code])
        meta = _meta(row)
        if meta is None:
            return None  # no period in corpus.csv: the run could not be placed in time
        client = client or OpenAICompatibleClient.from_env()
        pages = extract_pages(ROOT / row["local_path"])
        extraction = extract_with_llm(pages, meta, client)
        validation = validate_extraction(extraction, pages)
        return Run(extraction.holdings, extraction.model, extraction, validation)
    if source == "baseline":
        [row] = read_corpus(ROOT / "data" / "corpus.csv", [fund_code])
        try:
            result = parse_report(extract_pages(ROOT / row["local_path"]), _meta(row))
        except UnsupportedTemplate:
            return None
        return Run(result.holdings, "baseline")
    recordings = sorted(RECORDED.glob(f"{fund_code}_*.json"))
    if not recordings:
        return None
    recording = json.loads(recordings[-1].read_text(encoding="utf-8"))
    extraction, validation = replay(recording)
    return Run(extraction.holdings, recording["model"], extraction, validation)


def as_dict(fund_code: str, run: Run, s: Score) -> dict:
    out = {
        "fund": fund_code,
        "run": run.label,
        "gold_verified": s.gold_verified,
        "gold_rows": s.gold_rows,
        "predicted_rows": s.predicted_rows,
        "matched": s.matched,
        "correct": s.correct,
        "precision": round(s.precision, 4),
        "recall": round(s.recall, 4),
        "f1": round(s.f1, 4),
        "max_weight_error_pp": str(s.max_weight_error_pp),
        "mean_weight_error_pp": str(s.mean_weight_error_pp),
        "basis_mismatches": s.basis_mismatches,
        "mistakes": s.mistakes,
    }
    if run.extraction is not None:
        out |= {
            "run_id": str(run.extraction.run_id),
            "model": run.extraction.model,
            "prompt_version": run.extraction.prompt_version,
            "extraction_errors": run.extraction.errors,
        }
    if run.validation is not None:
        out |= {
            "validation_ok": run.validation.ok,
            "validation_issues": [asdict(i) for i in run.validation.issues],
        }
    if run.extraction is not None:
        out["raw_output"] = run.extraction.raw_output  # last: it is long
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", choices=["baseline", "recorded", "live"])
    parser.add_argument("funds", nargs="*", type=str.upper)
    args = parser.parse_args()

    funds = args.funds or sorted(
        p.name.split("_")[0] for p in GOLD.glob("*_2026-09.csv") if "summary" not in p.name
    )
    if wrong := [f for f in funds if not re.fullmatch(r"[A-Z0-9]{2,6}", f)]:
        parser.error(f"not a fund code: {', '.join(wrong)}")  # './GPB' would find the file too
    if held := sorted(set(funds) & set(HELD_OUT)):
        print(f"{', '.join(held)}: held-out, only scripts.final_evaluation scores it")
        funds = [f for f in funds if f not in HELD_OUT]
    results = []
    for code in funds:
        gold_path = GOLD / f"{code}_2026-09.csv"
        run = predicted(args.source, code) if gold_path.exists() else None
        if run is None:
            print(f"{code:4} skipped: no gold file or no {args.source} run")
            continue
        s = score(run.holdings, read_gold(gold_path))
        results.append(as_dict(code, run, s))
        flag = "" if s.gold_verified else "  UNVERIFIED GOLD (draft rows): not an accuracy number"
        if run.validation is not None and not run.validation.ok:
            flag += f"  {len(run.validation.issues)} validation issue(s)"
        print(
            f"{code:4} {run.label:16} F1={s.f1:.3f} P={s.precision:.3f} R={s.recall:.3f} "
            f"rows {s.correct}/{s.gold_rows} max weight err={s.max_weight_error_pp} pp{flag}"
        )
    RESULTS.mkdir(parents=True, exist_ok=True)
    out = RESULTS / f"eval_{args.source}.json"
    out.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"details: {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
