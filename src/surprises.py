"""
surprises.py: expectation proxies and standardized inventory surprises.

Analyst consensus surveys (Reuters/Bloomberg/WSJ polls) are the usual benchmark, but
they aren't free. We build two transparent proxies instead:

  1. SEASONAL: the average change in the same week of the year over the previous 5 years.
     This is the yardstick EIA itself prints in every report ("5-year average").
  2. FORECAST: a small OLS model refit before every release on a trailing window:
         change_t = a + b * seasonal_t + c * change_{t-1} + e_t
     It learns how far this year's flows run from the seasonal norm (b) and how
     persistent recent flows are (c).

NO-LOOKAHEAD CONTRACT (enforced by tests/test_no_lookahead.py):
  The expectation for report t may use only (a) weekly changes from reports released
  BEFORE report t, and (b) data from earlier calendar years. In practice:
    - seasonal_t uses weeks from years y-1 ... y-5 only;
    - the forecast for t is fit on rows strictly before t and uses change_{t-1}, which
      was published one week before report t;
    - the z-score scale for t is computed from surprises strictly before t.
  The weekly reports come out in order and never overlap, so "an earlier row" always
  means "already public at release time t".

Why these proxies make the coefficient SMALLER (attenuation): our expectation is
worse than a real consensus (no weather model for gas, no refinery/import nowcasts for
crude). So our "surprise" = true surprise + noise that the market already expected.
Classic errors-in-variables: the slope is biased toward zero. Any effect we find is
probably a lower bound on the true reaction to true surprises.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def seasonal_expectation(changes: pd.Series, n_years: int = 5, min_years: int = 5, tol_days: int = 3) -> pd.Series:
    """Average weekly change for the same week of the year over the previous n_years.

    For the week ending on date d, we look up the week whose end date is closest to
    d minus k years (k = 1..n_years), within +/- tol_days. Matching by calendar date
    rather than by ISO week number avoids week-53 drift. Uses only earlier years, so it
    is strictly past information. NaN if fewer than min_years matches are found."""
    idx = changes.index
    vals = changes.to_numpy(dtype=float)
    out = np.full(len(idx), np.nan)
    idx_i8 = idx.asi8
    for i, d in enumerate(idx):
        got = []
        for k in range(1, n_years + 1):
            target = d - pd.DateOffset(years=k)
            j = idx.searchsorted(target)
            best = None
            for jj in (j - 1, j):
                if 0 <= jj < len(idx) and abs((idx[jj] - target).days) <= tol_days:
                    if best is None or abs(idx_i8[jj] - target.value) < abs(idx_i8[best] - target.value):
                        best = jj
            if best is not None and best < i and not np.isnan(vals[best]):
                got.append(vals[best])
        if len(got) >= min_years:
            out[i] = np.mean(got)
    return pd.Series(out, index=idx, name="exp_seasonal")


def rolling_forecast_expectation(changes: pd.Series, seasonal: pd.Series, window: int = 156,
                                 expanding: bool = False, min_obs: int = 104) -> pd.Series:
    """One-step-ahead OLS forecast of the weekly change, refit before every report.

    Features: [1, seasonal_t, change_{t-1}].
    Training rows: s < t only (and s >= t - window unless expanding=True).
    Default window = 156 weeks (3 years): long enough to estimate 3 parameters stably,
    short enough to adapt to regime shifts such as the shale era or LNG exports."""
    df = pd.DataFrame({"y": changes, "seas": seasonal, "lag": changes.shift(1)})
    X_all = np.column_stack([np.ones(len(df)), df["seas"].to_numpy(), df["lag"].to_numpy()])
    y_all = df["y"].to_numpy(dtype=float)
    ok = ~np.isnan(X_all).any(axis=1) & ~np.isnan(y_all)
    out = np.full(len(df), np.nan)
    for t in range(len(df)):
        if np.isnan(X_all[t]).any():
            continue
        lo = 0 if expanding else max(0, t - window)
        train = np.arange(lo, t)          # strictly before t
        train = train[ok[train]]
        if len(train) < min_obs:
            continue
        beta, *_ = np.linalg.lstsq(X_all[train], y_all[train], rcond=None)
        out[t] = X_all[t] @ beta
    return pd.Series(out, index=changes.index, name="exp_forecast")


def zscore(surprise: pd.Series, window: int = 104, expanding: bool = False, min_obs: int = 52,
           demean: bool = False) -> pd.Series:
    """Standardize a surprise by the dispersion of PAST surprises only.

    z_t = surprise_t / std(surprise_{t-window} ... surprise_{t-1})

    The .shift(1) is what keeps out lookahead: the scale for week t never includes week t.
    We do NOT demean by default. The surprise already is actual minus expected, so
    subtracting a rolling mean would add a second, ad-hoc expectation and could flip the
    sign of a small surprise. Use demean=True to test that choice.
    Std (not RMS) is used. With demean=False the two are close because surprises are
    roughly mean-zero."""
    s = surprise.astype(float)
    past = s.shift(1)
    if expanding:
        sd = past.expanding(min_periods=min_obs).std()
        mu = past.expanding(min_periods=min_obs).mean()
    else:
        sd = past.rolling(window, min_periods=min_obs).std()
        mu = past.rolling(window, min_periods=min_obs).mean()
    z = (s - mu) / sd if demean else s / sd
    return z.rename(f"z_{surprise.name}" if surprise.name else "z")


def build_surprises(inv: pd.DataFrame, window_forecast: int = 156, window_z: int = 104,
                    expanding: bool = False) -> pd.DataFrame:
    """Full surprise table for one commodity, indexed by week_ending.

    Columns: change, exp_seasonal, exp_forecast, surp_seasonal, surp_forecast,
    z_seasonal, z_forecast. A positive surprise means a bigger build (or smaller draw)
    than expected. Economically that is bearish, so we expect a NEGATIVE return
    coefficient."""
    ch = inv["change"]
    seas = seasonal_expectation(ch)
    fc = rolling_forecast_expectation(ch, seas, window=window_forecast, expanding=expanding)
    out = pd.DataFrame({"change": ch, "exp_seasonal": seas, "exp_forecast": fc})
    for m in ("seasonal", "forecast"):
        out[f"surp_{m}"] = out["change"] - out[f"exp_{m}"]
        out[f"z_{m}"] = zscore(out[f"surp_{m}"].rename(m), window=window_z, expanding=expanding)
    return out


def forecast_accuracy(surp: pd.DataFrame) -> pd.DataFrame:
    """How good is each proxy? Lower RMSE = closer to what a real consensus would be."""
    rows = []
    both = surp.dropna(subset=["surp_seasonal", "surp_forecast"])
    for m in ("seasonal", "forecast"):
        e = both[f"surp_{m}"]
        rows.append({"model": m, "n": len(e), "rmse": float(np.sqrt((e**2).mean())),
                     "mae": float(e.abs().mean()), "bias": float(e.mean()),
                     "r2_vs_actual": float(1 - (e**2).sum() / ((both["change"] - both["change"].mean())**2).sum())})
    return pd.DataFrame(rows)
