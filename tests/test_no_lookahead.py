"""No-lookahead tests: the expectation and z-score for week t must not change when we
tamper with data from week t onward. If any future value leaks in, these fail."""
import numpy as np
import pandas as pd
import pytest

from src import surprises as S


@pytest.fixture
def weekly():
    rng = np.random.default_rng(1)
    idx = pd.date_range("2000-01-07", periods=900, freq="W-FRI")
    seasonal = 50 * np.sin(2 * np.pi * np.arange(900) / 52.18)
    return pd.Series(seasonal + rng.normal(0, 10, 900), index=idx, name="change")


def _tamper(s, t):
    s2 = s.copy()
    s2.iloc[t:] = s2.iloc[t:] * 100 + 1e6  # absurd future values
    return s2


@pytest.mark.parametrize("t", [400, 600, 850])
def test_seasonal_uses_only_prior_years(weekly, t):
    a = S.seasonal_expectation(weekly)
    b = S.seasonal_expectation(_tamper(weekly, t))
    # everything up to AND INCLUDING t is unaffected (t's own value is not used for t)
    pd.testing.assert_series_equal(a.iloc[: t + 1], b.iloc[: t + 1])


def test_seasonal_matches_manual(weekly):
    d = weekly.index[600]
    manual = []
    for k in range(1, 6):
        target = d - pd.DateOffset(years=k)
        j = np.argmin(np.abs((weekly.index - target).days))
        manual.append(weekly.iloc[j])
    assert S.seasonal_expectation(weekly).iloc[600] == pytest.approx(np.mean(manual))


@pytest.mark.parametrize("expanding", [False, True])
@pytest.mark.parametrize("t", [500, 800])
def test_forecast_no_lookahead(weekly, t, expanding):
    seas = S.seasonal_expectation(weekly)
    a = S.rolling_forecast_expectation(weekly, seas, expanding=expanding)
    w2 = _tamper(weekly, t)
    b = S.rolling_forecast_expectation(w2, S.seasonal_expectation(w2), expanding=expanding)
    pd.testing.assert_series_equal(a.iloc[: t + 1], b.iloc[: t + 1])
    assert a.iloc[t] == a.iloc[t] and not np.isnan(a.iloc[t])  # actually produced a value


@pytest.mark.parametrize("expanding", [False, True])
def test_zscore_scale_excludes_current(weekly, expanding):
    s = weekly.rename("x")
    t = 500
    a = S.zscore(s, expanding=expanding)
    b = S.zscore(_tamper(s, t + 1), expanding=expanding)
    pd.testing.assert_series_equal(a.iloc[: t + 1], b.iloc[: t + 1])
    # changing ONLY week t's surprise changes z_t linearly (numerator), not via the scale
    s3 = s.copy()
    s3.iloc[t] *= 3
    assert S.zscore(s3, expanding=expanding).iloc[t] == pytest.approx(3 * a.iloc[t])


def test_build_surprises_end_to_end_no_lookahead(weekly):
    inv = pd.DataFrame({"change": weekly})
    a = S.build_surprises(inv)
    inv2 = pd.DataFrame({"change": _tamper(weekly, 700)})
    b = S.build_surprises(inv2)
    cols = ["exp_seasonal", "exp_forecast", "z_seasonal", "z_forecast"]
    # week 700's own surprise changes (its actual changed) but its expectation must not
    pd.testing.assert_frame_equal(a[["exp_seasonal", "exp_forecast"]].iloc[:701], b[["exp_seasonal", "exp_forecast"]].iloc[:701])
    pd.testing.assert_frame_equal(a[cols].iloc[:700], b[cols].iloc[:700])
