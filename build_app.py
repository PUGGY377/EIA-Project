"""
build_app.py: packs the study into ONE self-contained HTML file.

    python build_app.py      ->  Inventory_Surprise_Log.html

The file holds the data and the calculation engine, so it opens with a
double-click and needs no server, internet connection or API key. The app recomputes
every number from the embedded data; tests/test_app_parity.py checks it against results/.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from src import data as D
from src import event_study as E
from src import surprises as S

ROOT = Path(__file__).resolve().parent
APP = ROOT / "app"
OUT = ROOT / "Inventory_Surprise_Log.html"


def _num(x, nd):
    return None if x is None or pd.isna(x) else round(float(x), nd)


def commodity_payload(name: str) -> dict:
    c = D.COMMODITIES[name]
    inv, px = D.load_inventory(name), D.load_prices(name)
    roll_s, exp_s = S.build_surprises(inv), S.build_surprises(inv, expanding=True)
    rel = D.build_release_table(name, roll_s.index[roll_s.index >= "2009-12-01"])
    ev = E.build_events(name, roll_s, px, rel)
    ev = ev[ev["event_day"] >= "2010-01-01"]
    td, nd = px.index, 1
    rows = []
    for we, r in ev.iterrows():
        x = exp_s.loc[we]
        rows.append({
            "week": int(we.value // 86_400_000_000_000), "pos": int(r.event_pos),
            "level": _num(inv.loc[we, "level"], 0), "change": _num(r.change, 0),
            "exp": {"rs": _num(r.exp_seasonal, nd), "rf": _num(r.exp_forecast, nd),
                    "es": _num(x.exp_seasonal, nd), "ef": _num(x.exp_forecast, nd)},
            "z": {"rs": _num(r.z_seasonal, 6), "rf": _num(r.z_forecast, 6),
                  "es": _num(x.z_seasonal, 6), "ef": _num(x.z_forecast, 6)},
            "source": r.date_source, "time": r.release_time, "inferred": bool(r.inferred)})
    risk = D.roll_risk_days(name, td)
    return {"tick": c.tick_size, "multiplier": c.multiplier,
            "day": [int(d.value // 86_400_000_000_000) for d in td],
            "close": [round(float(p), 3) for p in px],
            "roll": [int(i) for i in np.flatnonzero(td.isin(risk))], "events": rows}


def payload() -> dict:
    return {name: commodity_payload(name) for name in D.COMMODITIES}


def build() -> Path:
    html = (APP / "template.html").read_text()
    css = (APP / "style.css").read_text()
    data = json.dumps(payload(), separators=(",", ":"))
    for key, val in {"/*CSS*/": css, "/*ENGINE*/": (APP / "engine.js").read_text(),
                     "/*DATA*/": "var DATA=" + data + ";", "/*UI*/": (APP / "ui.js").read_text()}.items():
        assert html.count(key) == 1, key
        html = html.replace(key, val)
    OUT.write_text(html)
    return OUT


if __name__ == "__main__":
    p = build()
    print(p.name, f"{p.stat().st_size / 1e6:.2f} MB")
