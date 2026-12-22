"""The app recalculates the study in JavaScript. Run that engine here and require the same
numbers as the Python results, so the two can never drift apart unnoticed."""
import json

import pandas as pd
import pytest

from src import data as D

racer = pytest.importorskip("py_mini_racer", reason="pip install mini-racer to run the app parity tests")
RES = D.ROOT / "results"
pytestmark = pytest.mark.skipif(not (RES / "robustness_grid.csv").exists(), reason="run run_analysis.py first")
DAY = lambda s: None if s is None else int(pd.Timestamp(s).value // 86_400_000_000_000)
SIG = {("rolling", "seasonal"): "rs", ("rolling", "forecast"): "rf", ("expanding", "seasonal"): "es", ("expanding", "forecast"): "ef"}


@pytest.fixture(scope="module")
def js():
    import build_app
    m = racer.MiniRacer()
    m.eval((D.ROOT / "app" / "engine.js").read_text())
    m.eval("var DATA=" + json.dumps(build_app.payload()) + ";Engine.prepare(DATA.crude);Engine.prepare(DATA.gas);0")
    return lambda expr: json.loads(m.eval(f"JSON.stringify({expr})"))


def test_regressions_match(js):
    span = {"full": (None, None), "pre-2020": (None, "2019-12-31"), "2020+": ("2020-01-01", None)}
    n = 0
    for f, wins in {"event": ["release"], "placebo": ["before"], "drift": ["d1", "d3", "d5"]}.items():
        t = pd.read_csv(RES / f"{f}_regressions.csv")
        for r in t.itertuples():
            w = f"d{r.horizon}" if f == "drift" else wins[0]
            lo, hi = map(DAY, span[r.period])
            o = {"signal": SIG["rolling", r.model], "window": w, "lo": lo, "hi": hi, "dropInferred": r.sample != "all dates"}
            g = js(f"(function(){{var q=Engine.regression(DATA.{r.commodity},{json.dumps(o)});return [q.n,q.coef,q.t,q.r2]}})()")
            assert g[0] == r.n
            assert g[1:] == pytest.approx([r.coef, r.t, r.r2], abs=2e-3)
            n += 1
    assert n == 120


def test_all_120_backtests_match(js):
    grid = pd.read_csv(RES / "robustness_grid.csv")
    got = {}
    for c in ("crude", "gas"):
        for g in js(f"Engine.search(DATA.{c},{{ticks:1,commission:2.5}},{DAY('2020-01-01')})"):
            got[c, g["signal"], g["threshold"], g["hold"]] = g
    assert len(got) == 120
    for r in grid.itertuples(index=False):
        s = got[r.commodity, SIG[r.window, r.model], r.threshold, r.hold]["train" if r.period.startswith("train") else "test"]
        assert s["trades"] == r.trades
        assert s["sharpe"] == pytest.approx(r.sharpe, abs=2e-3)
        assert s["total"] == pytest.approx(r[7], abs=0.05)
        assert s["maxdd"] == pytest.approx(r[-1], abs=0.05)


def test_costs_and_random_baseline(js):
    t = pd.read_csv(RES / "cost_sensitivity.csv")
    for r in t.itertuples(index=False):
        o = {"signal": "rf", "hold": 1, "threshold": 0, "ticks": r[1], "commission": r[2]}
        s = js(f"Engine.backtest(DATA.{r.commodity},{json.dumps(o)}).stats")
        assert s["sharpe"] == pytest.approx(r.sharpe, abs=2e-3)
    b = pd.read_csv(RES / "backtest_baseline.csv")
    b = b[(b.model == "forecast") & (b.hold == 1) & (b.period == "full")].set_index("commodity")
    for c in ("crude", "gas"):
        o = '{signal:"rf",hold:1,threshold:0,ticks:1,commission:2.5}'
        pct = js(f"(function(){{var o={o},t=Engine.backtest(DATA.{c},o);return Engine.random(DATA.{c},o,t,1000,50).beaten}})()")
        assert pct == pytest.approx(b.loc[c, "pct_random_beaten"], abs=4)  # different random draws
