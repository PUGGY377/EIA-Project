"""Return calculations and contamination flags on a synthetic price path."""
import numpy as np
import pandas as pd
import pytest

from src import event_study as E


@pytest.fixture
def setup(monkeypatch):
    days = pd.bdate_range("2021-03-01", periods=30)
    prices = pd.Series(100 + np.arange(30, dtype=float), index=days)
    # One "roll day" on day index 20
    monkeypatch.setattr(E.D, "roll_risk_days", lambda c, td: pd.DatetimeIndex([days[20]]))
    week_end = [days[4], days[14], days[16]]
    surp = pd.DataFrame({"z_seasonal": [1.0, -1.0, 0.5], "z_forecast": [1.0, -1.0, 0.5]}, index=week_end)
    rel = pd.DataFrame({"release_date": [days[7], days[17], days[19]], "release_time": "10:30",
                        "date_source": "rule_standard", "inferred": False}, index=week_end)
    return days, prices, E.build_events("crude", surp, prices, rel)


def test_event_return(setup):
    days, p, ev = setup
    r = ev.iloc[0]
    assert r.event_day == days[7]
    assert r.r_event == pytest.approx(100 * (107 / 106 - 1))
    assert r.r_placebo == pytest.approx(100 * (106 / 105 - 1))
    for h in (1, 3, 5):
        assert r[f"r_fwd_{h}"] == pytest.approx(100 * ((107 + h) / 107 - 1))
    assert r.price_entry == 107


def test_roll_flags(setup):
    _, _, ev = setup
    r = ev.iloc[1]  # event on day 17: fwd windows (17, 18], (17, 20], (17, 22]
    assert not r.roll_fwd_1
    assert r.roll_fwd_3 and r.roll_fwd_5
    assert not r.roll_event
    r = ev.iloc[2]  # event on day 19: event window (18,19] clean, fwd_1 (19,20] contains roll
    assert not r.roll_event and r.roll_fwd_1


def test_negative_price_flag(monkeypatch):
    days = pd.bdate_range("2020-04-13", periods=12)
    p = pd.Series([20, 19, 18, 18, 17, -37.6, 10, 12, 13, 14, 15, 16.0], index=days)
    monkeypatch.setattr(E.D, "roll_risk_days", lambda c, td: pd.DatetimeIndex([]))
    surp = pd.DataFrame({"z_seasonal": [1.0], "z_forecast": [1.0]}, index=[days[0]])
    rel = pd.DataFrame({"release_date": [days[4]], "release_time": "10:30", "date_source": "x", "inferred": False}, index=[days[0]])
    ev = E.build_events("crude", surp, p, rel)
    assert not ev.iloc[0].bad_event
    assert ev.iloc[0].bad_fwd_1 and ev.iloc[0].bad_fwd_3


def test_hac_recovers_slope():
    rng = np.random.default_rng(0)
    x = pd.Series(rng.normal(size=2000))
    y = -0.5 * x + pd.Series(rng.normal(size=2000))
    r = E.hac_ols(y, x)
    assert r["coef"] == pytest.approx(-0.5, abs=0.06)
    assert r["t"] < -10 and r["n"] == 2000
