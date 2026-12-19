"""A dry run never opens the database or the object storage (#59)."""

import sys

import pytest

from scripts import ingest_corpus
from storage import db, objects


@pytest.mark.parametrize(
    ("argv", "line"),
    [
        (["--dry-run", "IRF"], "IRF  checked     23 rows, ok"),
        (["--llm", "--dry-run", "GPZ"], "GPZ  checked     103 rows, ok"),
        (["--llm", "--dry-run", "NJR"], "NJR  checked     40 rows, needs_review"),
    ],
)
def test_a_dry_run_touches_nothing(argv, line, monkeypatch, capsys):
    def refuse():
        raise AssertionError("a dry run connected to something")

    monkeypatch.setattr(db, "get_engine", refuse)
    monkeypatch.setattr(objects, "get_object_store", refuse)
    monkeypatch.setattr(sys, "argv", ["ingest_corpus", *argv])
    ingest_corpus.main()
    assert line in capsys.readouterr().out
