"""Long reports go to a small model in parts (#56); the parts must add up to the whole report."""

import json

import pytest

from extraction.llm import PROMPT_VERSION, extract_with_llm, validate_extraction
from extraction.llm_client import TruncatedReply, Usage
from extraction.parts import MIN_LINES, Line, Part, cut, halve, split, tables
from scripts.ingest_corpus import RECORDED
from scripts.llm_manual import replay
from tests.extraction.test_baseline import IRF_META

REPORTS = sorted(RECORDED.glob("*.json"))


def recording(code: str) -> dict:
    [path] = RECORDED.glob(f"{code}_*.json")
    return json.loads(path.read_text(encoding="utf-8"))


def squash(text: str) -> str:
    return "".join(text.split())


class ModelThatReads:
    """Answers with the recorded rows that are in the text it is shown, like a model that works.

    max_rows: cut the answer off when it would be longer, as a server does at its token limit.
    """

    model = "fake-qwen"

    def __init__(self, record: dict, max_lines: int = 80, max_rows: int = 10_000) -> None:
        reply = record["reply"]
        self.report = json.loads(reply) if isinstance(reply, str) else reply
        self.left = list(self.report["rows"])
        self.max_lines, self.max_rows = max_lines, max_rows
        self.usage, self.seen = Usage(), []

    def complete_json(self, system: str, user: str, schema: dict) -> str:
        self.seen.append(user)
        self.usage.add(0.5, {"prompt_tokens": len(user) // 4, "completion_tokens": 10})
        pages, page = {}, None
        for line in user.splitlines():
            if line.startswith("=== PAGE "):
                page = int(line.split()[2])
            elif page:
                pages[page] = pages.get(page, "") + squash(line)
        rows = []
        for row in self.left:  # repeated lots: as many as are printed here
            quote = squash(row["quote"])
            if quote in pages.get(row["page"], ""):
                pages[row["page"]] = pages[row["page"]].replace(quote, "#", 1)
                rows.append(row)
        if len(rows) > self.max_rows:
            self.usage.truncated += 1
            raise TruncatedReply("cut off")
        self.left = [r for r in self.left if not any(r is x for x in rows)]
        s = self.report["summary"]
        here = s and squash(s["quote"]) in pages.get(s["page"], "")
        return json.dumps(self.report | {"rows": rows, "summary": s if here else None})


def same(holding) -> dict:
    return holding.model_dump(exclude={"extraction_run_id"})


@pytest.mark.parametrize("path", REPORTS, ids=lambda p: p.name[:3])
def test_the_parts_give_the_same_report_as_one_answer(path):
    record = json.loads(path.read_text(encoding="utf-8"))
    whole, _ = replay(record)
    model = ModelThatReads(record)
    got = extract_with_llm(record["pages"], whole.meta, model)
    assert model.left == []  # every row was in one of the parts
    assert [same(h) for h in got.holdings] == [same(h) for h in whole.holdings]
    assert got.summary.total_value == whole.summary.total_value
    assert got.errors == whole.errors
    assert got.usage.requests == len(model.seen) and got.usage.prompt_tokens > 0


@pytest.mark.parametrize("path", REPORTS, ids=lambda p: p.name[:3])
def test_no_line_of_the_table_is_lost_or_sent_twice(path):
    pages = json.loads(path.read_text(encoding="utf-8"))["pages"]
    rows, totals = tables(pages)
    for size in (MIN_LINES, 25, 80):
        parts = split(pages, size)
        assert [line for p in parts for line in p.lines] == rows + totals
        assert all(0 < len(p.lines) <= size for p in parts if not p.whole)


def test_only_the_tables_are_sent():
    """SUA has 105 pages; what it bought and sold stands after the two tables."""
    pages = recording("SUA")["pages"]
    assert sum(map(len, pages)) > 400_000
    sent = "\n".join(p.render() for p in split(pages, 80))
    assert len(sent) < 6_000
    assert "FON TOPLAM DEĞERİ 1.559.175.822,31" in sent and "ALIŞLAR" not in sent


def test_a_part_says_which_section_it_continues():
    parts = split(recording("GTM")["pages"], 80)
    assert parts[0].continues is None and parts[2].continues == "A.PAY"
    assert parts[2].render().startswith("(continued: FON PORTFÖY DEĞERİ TABLOSU, A.PAY)\n=== PAGE ")


def test_a_cut_off_answer_is_asked_again_in_halves():
    record = recording("GTM")
    whole, _ = replay(record)
    model = ModelThatReads(record, max_rows=30)  # 80 lines of GTM are more rows than that
    got = extract_with_llm(record["pages"], whole.meta, model)
    assert got.usage.truncated > 0
    assert [same(h) for h in got.holdings] == [same(h) for h in whole.holdings]


def test_an_answer_that_is_always_cut_off_ends_in_review_not_in_a_loop():
    record = recording("GPZ")
    model = ModelThatReads(record, max_rows=-1)
    got = extract_with_llm(record["pages"], replay(record)[0].meta, model)
    assert got.holdings == [] and "cut off" in got.errors[0]
    assert len(model.seen) < 100


def test_one_bad_part_keeps_the_others_and_flags_the_report():
    record = recording("GPZ")
    model = ModelThatReads(record)
    answer = model.complete_json

    def second_is_nonsense(*args):
        text = answer(*args)
        return "I can't do that" if len(model.seen) == 2 else text

    model.complete_json = second_is_nonsense
    got = extract_with_llm(record["pages"], replay(record)[0].meta, model)
    assert 0 < len(got.holdings) < len(model.report["rows"])
    assert got.errors[0].startswith("part 2 of ")
    check = validate_extraction(got, record["pages"])
    assert "extraction_error" in {i.code for i in check.issues}
    assert all(h.status == "needs_review" for h in check.holdings)


def test_parts_that_disagree_are_reported():
    record = recording("GPZ")
    model = ModelThatReads(record)
    answer = model.complete_json

    def other_format_first(*args):
        reply = json.loads(answer(*args))
        if len(model.seen) == 1:
            reply |= {"number_format": "tr", "rows": []}
            reply["summary"] = model.report["summary"] | {"total_value_text": "1"}
        return json.dumps(reply)

    model.complete_json = other_format_first
    errors = extract_with_llm(record["pages"], replay(record)[0].meta, model).errors
    assert any("number format; en is used" in e for e in errors)
    assert any("different total value tables" in e for e in errors)


@pytest.mark.parametrize("wrap", ["<think>\n{{hm}}\n</think>\n{}", "```json\n{}\n```", "\n{}\n"])
def test_what_open_models_put_around_the_json_is_removed(wrap):
    record = recording("SUB")
    model = ModelThatReads(record)
    answer = model.complete_json
    model.complete_json = lambda *args: wrap.format(answer(*args))
    got = extract_with_llm(record["pages"], replay(record)[0].meta, model)
    assert len(got.holdings) == 31
    assert got.raw_output != ""


def test_the_run_says_it_was_asked_in_parts():
    """The stored version must differ from a whole-report answer: the model saw something else."""
    record = recording("SUB")
    meta = replay(record)[0].meta
    live = extract_with_llm(record["pages"], meta, ModelThatReads(record))
    assert live.prompt_version == f"{PROMPT_VERSION}/parts-1"
    assert json.loads(live.raw_output)["parts"]


def test_a_report_without_the_titles_is_sent_whole():
    pages = ["BAŞKA BİR ŞABLON\nX 1,00 2,00", "Y 3,00 4,00"]
    rows, totals = tables(pages)
    assert (len(rows), totals) == (3, [])


def test_short_parts_are_not_halved_and_tiny_limits_refused():
    part = Part(tuple(Line(1, f"satır {i}") for i in range(2 * MIN_LINES - 1)))
    assert halve(part) == [part]
    with pytest.raises(ValueError, match="at least"):
        cut(part, MIN_LINES - 1)


def test_a_client_without_parts_gets_the_whole_report():
    """Recordings answered the whole report; their request must not change."""
    record = recording("SUB")

    class Whole:
        model = "recorded"

        def complete_json(self, system, user, schema):
            self.user = user
            return (
                record["reply"] if isinstance(record["reply"], str) else json.dumps(record["reply"])
            )

    client = Whole()
    extract_with_llm(record["pages"], IRF_META, client)
    assert client.user.count("=== PAGE") == len(record["pages"])


# --- Astra's review ------------------------------------------------------------------------------


def test_a_title_that_wraps_is_found_and_a_row_with_the_same_words_is_not():
    """GTM's total value table has a row 'A. FON PORTFÖY DEĞERİ TABLOSU: 978...'."""
    pages = recording("GTM")["pages"]
    rows, totals = tables(pages)
    title = "III-FON PORTFÖY DEĞERİ TABLOSU"
    assert rows[0].text.startswith(title) and 5 < len(totals) < 12
    wrapped = [p.replace(title, "III-FON PORTFÖY DEĞERİ\nTABLOSU", 1) for p in pages]
    assert len(tables(wrapped)[0]) == len(rows) + 1


def test_the_total_value_table_is_one_request_and_never_cut():
    for code in ("IRF", "GTM", "NLK", "ZBJ"):
        *rows, last = split(recording(code)["pages"], 80)
        assert last.whole and not any(p.whole for p in rows)
        assert halve(last) == [last] and last.continues is None


def test_a_total_closes_the_section():
    lines = ["Tahvil", "X 1,00 2,00", "GRUP TOPLAMI 1,00 2,00", *["Y 3,00 4,00"] * 20]
    parts = cut(Part(tuple(Line(1, t) for t in lines)), MIN_LINES)
    assert parts[1].continues == ""  # not "Tahvil": the rows below it are something else


def test_a_row_the_model_leaves_out_of_one_part_is_reported():
    """GTM's lots are too small for the totals to notice."""
    record = recording("GTM")
    model = ModelThatReads(record)
    answer = model.complete_json

    def forgets_one(*args):
        reply = json.loads(answer(*args))
        if len(model.seen) == 4:
            reply["rows"].pop(3)
        return json.dumps(reply)

    model.complete_json = forgets_one
    got = extract_with_llm(record["pages"], replay(record)[0].meta, model)
    issues = validate_extraction(got, record["pages"]).issues
    assert [i.code for i in issues].count("row_not_extracted") == 2  # this one and MPARK


def test_a_report_whose_tables_are_not_recognised_does_not_cost_hundreds_of_requests():
    record = recording("SUA")
    pages = [p.replace("TABLOSU", "LİSTESİ") for p in record["pages"]]
    model = ModelThatReads(record)
    got = extract_with_llm(pages, replay(record)[0].meta, model)
    assert model.seen == [] and "requests needed" in got.errors[0]


def test_retries_count_towards_the_limit():
    record = recording("GTM")
    model = ModelThatReads(record, max_rows=-1)
    got = extract_with_llm(record["pages"], replay(record)[0].meta, model)
    assert len(model.seen) == 40 and got.errors[-1].endswith("stopped after 40 requests")


def test_each_report_has_its_own_usage():
    record = recording("SUB")
    meta = replay(record)[0].meta
    model = ModelThatReads(record)
    first = extract_with_llm(record["pages"], meta, model).usage
    model.left = list(model.report["rows"])
    second = extract_with_llm(record["pages"], meta, model).usage
    assert first.requests == second.requests == 2 and first is not second


# --- second round ---------------------------------------------------------------------------------


def test_rows_read_from_the_total_value_table_are_dropped_and_flagged():
    record = recording("ZPO")
    model = ModelThatReads(record)
    answer = model.complete_json

    def counts_cash_twice(*args):
        reply = json.loads(answer(*args))
        if reply["summary"]:
            reply["rows"] = [model.report["rows"][0] | {"asset_type": "cash"}]
        return json.dumps(reply)

    model.complete_json = counts_cash_twice
    got = extract_with_llm(record["pages"], replay(record)[0].meta, model)
    assert len(got.holdings) == 21
    assert "1 rows read from the total value table" in got.errors[0]


def test_titles_without_their_spaces():
    pages = recording("USY")["pages"]
    rows, totals = tables(pages)
    glued = [p.replace("DEĞERİ TABLOSU", "DEĞERİTABLOSU") for p in pages]
    assert [len(t) for t in tables(glued)] == [len(rows), len(totals)]


def test_the_totals_are_found_without_the_first_title():
    pages = [p.replace("PORTFÖY DEĞERİ TABLOSU", "PORTFÖYÜ") for p in recording("USY")["pages"]]
    rows, totals = tables(pages)
    assert rows[0].page == 1 and totals[-1].text.startswith("FON TOPLAM DEĞERİ")


def test_a_long_total_value_table_keeps_its_last_line():
    pages = recording("ZPO")["pages"]
    _, totals = tables(pages)
    title = totals[0].text
    longer = [p.replace(title, title + "\nbir gider kalemi" * 12, 1) for p in pages]
    assert tables(longer)[1][-1] == totals[-1]
