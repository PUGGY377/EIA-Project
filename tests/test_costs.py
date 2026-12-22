"""Cost model and backtest accounting."""
import numpy as np
import pandas as pd
import pytest

from src import backtest as B


def test_cl_round_trip_cost():
    c = B.CostModel.for_commodity("crude", slippage_ticks=1, commission_per_side=2.5)
    # per side: 1 tick ($0.01) + $2.50/1000 bbl = $0.0125/bbl; round trip $0.025 on $80
    assert c.per_side_price_units() == pytest.approx(0.0125)
    assert c.round_trip_return(80.0) == pytest.approx(0.025 / 80)


def test_ng_round_trip_cost():
    c = B.CostModel.for_commodity("gas", slippage_ticks=2, commission_per_side=2.5)
    # per side: 2 * $0.001 + $2.50/10,000 = $0.00225/MMBtu
    assert c.round_trip_return(3.0) == pytest.approx(2 * 0.00225 / 3.0)


def test_zero_cost_and_monotone():
    z = B.CostModel.for_commodity("crude", 0, 0)
    assert z.round_trip_return(50.0) == 0
    costs = [B.CostModel.for_commodity("crude", t, 2.5).round_trip_return(50.0) for t in range(4)]
    assert np.all(np.diff(costs) > 0)


@pytest.fixture
def toy():
    days = pd.bdate_range("2022-01-03", periods=40)
    p = pd.Series(np.linspace(50, 60, 40) + np.sin(np.arange(40)), index=days)
    ev = pd.DataFrame({
        "event_pos": [5, 15, 25], "event_day": days[[5, 15, 25]], "price_entry": p.iloc[[5, 15, 25]].to_numpy(),
        "z": [1.5, -0.3, -2.0],
    })
    for h in (1, 3, 5):
        ev[f"r_fwd_{h}"] = [100 * (p.iloc[i + h] / p.iloc[i] - 1) for i in ev.event_pos]
        ev[f"roll_fwd_{h}"] = False
        ev[f"bad_fwd_{h}"] = False
    return p, ev


def test_trades_direction_threshold_and_net(toy):
    p, ev = toy
    cost = B.CostModel.for_commodity("crude", 1, 2.5)
    tr = B.make_trades(ev, "z", hold=3, threshold=1.0, cost=cost)
    assert len(tr) == 2                       # |z|=0.3 filtered out
    assert list(tr.direction) == [-1, 1]      # build -> short, draw -> long
    np.testing.assert_allclose(tr.net, tr.gross - tr.cost)
    np.testing.assert_allclose(tr.cost, 0.025 / tr.entry_price)


def test_daily_pnl_sums_to_trade_pnl(toy):
    p, ev = toy
    cost = B.CostModel.for_commodity("crude", 2, 5)
    tr = B.make_trades(ev, "z", hold=5, cost=cost)
    pnl = B.daily_pnl(tr, p)
    assert pnl.sum() == pytest.approx(tr.net.sum())
    perf = B.performance(tr, pnl)
    assert perf["total_return_%"] == pytest.approx(100 * tr.net.sum())
    assert perf["max_dd_%"] <= 0


def test_costs_reduce_performance(toy):
    p, ev = toy
    _, _, a = B.run_strategy(ev, p, "z", 3, cost=B.CostModel.for_commodity("crude", 0, 0))
    _, _, b = B.run_strategy(ev, p, "z", 3, cost=B.CostModel.for_commodity("crude", 2, 5))
    assert b["total_return_%"] < a["total_return_%"]
