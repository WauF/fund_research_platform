"""Kovaryans, korelasyon ve varyans katkısı testleri (#62), örnek getirilerle."""

from datetime import date, timedelta

import numpy as np
import pytest

from exposure.risk import (
    Exclusion,
    ReturnSeries,
    SeriesStatus,
    estimate_risk,
)

FRIDAYS = tuple(date(2024, 10, 4) + timedelta(weeks=i) for i in range(104))


def series(values, *, dates=FRIDAYS, status=SeriesStatus.OBSERVED, proxy_for=None):
    return ReturnSeries(
        dates=tuple(dates),
        returns=tuple(None if v is None else float(v) for v in values),
        status=status,
        source="örnek",
        proxy_for=proxy_for,
    )


def random_book(leaves: int = 30, weeks: int = 104, seed: int = 62):
    """İlişkili getiriler (ortak bir piyasa etkeni) ve toplamı 1 olmayan ağırlıklar."""
    rng = np.random.default_rng(seed)
    market = rng.normal(0.004, 0.03, weeks)
    returns = market[:, None] * rng.uniform(0.5, 1.5, leaves) + rng.normal(0, 0.02, (weeks, leaves))
    weights = rng.uniform(0.001, 0.05, leaves)
    keys = [f"ISIN:TRA{i:09d}" for i in range(leaves)]
    data = {k: series(returns[:, i], dates=FRIDAYS[:weeks]) for i, k in enumerate(keys)}
    return dict(zip(keys, weights, strict=True)), data, returns, weights


def test_contributions_add_up_to_the_variance():
    weights, data, _, _ = random_book()
    result = estimate_risk(weights, data)

    assert result.variance > 0
    assert sum(leaf.contribution for leaf in result.leaves) == pytest.approx(
        result.variance, abs=1e-10
    )
    assert sum(leaf.share for leaf in result.leaves) == pytest.approx(1.0, abs=1e-10)


def test_variance_is_wT_sigma_w_with_the_sample_covariance():
    weights, data, returns, w = random_book(leaves=5)
    result = estimate_risk(weights, data)

    sigma = np.cov(returns, rowvar=False, ddof=1)
    assert result.variance == pytest.approx(w @ sigma @ w, rel=1e-12)
    assert result.volatility == pytest.approx(np.sqrt(w @ sigma @ w), rel=1e-12)
    assert result.annual_volatility == pytest.approx(np.sqrt(52 * (w @ sigma @ w)), rel=1e-12)
    assert (result.start, result.end, result.weeks) == (FRIDAYS[0], FRIDAYS[-1], 104)
    by_key = {leaf.key: leaf for leaf in result.leaves}
    for i, key in enumerate(sorted(weights)):
        assert by_key[key].contribution == pytest.approx(w[i] * (sigma @ w)[i], rel=1e-12)
        assert by_key[key].volatility == pytest.approx(np.sqrt(sigma[i, i]), rel=1e-12)


def test_leaves_are_sorted_by_contribution():
    weights, data, _, _ = random_book()
    contributions = [leaf.contribution for leaf in estimate_risk(weights, data).leaves]
    assert contributions == sorted(contributions, reverse=True)


def test_one_leaf_is_its_weight_squared_times_its_variance():
    values = np.random.default_rng(1).normal(0, 0.03, 104)
    result = estimate_risk({"A": 0.4}, {"A": series(values)})

    assert result.variance == pytest.approx(0.16 * np.var(values, ddof=1), rel=1e-12)
    assert result.leaves[0].share == pytest.approx(1.0)
    assert result.correlation.keys == ("A",)
    assert result.correlation.values == ((1.0,),)


def test_a_short_position_can_lower_the_variance():
    rng = np.random.default_rng(2)
    base = rng.normal(0, 0.03, 104)
    hedge = base + rng.normal(0, 0.002, 104)
    result = estimate_risk(
        {"LONG": 0.5, "SHORT": -0.4}, {"LONG": series(base), "SHORT": series(hedge)}
    )

    short = next(leaf for leaf in result.leaves if leaf.key == "SHORT")
    assert short.contribution < 0
    assert result.variance < 0.25 * np.var(base, ddof=1)
    assert sum(leaf.contribution for leaf in result.leaves) == pytest.approx(
        result.variance, abs=1e-12
    )
    assert result.coverage[SeriesStatus.OBSERVED] == pytest.approx(0.9)  # mutlak ağırlık


def test_leaves_without_data_are_left_out_and_counted_as_none():
    weights, data, _, _ = random_book(leaves=3)
    weights["NAME:TABLODA ACIKLANMAYAN"] = 0.2  # serisi hiç yok
    weights["ISIN:BOND"] = 0.1
    data["ISIN:BOND"] = series([0.0] * 104, status=SeriesStatus.NONE)

    result = estimate_risk(weights, data)

    assert result.excluded == {
        "NAME:TABLODA ACIKLANMAYAN": Exclusion.NO_SERIES,
        "ISIN:BOND": Exclusion.NO_SERIES,
    }
    assert result.coverage[SeriesStatus.NONE] == pytest.approx(0.3)
    assert result.covered_weight + 0.3 == pytest.approx(result.total_weight)
    assert "toplam riski değildir" in result.warnings[0]
    assert sum(leaf.contribution for leaf in result.leaves) == pytest.approx(
        result.variance, abs=1e-12
    )


def test_weights_are_not_rescaled_to_the_covered_part():
    values = np.random.default_rng(3).normal(0, 0.03, 104)
    alone = estimate_risk({"A": 0.5}, {"A": series(values)})
    with_gap = estimate_risk({"A": 0.5, "B": 0.5}, {"A": series(values)})
    assert with_gap.variance == pytest.approx(alone.variance)


def test_a_short_series_is_left_out_and_the_others_keep_the_full_window():
    weights, data, _, _ = random_book(leaves=4)
    young = np.random.default_rng(4).normal(0, 0.05, 30)
    weights["ISIN:NEWIPO"] = 0.05
    data["ISIN:NEWIPO"] = series(young, dates=FRIDAYS[-30:])

    result = estimate_risk(weights, data)

    assert result.excluded == {"ISIN:NEWIPO": Exclusion.SHORT}
    assert result.weeks == 104
    assert result.coverage[SeriesStatus.NONE] == pytest.approx(0.05)


def test_a_series_with_gaps_is_dropped_if_it_shrinks_the_window_too_much():
    weights, data, returns, _ = random_book(leaves=3)
    gappy = [None if i % 2 else 0.01 * i for i in range(104)]  # 52 hafta dolu
    weights["ISIN:GAPPY"] = 0.05
    data["ISIN:GAPPY"] = series(gappy)

    assert estimate_risk(weights, data, min_weeks=52).weeks == 52  # 52 ortak hafta yeter
    result = estimate_risk(weights, data, min_weeks=60)
    assert result.excluded == {"ISIN:GAPPY": Exclusion.SHORT}
    assert result.weeks == 104


def test_two_long_enough_series_that_barely_overlap_lose_the_one_with_more_gaps():
    rng = np.random.default_rng(5)
    early = [*rng.normal(0, 0.03, 74), *[None] * 30]  # 74 hafta, ilk 74
    late = [*[None] * 40, *rng.normal(0, 0.03, 64)]  # 64 hafta, son 64; ortak yalnızca 34

    result = estimate_risk(
        {"A": 0.5, "B": 0.5}, {"A": series(early), "B": series(late)}, min_weeks=60
    )

    assert result.excluded == {"B": Exclusion.SHORT}  # daha çok boşluğu olan
    assert result.weeks == 74


def test_a_suspended_week_shrinks_the_common_window():
    weights, data, returns, _ = random_book(leaves=3)
    key = sorted(weights)[0]
    values = list(returns[:, 0])
    values[10] = None
    data[key] = series(values)

    result = estimate_risk(weights, data)
    assert result.weeks == 103
    assert not result.excluded


def test_a_constant_series_is_unknown_risk_not_zero_risk():
    weights, data, _, _ = random_book(leaves=3)
    weights["ISIN:STALE"] = 0.1
    data["ISIN:STALE"] = series([0.0] * 104)  # işlem görmeyen pay: fiyat hiç değişmemiş

    result = estimate_risk(weights, data)

    assert result.excluded == {"ISIN:STALE": Exclusion.CONSTANT}
    assert "ISIN:STALE" not in result.correlation.keys
    assert all(np.isfinite(v) for row in result.correlation.values for v in row)


def test_nothing_to_estimate_gives_no_numbers_and_says_why():
    result = estimate_risk({"A": 0.6, "B": 0.4}, {"A": series([0.01] * 104)})

    assert result.variance is None and result.volatility is None
    assert result.leaves == [] and result.weeks == 0
    assert result.excluded == {"A": Exclusion.CONSTANT, "B": Exclusion.NO_SERIES}
    assert result.coverage[SeriesStatus.NONE] == pytest.approx(1.0)
    assert result.warnings
    assert estimate_risk({}, {}).variance is None


def test_only_the_requested_weeks_are_used():
    weights, data, returns, w = random_book(leaves=4)
    last_year = FRIDAYS[-52:]

    result = estimate_risk(weights, data, dates=last_year)

    sigma = np.cov(returns[-52:], rowvar=False, ddof=1)
    assert (result.start, result.end, result.weeks) == (last_year[0], last_year[-1], 52)
    assert result.variance == pytest.approx(w @ sigma @ w, rel=1e-12)


def test_correlation_shows_the_heaviest_leaves():
    weights, data, _, _ = random_book(leaves=30)
    result = estimate_risk(weights, data, top_n=15)
    corr = np.array(result.correlation.values)

    heaviest = sorted(weights, key=lambda k: -weights[k])[:15]
    assert result.correlation.keys == tuple(heaviest)
    assert corr.shape == (15, 15)
    assert np.allclose(corr, corr.T)
    assert np.allclose(np.diag(corr), 1.0)
    assert (np.abs(corr) <= 1.0).all()
    assert not any("tekil" in w for w in result.warnings)  # 30 yaprak, 104 hafta


def test_more_leaves_than_weeks_still_adds_up_and_says_so():
    """IRF'nin durumu: ~140 yaprak, en fazla 104 hafta. Σ tekil, wᵀΣw yine tutarlı."""
    weights, data, _, _ = random_book(leaves=40, weeks=30)
    result = estimate_risk(weights, data, min_weeks=26)

    assert result.weeks == 30 and len(result.leaves) == 40
    assert result.variance > 0
    assert sum(leaf.contribution for leaf in result.leaves) == pytest.approx(
        result.variance, abs=1e-10
    )
    assert any("tekil" in w for w in result.warnings)


def test_proxy_leaves_are_counted_as_proxy():
    weights, data, returns, _ = random_book(leaves=2)
    weights["ISIN:TRT010928T18"] = 0.3
    data["ISIN:TRT010928T18"] = series(
        returns[:, 0] * 0.1, status=SeriesStatus.PROXY, proxy_for="BIST-KYD DİBS Tüm"
    )

    result = estimate_risk(weights, data)

    assert result.coverage[SeriesStatus.PROXY] == pytest.approx(0.3)
    proxy = next(leaf for leaf in result.leaves if leaf.key == "ISIN:TRT010928T18")
    assert proxy.status is SeriesStatus.PROXY


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"dates": FRIDAYS[:2], "returns": (0.1,)}, "aynı uzunlukta"),
        ({"dates": (FRIDAYS[1], FRIDAYS[0]), "returns": (0.1, 0.2)}, "artan"),
        ({"dates": FRIDAYS[:1], "returns": (float("nan"),)}, "sonlu"),
        ({"dates": FRIDAYS[:1], "returns": (0.1,), "status": SeriesStatus.PROXY}, "proxy_for"),
    ],
)
def test_bad_series_are_refused(kwargs, message):
    args = {"status": SeriesStatus.OBSERVED, "source": "örnek", **kwargs}
    with pytest.raises(ValueError, match=message):
        ReturnSeries(**args)


def test_bad_inputs_are_refused():
    with pytest.raises(ValueError, match="sonlu"):
        estimate_risk({"A": float("inf")}, {})
    with pytest.raises(ValueError, match="min_weeks"):
        estimate_risk({"A": 1.0}, {}, min_weeks=1)
