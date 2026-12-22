"""
run_analysis.py: the whole study, from data to tables to figures.

    python run_analysis.py            # uses cached data in data/raw/ if present
    python run_analysis.py --refresh  # re-download everything

Writes CSV tables to results/ and PNG figures to figures/. The README and
notebooks/report.ipynb read from these outputs.
"""
from __future__ import annotations

import argparse
import json

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from src import backtest as B
from src import data as D
from src import event_study as E
from src import surprises as S

RESULTS = D.ROOT / "results"
FIGS = D.ROOT / "figures"
TRAIN_END, TEST_START = "2019-12-31", "2020-01-01"
EVENT_START = "2010-01-01"

# Plot styling: two fixed categorical slots (crude=blue, gas=orange), neutral grey for
# baselines, recessive grid. Same colours for the same entity in every figure.
COL = {"crude": "#2a78d6", "gas": "#eb6834"}
GREY, INK, INK2 = "#8a8985", "#0b0b0b", "#52514e"
LABEL = {"crude": "WTI crude (CL)", "gas": "Henry Hub gas (NG)"}
plt.rcParams.update({
    "figure.facecolor": "#fcfcfb", "axes.facecolor": "#fcfcfb", "axes.edgecolor": "#c9c8c3",
    "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2, "axes.grid": True,
    "grid.color": "#e6e5e0", "grid.linewidth": 0.6, "axes.spines.top": False, "axes.spines.right": False,
    "font.size": 10, "axes.titlesize": 11, "axes.titleweight": "bold", "axes.titlecolor": INK,
})


def build_all(expanding: bool = False, price_source: str = "yfinance", refresh: bool = False):
    events, surps, releases = {}, {}, {}
    for c in D.COMMODITIES:
        inv = D.load_inventory(c, refresh)
        su = S.build_surprises(inv, expanding=expanding)
        rel = D.build_release_table(c, su.index[su.index >= "2009-12-01"], refresh)
        p = D.load_prices(c, price_source, refresh)
        ev = E.build_events(c, su, p, rel)
        events[c] = ev[ev["event_day"] >= EVENT_START]
        surps[c], releases[c] = su, rel
    return events, surps, releases


def fmt(df, nd=3):
    return df.round(nd)


def main(refresh: bool = False):
    RESULTS.mkdir(exist_ok=True)
    FIGS.mkdir(exist_ok=True)
    prices = {c: D.load_prices(c, "yfinance", refresh) for c in D.COMMODITIES}
    events, surps, releases = build_all(refresh=refresh)
    summary = {}

    # ---- 0. Data quality -------------------------------------------------------------
    acc = D.rule_vs_archive_accuracy(D.load_inventory("crude").index)
    rule_acc = acc.groupby("holiday_week")["match"].agg(["mean", "count"]).rename(index={False: "standard week", True: "holiday week"})
    rule_acc.to_csv(RESULTS / "release_rule_vs_archive.csv")
    date_src = pd.concat({c: e["date_source"].value_counts() for c, e in events.items()}, axis=1).fillna(0).astype(int)
    date_src.to_csv(RESULTS / "release_date_sources.csv")
    pd.concat(releases).to_csv(RESULTS / "release_table.csv")
    fa = pd.concat({c: S.forecast_accuracy(s[s.index >= EVENT_START]) for c, s in surps.items()}, names=["commodity", "i"]).round(3).droplevel("i")
    fa.to_csv(RESULTS / "expectation_accuracy.csv")
    # Cross-check yfinance against EIA's NYMEX contract-1 settles over their overlap.
    xc = {}
    for c in D.COMMODITIES:
        j = pd.concat([prices[c].rename("yf"), D.load_prices(c, "eia").rename("eia")], axis=1).dropna()
        j = j[(j > 0).all(axis=1)]
        xc[c] = {"overlap_days": len(j), "return_corr": float(j.pct_change().corr().iloc[0, 1]),
                 "share_days_level_diff_gt_0.5pct": float(((j.yf / j.eia - 1).abs() > 0.005).mean())}
    summary["price_crosscheck"] = xc

    # ---- 1. Event study --------------------------------------------------------------
    reg = E.regression_table(events, "r_event")
    reg.to_csv(RESULTS / "event_regressions.csv", index=False)
    plc = E.regression_table(events, "r_placebo")
    plc.to_csv(RESULTS / "placebo_regressions.csv", index=False)
    drift = pd.concat([E.regression_table(events, f"r_fwd_{h}").assign(horizon=h) for h in E.HORIZONS])
    drift.to_csv(RESULTS / "drift_regressions.csv", index=False)
    # Robustness: keep roll-contaminated windows; EIA prices instead of yfinance.
    rows = []
    for c, ev in events.items():
        for m in ("seasonal", "forecast"):
            e = E.subset(ev, "full", drop_roll=False)
            rows.append({"commodity": c, "model": m, "variant": "keep roll days", **E.hac_ols(e.r_event, e[f"z_{m}"])})
    ev_eia, _, _ = build_all(price_source="eia")
    for c, ev in ev_eia.items():
        for m in ("seasonal", "forecast"):
            e = E.subset(ev, "full")
            rows.append({"commodity": c, "model": m, "variant": "EIA settles (2010-2024/04)", **E.hac_ols(e.r_event, e[f"z_{m}"])})
    ev_exp, _, _ = build_all(expanding=True)
    for c, ev in ev_exp.items():
        for m in ("seasonal", "forecast"):
            e = E.subset(ev, "full")
            rows.append({"commodity": c, "model": m, "variant": "expanding windows", **E.hac_ols(e.r_event, e[f"z_{m}"])})
    pd.DataFrame(rows).to_csv(RESULTS / "event_robustness.csv", index=False)
    buckets = pd.concat({(c, m): E.sign_check(ev, m) for c, ev in events.items() for m in ("seasonal", "forecast")}, names=["commodity", "model", "bucket"])
    buckets.to_csv(RESULTS / "sign_buckets.csv")
    yearly = pd.concat({c: E.yearly_coefficients(ev, "forecast") for c, ev in events.items()}, names=["commodity", "i"]).droplevel("i")
    yearly.to_csv(RESULTS / "yearly_coefficients.csv")

    # ---- 2. Backtests ----------------------------------------------------------------
    base_rows, rand_store = [], {}
    for c, ev in events.items():
        for m in ("seasonal", "forecast"):
            for h in E.HORIZONS:
                for per, (lo, hi) in {"full": (None, None), "train <=2019": (None, TRAIN_END), "test 2020+": (TEST_START, None)}.items():
                    cost = B.CostModel.for_commodity(c, 1, 2.5)
                    tr, pnl, perf = B.run_strategy(ev, prices[c], f"z_{m}", h, 0.0, cost, lo, hi)
                    sh, tot, curves = B.random_baseline(ev, prices[c], f"z_{m}", h, 0.0, cost, 1000, 0, lo, hi)
                    base_rows.append({"commodity": c, "model": m, "hold": h, "period": per, **perf,
                                      "random_sharpe_median": float(np.nanmedian(sh)),
                                      "random_sharpe_p95": float(np.nanpercentile(sh, 95)),
                                      "pct_random_beaten": float(100 * np.mean(perf["sharpe"] > sh))})
                    if per == "full":
                        rand_store[(c, m, h)] = (pnl, curves, sh)
    # Robustness: the March-May 2020 COVID crash (WTI fell to ~$10-20) makes percent-of-
    # notional P&L explode for a few crude trades. Re-run without that window so readers can
    # see how much of the headline it drives. Not a "fix": those losses would have been real.
    for c, ev in events.items():
        covid = (ev["event_day"] >= "2020-03-01") & (ev["event_day"] <= "2020-05-31")
        for m in ("seasonal", "forecast"):
            for h in E.HORIZONS:
                cost = B.CostModel.for_commodity(c, 1, 2.5)
                tr, pnl, perf = B.run_strategy(ev[~covid], prices[c], f"z_{m}", h, 0.0, cost)
                sh, _, _ = B.random_baseline(ev[~covid], prices[c], f"z_{m}", h, 0.0, cost, 1000, 0)
                base_rows.append({"commodity": c, "model": m, "hold": h, "period": "full excl. Mar-May 2020", **perf,
                                  "random_sharpe_median": float(np.nanmedian(sh)),
                                  "random_sharpe_p95": float(np.nanpercentile(sh, 95)),
                                  "pct_random_beaten": float(100 * np.mean(perf["sharpe"] > sh))})
    bt = pd.DataFrame(base_rows)
    bt.to_csv(RESULTS / "backtest_baseline.csv", index=False)

    cs = pd.concat({c: B.cost_sensitivity(events[c], prices[c], c, "z_forecast", 1) for c in D.COMMODITIES}, names=["commodity", "i"]).droplevel("i")
    cs.to_csv(RESULTS / "cost_sensitivity.csv")

    # Robustness grid: thresholds x holds x models x window type x period.
    grid = []
    for wname, evset in (("rolling", events), ("expanding", ev_exp)):
        for c, ev in evset.items():
            cost = B.CostModel.for_commodity(c, 1, 2.5)
            for m in ("seasonal", "forecast"):
                for th in (0.0, 0.5, 1.0, 1.5, 2.0):
                    for h in E.HORIZONS:
                        for per, (lo, hi) in {"train <=2019": (None, TRAIN_END), "test 2020+": (TEST_START, None)}.items():
                            _, _, perf = B.run_strategy(ev, prices[c], f"z_{m}", h, th, cost, lo, hi)
                            grid.append({"commodity": c, "window": wname, "model": m, "threshold": th, "hold": h, "period": per, **perf})
    grid = pd.DataFrame(grid)
    grid.to_csv(RESULTS / "robustness_grid.csv", index=False)

    # Honest out-of-sample protocol: choose the config with the best TRAIN Sharpe
    # (requiring >= 30 train trades), then report that one config on TEST. The grid has
    # 2 windows x 2 models x 5 thresholds x 3 holds = 60 configs per commodity, so the
    # in-sample winner is expected to look good by luck alone.
    oos = []
    for c in D.COMMODITIES:
        g = grid[(grid.commodity == c)]
        tr_ = g[(g.period == "train <=2019") & (g.trades >= 30)].sort_values("sharpe", ascending=False)
        best = tr_.iloc[0]
        key = (best.window, best.model, best.threshold, best.hold)
        te = g[(g.period == "test 2020+") & (g.window == key[0]) & (g.model == key[1]) & (g.threshold == key[2]) & (g.hold == key[3])].iloc[0]
        oos.append({"commodity": c, "window": key[0], "model": key[1], "threshold": key[2], "hold": key[3],
                    "configs_searched": len(tr_), "train_sharpe": best.sharpe, "train_trades": best.trades,
                    "test_sharpe": te.sharpe, "test_trades": te.trades, "test_total_return_%": te["total_return_%"],
                    "test_hit_rate_%": te["hit_rate_%"]})
    pd.DataFrame(oos).to_csv(RESULTS / "oos_selection.csv", index=False)

    # ---- 3. Figures ------------------------------------------------------------------
    # (a) scatter of surprise vs release-day return with OLS line
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.4))
    for ax, c in zip(axes, D.COMMODITIES):
        e = E.subset(events[c], "full").dropna(subset=["z_forecast", "r_event"])
        x, y = e["z_forecast"].clip(-4, 4), e["r_event"]
        ax.scatter(x, y, s=10, alpha=0.35, color=COL[c], edgecolors="none")
        r = E.hac_ols(e["r_event"], e["z_forecast"])
        xx = np.linspace(-4, 4, 50)
        ax.plot(xx, r["intercept"] + r["coef"] * xx, color=INK, lw=2)
        ax.axhline(0, color=GREY, lw=0.8)
        ax.axvline(0, color=GREY, lw=0.8)
        ax.set_title(LABEL[c])
        ax.set_xlabel("Surprise z (forecast model); > 0 = bigger build than expected")
        ax.set_ylabel("Release-day return, %")
        ax.set_ylim(np.nanpercentile(y, 0.5) * 1.2, np.nanpercentile(y, 99.5) * 1.2)
        ax.text(0.02, 0.04, f"slope {r['coef']:.2f}%/sd   t(NW) {r['t']:.1f}   R² {r['r2']:.3f}   n={r['n']}",
                transform=ax.transAxes, color=INK2, fontsize=9)
    fig.suptitle("Release-day return vs. inventory surprise, 2010-2026", fontweight="bold", color=INK)
    fig.tight_layout()
    fig.savefig(FIGS / "scatter_surprise_vs_return.png", dpi=150)
    plt.close(fig)

    # (b) coefficient by sub-period: per-year bars + pre-2020 / 2020+ pooled
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2), sharey=True)
    for ax, c in zip(axes, D.COMMODITIES):
        yc = yearly.loc[c]
        ax.bar(yc["year"], yc["coef"], width=0.7, color=COL[c], alpha=0.85)
        ax.errorbar(yc["year"], yc["coef"], yerr=1.96 * yc["se"], fmt="none", ecolor=INK2, elinewidth=1, capsize=2)
        for per, (x0, x1) in {"pre-2020": (2009.6, 2019.4), "2020+": (2019.6, yc["year"].max() + 0.4)}.items():
            rr = reg[(reg.commodity == c) & (reg.model == "forecast") & (reg.period == per) & (reg["sample"] == "all dates")].iloc[0]
            ax.hlines(rr.coef, x0, x1, color=INK, lw=2)
            ax.text(0.02 if per == "pre-2020" else 0.62, 0.96, f"{per} pooled: {rr.coef:.2f} (t {rr.t:.1f})",
                    transform=ax.transAxes, fontsize=9, color=INK, va="top")
        ax.axhline(0, color=GREY, lw=0.8)
        ax.set_xticks(range(2010, int(yc["year"].max()) + 1, 2))
        ax.set_title(LABEL[c])
        ax.set_xlabel("Bars: yearly slope ± 95% CI.  Black lines: pooled sub-period slope")
    axes[0].set_ylabel("% return per 1-sd surprise")
    fig.suptitle("How stable is the reaction? Slope of release-day return on surprise", fontweight="bold", color=INK)
    fig.tight_layout()
    fig.savefig(FIGS / "coefficient_by_period.png", dpi=150)
    plt.close(fig)

    # (c) equity after costs vs random-direction baseline (forecast model, 1-day hold)
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.4))
    for ax, c in zip(axes, D.COMMODITIES):
        pnl, curves, sh = rand_store[(c, "forecast", 1)]
        lo_, md_, hi_ = (100 * curves.quantile(q, axis=1) for q in (0.05, 0.5, 0.95))
        ax.fill_between(curves.index, lo_, hi_, color=GREY, alpha=0.25, lw=0, label="random direction, 5-95%")
        ax.plot(curves.index, md_, color=GREY, lw=1.2, label="random direction, median")
        ax.plot(pnl.index, 100 * pnl.cumsum(), color=COL[c], lw=2, label="surprise signal, after costs")
        ax.axhline(0, color=GREY, lw=0.8)
        ax.axvline(pd.Timestamp(TEST_START), color=INK2, lw=0.8, ls="--")
        row = bt[(bt.commodity == c) & (bt.model == "forecast") & (bt.hold == 1) & (bt.period == "full")].iloc[0]
        ax.set_title(f"{LABEL[c]}: Sharpe {row.sharpe:.2f}, beats {row.pct_random_beaten:.0f}% of random")
        ax.set_ylabel("Cumulative P&L, % of one-contract notional")
        ax.legend(loc="upper left", fontsize=8, frameon=False)
    fig.suptitle("Enter at release-day close, hold 1 day, 1 tick + $2.50 per side", fontweight="bold", color=INK)
    fig.tight_layout()
    fig.savefig(FIGS / "equity_vs_random.png", dpi=150)
    plt.close(fig)

    summary["n_events"] = {c: int(len(e)) for c, e in events.items()}
    (RESULTS / "summary.json").write_text(json.dumps(summary, indent=2, default=float))
    print("done:", {c: len(e) for c, e in events.items()})


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    main(ap.parse_args().refresh)
