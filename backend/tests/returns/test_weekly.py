from datetime import date, timedelta

import pytest

from returns.weekly import fridays, interest_returns, level_returns


def test_fridays_end_on_or_before_the_reference_date():
    days = fridays(date(2026, 9, 30), 104)  # a Wednesday
    assert (days[0], days[-1], len(days)) == (date(2024, 10, 4), date(2026, 9, 25), 104)
    assert all(day.weekday() == 4 for day in days)
    assert fridays(date(2026, 9, 25), 1) == (date(2026, 9, 25),)
    with pytest.raises(ValueError, match="weeks"):
        fridays(date(2026, 9, 25), 0)


def test_weekly_returns_chain_to_the_whole_period():
    weeks = fridays(date(2026, 9, 25), 10)
    levels = {weeks[0] - timedelta(days=7) + timedelta(days=i): 100 + i for i in range(71)}
    product = 1.0
    for r in level_returns(levels, weeks):
        product *= 1 + r
    assert product == pytest.approx(170 / 100)


def test_a_friday_holiday_uses_the_last_close_before_it():
    weeks = (date(2026, 9, 18), date(2026, 9, 25))
    levels = {date(2026, 9, 11): 100.0, date(2026, 9, 17): 110.0, date(2026, 9, 25): 121.0}
    assert level_returns(levels, weeks) == pytest.approx((0.1, 0.1))


def test_old_and_missing_levels_give_no_return_instead_of_zero():
    weeks = fridays(date(2026, 9, 25), 4)
    returns = level_returns({date(2026, 8, 28): 100.0, date(2026, 9, 25): 100.0}, weeks)
    assert returns == (0.0, None, None, None)  # 28.08 is 7, then 14, 21 days old
    assert level_returns({}, weeks) == (None,) * 4


def test_interest_is_earned_at_the_rate_known_when_the_week_began():
    rates = {date(2026, 9, 18): 36.5, date(2026, 9, 25): 73.0}
    assert interest_returns(rates, (date(2026, 9, 25),)) == (pytest.approx(0.365 * 7 / 365),)
