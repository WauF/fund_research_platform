"""The EVDS client, the snapshot file and the download script, without the network."""

import gzip
import json
from datetime import UTC, date, datetime, timedelta

import pytest

from returns import evds
from returns.evds import EvdsClient, EvdsError
from returns.leaves import MARKET
from returns.snapshot import SnapshotError, load, save
from returns.weekly import fridays
from scripts import fetch_returns

KEY = "test-key"
NOW = datetime(2026, 12, 18, 9, tzinfo=UTC)


class FakeEvds:
    """Answers like the service: rows per day, dots in codes as underscores, values as text."""

    def __init__(self, bonds: dict[str, str] | None = None) -> None:
        self.paths: list[str] = []
        self.bonds = bonds or {
            "TP.TRT190128T14": "TRT190128T14 ( 24.01.2024 19.01.2028 )  Değer (49T4D)",
            "TP.TRT190128T14.ORAN": "TRT190128T14 (…)  Kupon Faiz Oranı (49T4D)",
            "TP.TRT190128K14": "a strip",
            "TP.TRT040225T10": "TRT040225T10 ( 04.02.2023 04.02.2025 ) Değer (24T2)",
            "TP.TRT041126T10": "TRT041126T10 ( 04.11.2024 04.11.2026 ) Değer (24T)",
        }

    def __call__(self, path: str, key: str) -> bytes:
        assert key == KEY and KEY not in path
        self.paths.append(path)
        if path.startswith("serieList/"):
            group = path.rsplit("=", 1)[1]
            names = self.bonds if group == "bie_pydibs" else MARKET
            return json.dumps(
                [{"SERIE_CODE": c, "SERIE_NAME": n} for c, n in names.items()]
            ).encode()
        query = dict(part.split("=", 1) for part in path.split("&"))
        first, last = (
            datetime.strptime(query[k], "%d-%m-%Y").date() for k in ("startDate", "endDate")
        )
        fields = [c.replace(".", "_") for c in query["series"].split("-")]
        items = [
            {"Tarih": f"{first + timedelta(days=i):%d-%m-%Y}"}
            | {f: None if i == 1 else f"{100 + i}.50" for f in fields}
            for i in range((last - first).days + 1)
        ]
        return json.dumps({"totalCount": len(items), "items": items}).encode()


def client(get) -> EvdsClient:
    return EvdsClient(KEY, get=get, sleep=lambda _: None)


def test_observations_follow_the_guide():
    fake = FakeEvds()
    found = client(fake).observations(["TP.A.B"], date(2026, 12, 1), date(2026, 12, 3))
    assert fake.paths == ["series=TP.A.B&startDate=01-12-2026&endDate=03-12-2026&type=json"]
    assert found == {"TP.A.B": {date(2026, 12, 1): 100.5, date(2026, 12, 3): 102.5}}


def test_long_periods_are_refused_because_evds_would_cut_them():
    with pytest.raises(ValueError, match="1000"):
        client(FakeEvds()).observations(["A"], date(2020, 1, 1), date(2026, 1, 1))


def test_requests_are_spaced():
    waits = []
    c = EvdsClient(KEY, get=FakeEvds(), sleep=waits.append)
    c.observations([f"S{i}" for i in range(45)], date(2026, 12, 1), date(2026, 12, 2))
    assert (c.requests, waits) == (3, [evds.DELAY] * 2)


@pytest.mark.parametrize(
    "answer",
    [
        b"<html>",
        b"{}",
        b"[]",
        b'{"totalCount": 2, "items": [{"Tarih": "01-12-2026", "A": "1"}]}',  # cut off
        b'{"items": [{"Tarih": "01-12-2026", "B": "1"}]}',  # another series
        b'{"items": [{"Tarih": "2026-12", "A": "1"}]}',
        b'{"items": [{"Tarih": "01-12-2026", "A": "NaN"}]}',
        b'{"items": [{"Tarih": "01-12-2026", "A": true}]}',
        b'{"items": [{"Tarih": "01-12-2026", "A": "1"}, null]}',
        b'{"items": [{"Tarih": "01-12-2026", "A": "1"}, {"Tarih": "02-12-2026", "B": "1"}]}',
        b'{"items": [{"Tarih": "01-12-2026", "A": "1"}, {"Tarih": "01-12-2026", "A": "2"}]}',
        b'{"items": [{"Tarih": "01-12-2023", "A": "1"}]}',  # a day we didn't ask for
    ],
)
def test_bad_answers_are_errors(answer):
    with pytest.raises(EvdsError):
        client(lambda *_: answer).observations(["A"], date(2026, 12, 1), date(2026, 12, 2))


def test_the_key_is_checked_before_it_is_sent(monkeypatch):
    monkeypatch.setenv("MARKET_DATA_API_KEY", " ")
    with pytest.raises(EvdsError, match="empty"):
        evds.api_key()
    monkeypatch.setenv("MARKET_DATA_API_KEY", "secret\nX: y")
    with pytest.raises(EvdsError) as error:
        evds.api_key()
    assert "secret" not in str(error.value)


def test_download_keeps_live_bonds_and_bonds_held_since(tmp_path):
    fake = FakeEvds()
    data = fetch_returns.download(client(fake), date(2024, 7, 1), date(2026, 12, 18), NOW)
    bonds = {c for c in data.names if c not in MARKET}
    # matured 4 November, after a September report: still needed. The 2025 one isn't.
    assert bonds == {"TP.TRT190128T14", "TP.TRT190128T14.ORAN", "TP.TRT041126T10"}
    for code in MARKET:  # never mixed with a series of another frequency
        assert any(p.startswith(f"series={code}&") for p in fake.paths)


def test_the_snapshot_survives_a_round_trip_and_is_reproducible(tmp_path):
    data = fetch_returns.download(client(FakeEvds()), date(2026, 11, 1), date(2026, 12, 18), NOW)
    sha256 = save(data, tmp_path / "a")
    save(data, tmp_path / "b")
    back = load(tmp_path / "a")
    assert (back.names, back.values, back.start, back.end) == (
        data.names, data.values, data.start, data.end,
    )  # fmt: skip
    assert (back.fetched_at, back.sha256) == (NOW, sha256)
    for name in ("evds.csv.gz", "evds.json"):
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes()
    about = json.loads((tmp_path / "a" / "evds.json").read_text())
    assert "Türkiye Cumhuriyet Merkez Bankası" in about["citation"]


def test_a_changed_or_missing_snapshot_is_refused(tmp_path):
    with pytest.raises(SnapshotError, match="missing"):
        load(tmp_path)
    data = fetch_returns.download(client(FakeEvds()), date(2026, 12, 1), date(2026, 12, 18), NOW)
    save(data, tmp_path)
    path = tmp_path / "evds.csv.gz"
    path.write_bytes(gzip.compress(gzip.decompress(path.read_bytes()).replace(b"100.5", b"100.6")))
    with pytest.raises(SnapshotError, match="SHA-256"):
        load(tmp_path)
    path.write_bytes(b"not gzip")
    with pytest.raises(SnapshotError, match="can't be read"):
        load(tmp_path)


def test_a_failed_download_writes_nothing(monkeypatch, capsys):
    def refuse(*_):
        raise EvdsError("EVDS answered HTTP 403; is the key right?")

    def missing():
        raise SnapshotError("none yet")

    monkeypatch.setenv("MARKET_DATA_API_KEY", KEY)
    monkeypatch.setattr(fetch_returns, "load", missing)
    monkeypatch.setattr(fetch_returns, "EvdsClient", lambda key: client(refuse))
    monkeypatch.setattr(fetch_returns, "save", lambda *_: pytest.fail("wrote a file"))
    assert fetch_returns.main([]) == 1
    err = capsys.readouterr().err
    assert "nothing written" in err and KEY not in err


def test_evds_is_asked_once_a_day(monkeypatch, capsys):
    today = fetch_returns.Snapshot({}, {}, date.min, date.max, datetime.now(UTC))
    monkeypatch.setattr(fetch_returns, "load", lambda: today)
    monkeypatch.setattr(fetch_returns, "EvdsClient", lambda key: pytest.fail("asked again"))
    assert fetch_returns.main([]) == 1
    assert "--again" in capsys.readouterr().err


def test_a_download_without_bond_values_is_not_kept():
    fake = FakeEvds()

    def empty_bonds(path, key):
        return (
            b'{"items": []}'
            if path.startswith("series=TP.TR") and ".MT" not in path
            else fake(path, key)
        )

    with pytest.raises(EvdsError, match="no values for 2 of 2 bonds"):
        fetch_returns.download(client(empty_bonds), date(2026, 11, 1), date(2026, 12, 18), NOW)


def test_the_download_reaches_the_oldest_report_it_promises():
    end = date(2026, 12, 19)
    oldest = end - timedelta(days=fetch_returns.REPORT_AGE)
    first_friday = fridays(oldest, 104)[0] - timedelta(days=7)
    assert end - timedelta(days=fetch_returns.DAYS) <= first_friday
    assert fetch_returns.DAYS < evds.MAX_DAYS
