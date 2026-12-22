"""
event_study.py: release-day returns, forward drift, and HAC regressions.

Return definitions (all simple returns, in PERCENT):
  r_event   = P(event_day) / P(prev_day) - 1
              prior close -> release-day close. Contains the 10:30 ET release (or 12:00
              on some holiday gas weeks), which comes before the NYMEX settlement
              (14:30 ET for CL and NG).
  r_fwd_h   = P(event_day + h) / P(event_day) - 1, for h in {1, 3, 5} trading days.
              This is the only part a daily-data trader can capture: they see the report
              and enter at the close.
  r_placebo = P(prev_day) / P(prev_day - 1) - 1, the day BEFORE the release. The surprise
              is not public yet, so the coefficient here should be ~0. A big placebo
              coefficient would point to lookahead or misaligned dates.

Contamination flags (each analysis is run with and without them):
  roll_*      the window contains a contract roll day, so the return mixes contracts
  bad_price_* the window touches a non-positive price (WTI, 20 Apr 2020)

Regressions: r = a + b * z + e, with Newey-West (HAC) standard errors.
Events are weekly, so overlap is not a concern for r_event. HAC still guards against
volatility clustering and mild autocorrelation. We use 4 lags (about a month of weekly
events), a common rule of thumb close to floor(4*(n/100)^(2/9)) for n ~ 800.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import statsmodels.api as sm

from . import data as D

HORIZONS = (1, 3, 5)


def build_events(commodity: str, surp: pd.DataFrame, prices: pd.Series, release: pd.DataFrame) -> pd.DataFrame:
    """Join surprises, release dates and prices into one row per report."""
    prices = prices.dropna().sort_index()
    td = prices.index
    ev = surp.join(release, how="inner")
    if "combined" in ev:  # two reports on one day: the return cannot be attributed to either
        ev = ev[~ev["combined"]]
    ev = ev[(ev["release_date"] >= td.min()) & (ev["release_date"] <= td.max())].copy()
    al = D.align_to_trading_days(ev["release_date"], td)
    ev = ev.join(al)
    ev = ev[ev["event_pos"] >= 2]
    rolls = set(D.roll_risk_days(commodity, td))
    roll_mask = np.array([d in rolls for d in td])
    P = prices.to_numpy()
    n = len(P)

    def ret(i0, i1):
        if i1 >= n or i0 < 0:
            return np.nan, False, False
        r = P[i1] / P[i0] - 1
        roll = bool(roll_mask[i0 + 1:i1 + 1].any())  # window (t0, t1]
        bad = bool((P[i0:i1 + 1] <= 0).any())
        return 100 * r, roll, bad

    recs = []
    for we, row in ev.iterrows():
        i = int(row["event_pos"])
        rec = {"week_ending": we}
        rec["r_event"], rec["roll_event"], rec["bad_event"] = ret(i - 1, i)
        rec["r_placebo"], rec["roll_placebo"], rec["bad_placebo"] = ret(i - 2, i - 1)
        for h in HORIZONS:
            rec[f"r_fwd_{h}"], rec[f"roll_fwd_{h}"], rec[f"bad_fwd_{h}"] = ret(i, i + h)
        recs.append(rec)
    out = ev.join(pd.DataFrame(recs).set_index("week_ending"))
    out["commodity"] = commodity
    out["price_entry"] = P[out["event_pos"].astype(int)]
    return out


def hac_ols(y: pd.Series, x: pd.Series, lags: int = 4) -> dict:
    """OLS of y on [1, x] with Newey-West standard errors. Returns a flat dict."""
    d = pd.concat([y, x], axis=1).dropna()
    if len(d) < 20:
        return {"n": len(d), "coef": np.nan, "se": np.nan, "t": np.nan, "p": np.nan, "r2": np.nan, "intercept": np.nan}
    X = sm.add_constant(d.iloc[:, 1].to_numpy())
    m = sm.OLS(d.iloc[:, 0].to_numpy(), X).fit(cov_type="HAC", cov_kwds={"maxlags": lags})
    return {"n": int(m.nobs), "coef": m.params[1], "se": m.bse[1], "t": m.tvalues[1], "p": m.pvalues[1],
            "r2": m.rsquared, "intercept": m.params[0]}


PERIODS = {
    "full": (None, None),
    "pre-2020": (None, "2019-12-31"),
    "2020+": ("2020-01-01", None),
}


def subset(ev: pd.DataFrame, period: str = "full", drop_inferred: bool = False, drop_roll: bool = True,
           ret_col: str = "r_event") -> pd.DataFrame:
    lo, hi = PERIODS[period]
    e = ev
    if lo:
        e = e[e["event_day"] >= lo]
    if hi:
        e = e[e["event_day"] <= hi]
    flag = ret_col.replace("r_", "")
    e = e[~e[f"bad_{flag}"]]
    if drop_roll:
        e = e[~e[f"roll_{flag}"]]
    if drop_inferred:
        e = e[~e["inferred"]]
    return e


def regression_table(events: dict[str, pd.DataFrame], ret_col: str = "r_event", lags: int = 4) -> pd.DataFrame:
    """Coefficient of return on z-surprise for every commodity x model x period x date-filter."""
    rows = []
    for c, ev in events.items():
        for model in ("seasonal", "forecast"):
            for period in PERIODS:
                for drop_inf in (False, True):
                    e = subset(ev, period, drop_inferred=drop_inf, ret_col=ret_col)
                    r = hac_ols(e[ret_col], e[f"z_{model}"], lags)
                    rows.append({"commodity": c, "model": model, "period": period,
                                 "sample": "excl. inferred dates" if drop_inf else "all dates", **r})
    t = pd.DataFrame(rows)
    t["sign_ok"] = t["coef"] < 0  # bigger-than-expected build -> lower price
    return t


def yearly_coefficients(ev: pd.DataFrame, model: str, ret_col: str = "r_event") -> pd.DataFrame:
    """Coefficient per calendar year (about 50 events each), for the stability figure."""
    rows = []
    e = subset(ev, "full", ret_col=ret_col)
    for y, g in e.groupby(e["event_day"].dt.year):
        r = hac_ols(g[ret_col], g[f"z_{model}"], lags=2)
        rows.append({"year": y, **r})
    return pd.DataFrame(rows)


def sign_check(ev: pd.DataFrame, model: str) -> pd.DataFrame:
    """Non-parametric version of the sign test: mean release-day return in surprise buckets.
    If builds are bearish, returns should fall monotonically from big draws to big builds."""
    e = subset(ev, "full").dropna(subset=[f"z_{model}", "r_event"])
    bins = [-np.inf, -1, -0.25, 0.25, 1, np.inf]
    labels = ["big draw vs exp (z<-1)", "draw (-1..-0.25)", "in line (|z|<0.25)", "build (0.25..1)", "big build (z>1)"]
    e = e.assign(bucket=pd.cut(e[f"z_{model}"], bins, labels=labels))
    g = e.groupby("bucket", observed=True)["r_event"]
    return pd.DataFrame({"n": g.size(), "mean_ret_%": g.mean(), "hit_down_%": e.groupby("bucket", observed=True)["r_event"].apply(lambda s: 100 * (s < 0).mean())})
