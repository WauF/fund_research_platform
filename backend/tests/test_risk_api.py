"""GET /funds/{code}/risk (#70, #94): look-through weights, EVDS returns and risk math, joined."""

from datetime import UTC, date, datetime, timedelta

import numpy as np
import pytest

from returns import snapshot as return_data
from returns.leaves import DEPOSIT, SHARES
from schemas.holding import AssetType
from tests.test_exposure_api import _save


@pytest.fixture
def session(session_factory):
    with session_factory() as value:
        yield value


@pytest.fixture
def evds(monkeypatch):
    """Two series, every day from mid-2024: the share index and the deposit rate."""
    rng = np.random.default_rng(3)
    days = [date(2024, 6, 1) + timedelta(days=i) for i in range(900)]
    level, index, rate = 10_000.0, {}, {}
    for i, day in enumerate(days):
        level *= 1 + rng.normal(0.001, 0.012)
        index[day] = level
        rate[day] = 45 + 5 * np.sin(i / 90)
    data = return_data.Snapshot(
        names={SHARES: "BIST 100 getiri", DEPOSIT: "Mevduat faizi"},
        values={SHARES: index, DEPOSIT: rate},
        start=days[0],
        end=days[-1],
        fetched_at=datetime(2026, 12, 19, tzinfo=UTC),
    )
    monkeypatch.setattr(return_data, "current", lambda: data)
    return data


def _fund(session) -> None:
    _save(
        session,
        "FR",
        date(2026, 9, 30),
        [
            {
                "name": "ASELSAN",
                "asset_type": AssetType.EQUITY,
                "isin": "TRAASELS91H2",
                "weight": "0.3",
            },
            {
                "name": "THY",
                "asset_type": AssetType.EQUITY,
                "isin": "TRATHYAO91M5",
                "weight": "0.2",
            },
            {"name": "A Bankası", "asset_type": AssetType.DEPOSIT, "weight": "0.4"},
            {"name": "Diğer", "asset_type": AssetType.OTHER, "weight": "0.1"},
        ],
        "r",
    )


def test_risk_of_the_leaves_with_returns_in_the_agreed_shape(client, session, evds) -> None:
    _fund(session)

    response = client.get("/funds/FR/risk")

    assert response.status_code == 200
    body = response.json()
    assert body["reference_date"] == "2026-09-30" and body["weeks"] == 104
    assert body["source"] == "TCMB EVDS"
    assert body["coverage"] == pytest.approx({"observed": 0.0, "proxy": 0.9, "none": 0.1})
    contributions = sum(leaf["contribution"] for leaf in body["leaves"])
    assert contributions == pytest.approx(body["variance"], abs=1e-10)
    assert body["annual_volatility"] == pytest.approx((body["variance"] * 52) ** 0.5)
    assert {leaf["proxy_for"] for leaf in body["leaves"]} == {
        "BIST 100 getiri endeksi",
        "TL mevduat faizi (1 aya kadar vadeli)",
    }
    assert [(e["label"], e["reason"]) for e in body["excluded"]] == [("Diğer", "no_series")]
    assert any("toplam riski değildir" in warning for warning in body["warnings"])


def test_leaves_on_one_proxy_series_are_one_correlation_item(client, session, evds) -> None:
    _fund(session)

    correlation = client.get("/funds/FR/risk").json()["correlation"]

    shares = next(i for i in correlation["items"] if i["key"] == "PROXY:BIST 100 getiri endeksi")
    assert shares["members"] == 2 and shares["weight"] == pytest.approx(0.5)
    assert len(correlation["items"]) == 2  # shares, deposit: not ASELSAN and THY one by one
    values = np.array(correlation["values"])
    assert values.shape == (2, 2) and np.allclose(np.diag(values), 1)
    assert np.allclose(values, values.T)


def test_without_return_data_or_a_report(client, session, monkeypatch) -> None:
    def missing():
        raise return_data.SnapshotError("no return data: evds.json is missing")

    monkeypatch.setattr(return_data, "current", missing)
    _fund(session)

    unavailable = client.get("/funds/FR/risk")

    assert unavailable.status_code == 503
    assert "evds.json is missing" in unavailable.json()["detail"]
    assert client.get("/funds/ZZ/risk").status_code == 404
