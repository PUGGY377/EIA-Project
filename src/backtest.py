"""
backtest.py: can a daily-close trader make money from the post-release drift?

Strategy (one futures contract's worth of notional per signal):
  - Observe the report (10:30 ET). At the release-day CLOSE, take a position:
        direction = -sign(z)  (bigger build than expected -> SHORT; bigger draw -> LONG)
    only if |z| >= threshold.
  - Hold h trading days, exit at the close.
  - Trades whose holding window crosses a contract roll are skipped. With a continuous
    "=F" series that P&L would be fictitious; in reality you would roll the position and
    pay extra costs. Skipping is simpler and slightly favours the strategy (fewer costs).

Accounting:
  - P&L is measured as a fraction of entry notional (price x multiplier) with a fixed
    contract count during the trade, so daily marks are dir*(P_d - P_{d-1})/P_entry and
    they sum exactly to the trade's gross return.
  - Equity is ADDITIVE (1 + cumulative sum), not compounded: every trade risks the same
    one-contract notional. This avoids flattering results with compounding.
  - Sharpe = mean/std of DAILY P&L * sqrt(252), with flat days counted as zero.
    This is the Sharpe of the account, not of time-in-market.
  - If two trades overlap (rare; holiday weeks with h=5), they add, so the account is
    briefly 2x notional.

Costs (CostModel): per side = slippage_ticks * tick_size + commission / multiplier
(in price units), divided by the entry price to get a fraction of notional.
Defaults: 1 tick of slippage per side, $2.50 per side all-in (broker + exchange +
clearing), a realistic retail/prop level for CL and NG.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import data as D


@dataclass(frozen=True)
class CostModel:
    tick_size: float
    multiplier: float
    slippage_ticks: float = 1.0
    commission_per_side: float = 2.50  # USD per contract per side

    @classmethod
    def for_commodity(cls, commodity: str, slippage_ticks: float = 1.0, commission_per_side: float = 2.50):
        c = D.COMMODITIES[commodity]
        return cls(c.tick_size, c.multiplier, slippage_ticks, commission_per_side)

    def per_side_price_units(self) -> float:
        return self.slippage_ticks * self.tick_size + self.commission_per_side / self.multiplier

    def round_trip_return(self, entry_price) -> np.ndarray:
        """Round-trip cost as a fraction of entry notional (entry + exit side)."""
        return 2 * self.per_side_price_units() / np.asarray(entry_price, dtype=float)


def make_trades(events: pd.DataFrame, signal: str, hold: int, threshold: float = 0.0,
                cost: CostModel | None = None, direction_override: np.ndarray | None = None) -> pd.DataFrame:
    """One row per trade with gross and net returns (fractions, not %).

    direction_override lets the random baseline reuse the same entry dates and holding
    periods while swapping in random +/-1 directions."""
    e = events.dropna(subset=[signal, f"r_fwd_{hold}"])
    e = e[~e[f"roll_fwd_{hold}"] & ~e[f"bad_fwd_{hold}"]]
    e = e[e[signal].abs() >= threshold]
    e = e[e[signal] != 0]
    direction = -np.sign(e[signal].to_numpy()) if direction_override is None else direction_override[: len(e)]
    gross = direction * e[f"r_fwd_{hold}"].to_numpy() / 100.0
    c = cost.round_trip_return(e["price_entry"].to_numpy()) if cost else np.zeros(len(e))
    return pd.DataFrame({"entry_pos": e["event_pos"].astype(int).to_numpy(), "entry_day": e["event_day"].to_numpy(),
                         "hold": hold, "direction": direction, "z": e[signal].to_numpy(),
                         "entry_price": e["price_entry"].to_numpy(), "gross": gross, "cost": c,
                         "net": gross - c}, index=e.index)


def daily_pnl(trades: pd.DataFrame, prices: pd.Series, start=None, end=None) -> pd.Series:
    """Mark every trade to market daily; costs are booked on the exit day."""
    prices = prices.dropna().sort_index()
    P = prices.to_numpy()
    pnl = np.zeros(len(P))
    for _, t in trades.iterrows():
        i0, h, d = int(t.entry_pos), int(t.hold), t.direction
        for k in range(1, h + 1):
            pnl[i0 + k] += d * (P[i0 + k] - P[i0 + k - 1]) / P[i0]
        pnl[i0 + h] -= t.cost
    s = pd.Series(pnl, index=prices.index, name="pnl")
    if start is not None:
        s = s[s.index >= start]
    if end is not None:
        s = s[s.index <= end]
    return s


def performance(trades: pd.DataFrame, pnl: pd.Series) -> dict:
    eq = 1 + pnl.cumsum()
    dd = eq - eq.cummax()
    sd = pnl.std()
    return {
        "trades": len(trades),
        "total_return_%": 100 * trades["net"].sum(),
        "ann_return_%": 100 * pnl.mean() * 252,
        "ann_vol_%": 100 * sd * np.sqrt(252),
        "sharpe": float(pnl.mean() / sd * np.sqrt(252)) if sd > 0 else np.nan,
        "hit_rate_%": 100 * (trades["net"] > 0).mean() if len(trades) else np.nan,
        "avg_net_bp": 1e4 * trades["net"].mean() if len(trades) else np.nan,
        "avg_cost_bp": 1e4 * trades["cost"].mean() if len(trades) else np.nan,
        "max_dd_%": 100 * dd.min(),
    }


def run_strategy(events, prices, signal, hold, threshold=0.0, cost=None, start=None, end=None):
    ev = events
    if start is not None:
        ev = ev[ev["event_day"] >= start]
    if end is not None:
        ev = ev[ev["event_day"] <= end]
    tr = make_trades(ev, signal, hold, threshold, cost)
    pnl = daily_pnl(tr, prices, start=ev["event_day"].min(), end=end)
    return tr, pnl, performance(tr, pnl)


def random_baseline(events, prices, signal, hold, threshold=0.0, cost=None, n_sims: int = 1000,
                    seed: int = 0, start=None, end=None):
    """Same entry days, holding periods and costs as the real strategy, but the direction
    is a coin flip. Answers: is the surprise sign better than random, after the same costs?
    Returns (array of Sharpe ratios, array of total returns %, list of daily-equity series
    for a few draws for plotting)."""
    ev = events
    if start is not None:
        ev = ev[ev["event_day"] >= start]
    if end is not None:
        ev = ev[ev["event_day"] <= end]
    base = make_trades(ev, signal, hold, threshold, cost)
    rng = np.random.default_rng(seed)
    P = prices.dropna().sort_index()
    sharpes, totals, curves = [], [], []
    # Vectorise: per-trade daily marks for direction +1, then flip signs per simulation.
    Pv = P.to_numpy()
    n_days = len(Pv)
    unit = np.zeros((len(base), n_days))
    for j, t in enumerate(base.itertuples()):
        i0 = t.entry_pos
        for k in range(1, hold + 1):
            unit[j, i0 + k] = (Pv[i0 + k] - Pv[i0 + k - 1]) / Pv[i0]
    cost_mat = np.zeros((len(base), n_days))
    for j, t in enumerate(base.itertuples()):
        cost_mat[j, t.entry_pos + hold] = t.cost
    start_i = P.index.searchsorted(ev["event_day"].min())
    end_i = n_days if end is None else P.index.searchsorted(pd.Timestamp(end), side="right")
    gross_unit = base["gross"].to_numpy() * base["direction"].to_numpy()  # direction +1 gross
    for s in range(n_sims):
        d = rng.choice([-1.0, 1.0], size=len(base))
        pnl = (d @ unit - cost_mat.sum(axis=0))[start_i:end_i]
        sd = pnl.std(ddof=1)
        sharpes.append(pnl.mean() / sd * np.sqrt(252) if sd > 0 else np.nan)
        totals.append(100 * (d * gross_unit - base["cost"].to_numpy()).sum())
        if s < 200:
            curves.append(np.cumsum(pnl))
    idx = P.index[start_i:end_i]
    return np.array(sharpes), np.array(totals), pd.DataFrame(np.array(curves).T, index=idx)


def cost_sensitivity(events, prices, commodity, signal, hold, threshold=0.0,
                     ticks=(0, 1, 2, 3), commissions=(0.0, 2.5, 5.0), start=None, end=None) -> pd.DataFrame:
    rows = []
    for tk in ticks:
        for cm in commissions:
            cost = CostModel.for_commodity(commodity, tk, cm)
            _, _, perf = run_strategy(events, prices, signal, hold, threshold, cost, start, end)
            rows.append({"slippage_ticks_per_side": tk, "commission_per_side_$": cm, **perf})
    return pd.DataFrame(rows)
