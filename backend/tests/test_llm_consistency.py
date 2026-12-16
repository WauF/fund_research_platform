"""Consistency of one model: what agrees, what doesn't, and what a failed run counts as."""

import json

import pytest

from extraction.llm_client import Usage
from scripts.llm_consistency import ask, main
from tests.extraction.test_parts import ModelThatReads, recording


class Moody(ModelThatReads):
    """A model that reads SUB correctly each time, after `change` had its way with run n."""

    def __init__(self, change=lambda n, reply: reply) -> None:
        self.change, self.n = change, 0
        self.start()

    def start(self) -> None:
        usage = getattr(self, "usage", Usage())
        super().__init__(recording("SUB"))
        self.usage = usage

    def complete_json(self, system: str, user: str, schema: dict) -> str:
        if not user.startswith("(continued") and "PORTFÖY DEĞERİ TABLOSU" in user:
            self.start()  # the first part: a new run
            self.n += 1
        reply = self.change(self.n, json.loads(super().complete_json(system, user, schema)))
        if isinstance(reply, Exception):
            raise reply
        return json.dumps(reply)


def test_the_same_answers_agree_fully():
    report = ask("SUB", Moody(), 3)
    assert (report.agree, [len(r.holdings) for r in report.runs]) == (1.0, [31, 31, 31])
    assert [r.usage.requests for r in report.runs] == [2, 2, 2]  # the rows, the totals
    assert "agree 100.0%  rows 31/31/31  same total: yes" in report.line()


def test_one_different_row_in_one_run():
    def other_type(n, reply):
        if n == 2 and reply["rows"]:
            reply["rows"][0]["asset_type"] = "bond"
        return reply

    report = ask("SUB", Moody(other_type), 3)
    assert report.agree == pytest.approx(30 / 32)  # 30 everywhere; the row in two versions


def test_a_missing_row_and_another_total():
    def shorter(n, reply):
        if n == 3 and reply["rows"]:
            reply["rows"].pop()
        if n == 3 and reply["summary"]:
            reply["summary"]["total_value_text"] = "99.474.346,93"
        return reply

    report = ask("SUB", Moody(shorter), 3)
    assert report.agree == pytest.approx(30 / 31)
    assert "rows 31/31/30  same total: NO" in report.line()


def test_a_failed_run_is_not_left_out():
    report = ask("SUB", Moody(lambda n, reply: TimeoutError("300 s") if n == 2 else reply), 3)
    assert report.agree == 0.0
    assert report.failures == ["TimeoutError: 300 s"] and "failed 1" in report.line()


def test_wrong_arguments_are_refused_before_any_request(capsys):
    for argv in (["SUB", "--times", "1"], ["XXX"]):
        with pytest.raises(SystemExit):
            main(argv)
