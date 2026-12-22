/* engine.js: the study's calculations, in the browser.
   A port of src/event_study.py and src/backtest.py with no DOM access, so
   tests/test_app_parity.py can run it and compare it with results/*.csv. */
var Engine = (function () {
  'use strict';
  var HORIZONS = [1, 3, 5];

  function mean(a) { var s = 0; for (var i = 0; i < a.length; i++) s += a[i]; return s / a.length; }
  function std(a) { // ddof = 1, as pandas
    if (a.length < 2) return NaN;
    var m = mean(a), s = 0;
    for (var i = 0; i < a.length; i++) s += (a[i] - m) * (a[i] - m);
    return Math.sqrt(s / (a.length - 1));
  }
  function quantile(sorted, q) {
    if (!sorted.length) return NaN;
    var p = (sorted.length - 1) * q, i = Math.floor(p), f = p - i;
    return i + 1 < sorted.length ? sorted[i] * (1 - f) + sorted[i + 1] * f : sorted[i];
  }

  /* OLS of y on [1, x] with Newey-West (Bartlett) errors, no small-sample correction. */
  function hac(y, x, lags) {
    var n = y.length, L = lags === undefined ? 4 : lags;
    if (n < 20) return { n: n, coef: NaN, se: NaN, t: NaN, r2: NaN, intercept: NaN };
    var mx = mean(x), my = mean(y), sxx = 0, sxy = 0, syy = 0, i, l;
    for (i = 0; i < n; i++) { sxx += (x[i] - mx) * (x[i] - mx); sxy += (x[i] - mx) * (y[i] - my); syy += (y[i] - my) * (y[i] - my); }
    var b = sxy / sxx, a = my - b * mx, sse = 0, u = new Float64Array(n);
    for (i = 0; i < n; i++) { var e = y[i] - a - b * x[i]; sse += e * e; u[i] = e * (x[i] - mx); }
    var S = 0;
    for (l = 0; l <= L; l++) {
      var g = 0; for (i = l; i < n; i++) g += u[i] * u[i - l];
      S += l === 0 ? g : 2 * (1 - l / (L + 1)) * g;
    }
    var se = Math.sqrt(S) / sxx;
    return { n: n, coef: b, se: se, t: b / se, r2: 1 - sse / syy, intercept: a };
  }

  /* Return in % over (event+from, event+to], with contamination flags. */
  function windowRet(ds, pos, from, to) {
    var i0 = pos + from, i1 = pos + to, P = ds.close;
    if (i0 < 0 || i1 >= P.length) return null;
    var roll = ds.rollCum[i1 + 1] - ds.rollCum[i0 + 1] > 0, bad = false;
    for (var k = i0; k <= i1; k++) if (P[k] <= 0) bad = true;
    return { r: 100 * (P[i1] / P[i0] - 1), roll: roll, bad: bad };
  }
  var WINDOWS = { before: [-2, -1], release: [-1, 0], d1: [0, 1], d3: [0, 3], d5: [0, 5] };

  function prepare(ds) {
    var c = new Int32Array(ds.close.length + 1), isRoll = new Uint8Array(ds.close.length);
    ds.roll.forEach(function (i) { isRoll[i] = 1; });
    for (var i = 0; i < isRoll.length; i++) c[i + 1] = c[i] + isRoll[i];
    ds.rollCum = c; ds.isRoll = isRoll;
    return ds;
  }

  /* Events inside [lo, hi] (day numbers, inclusive). */
  function select(ds, o) {
    return ds.events.filter(function (e) {
      var d = ds.day[e.pos];
      return (o.lo == null || d >= o.lo) && (o.hi == null || d <= o.hi) && !(o.dropInferred && e.inferred);
    });
  }

  function regression(ds, o) {
    var w = WINDOWS[o.window || 'release'], pts = [], X = [], Y = [], dropped = 0;
    select(ds, o).forEach(function (e) {
      var q = windowRet(ds, e.pos, w[0], w[1]), z = e.z[o.signal];
      if (!q || q.bad || z == null) return;
      if (q.roll && !o.keepRoll) { dropped++; return; }
      X.push(z); Y.push(q.r); pts.push({ e: e, z: z, r: q.r });
    });
    var f = hac(Y, X, o.lags); f.points = pts; f.dropped = dropped;
    return f;
  }

  function costPerSide(ds, o) { return o.ticks * ds.tick + o.commission / ds.multiplier; }

  function trades(ds, o) {
    var out = [], pu = costPerSide(ds, o), dir = o.fade ? 1 : -1;
    select(ds, o).forEach(function (e) {
      var z = e.z[o.signal]; if (z == null || z === 0 || Math.abs(z) < o.threshold) return;
      var q = windowRet(ds, e.pos, 0, o.hold); if (!q || q.roll || q.bad) return;
      var d = dir * Math.sign(z), px = ds.close[e.pos], cost = 2 * pu / px;
      out.push({ e: e, pos: e.pos, dir: d, z: z, price: px, exit: ds.close[e.pos + o.hold], gross: d * q.r / 100, cost: cost, net: d * q.r / 100 - cost });
    });
    return out;
  }

  /* First and last price index the P&L series covers, matching run_strategy(). */
  function span(ds, o) {
    var ev = select(ds, o); if (!ev.length) return null;
    var a = ev[0].pos, b = ds.close.length - 1;
    if (o.hi != null) while (b > a && ds.day[b] > o.hi) b--;
    return [a, b];
  }

  function stats(pnl, tr) {
    var m = mean(pnl), sd = std(pnl), eq = 0, pk = -Infinity, dd = 0, net = 0, win = 0, cost = 0;
    for (var i = 0; i < pnl.length; i++) { eq += pnl[i]; if (eq > pk) pk = eq; if (eq - pk < dd) dd = eq - pk; }
    tr.forEach(function (t) { net += t.net; cost += t.cost; if (t.net > 0) win++; });
    return { trades: tr.length, total: 100 * net, sharpe: sd > 0 ? m / sd * Math.sqrt(252) : NaN, vol: 100 * sd * Math.sqrt(252),
      hit: tr.length ? 100 * win / tr.length : NaN, maxdd: 100 * dd, avgNet: tr.length ? 1e4 * net / tr.length : NaN, avgCost: tr.length ? 1e4 * cost / tr.length : NaN };
  }

  function backtest(ds, o) {
    var tr = trades(ds, o), sp = span(ds, o);
    if (!sp) return null;
    var pnl = new Float64Array(sp[1] - sp[0] + 1), P = ds.close;
    tr.forEach(function (t) {
      for (var k = 1; k <= o.hold; k++) { var i = t.pos + k - sp[0]; if (i < pnl.length) pnl[i] += t.dir * (P[t.pos + k] - P[t.pos + k - 1]) / P[t.pos]; }
      var x = t.pos + o.hold - sp[0]; if (x < pnl.length) pnl[x] -= t.cost;
    });
    return { trades: tr, pnl: pnl, start: sp[0], end: sp[1], stats: stats(pnl, tr) };
  }

  function rng(seed) { // mulberry32: seeded, so the same settings always draw the same band
    return function () { seed |= 0; seed = seed + 0x6D2B79F5 | 0; var t = Math.imul(seed ^ seed >>> 15, 1 | seed); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };
  }

  /* Same entries, holds and costs; coin-flip direction. */
  function random(ds, o, bt, sims, points) {
    var n = bt.pnl.length, P = ds.close, r = rng(7), sharpes = [], grid = [], g, s, i, k;
    for (g = 0; g < points; g++) grid.push(Math.round((n - 1) * g / (points - 1)));
    var paths = grid.map(function () { return new Float64Array(sims); });
    var pnl = new Float64Array(n);
    for (s = 0; s < sims; s++) {
      pnl.fill(0);
      for (i = 0; i < bt.trades.length; i++) {
        var t = bt.trades[i], d = r() < 0.5 ? -1 : 1;
        for (k = 1; k <= o.hold; k++) { var j = t.pos + k - bt.start; if (j < n) pnl[j] += d * (P[t.pos + k] - P[t.pos + k - 1]) / P[t.pos]; }
        j = t.pos + o.hold - bt.start; if (j < n) pnl[j] -= t.cost;
      }
      var c = 0, sq = 0; g = 0;
      for (i = 0; i < n; i++) { c += pnl[i]; sq += pnl[i] * pnl[i]; while (g < points && grid[g] === i) paths[g++][s] = 100 * c; }
      var m = c / n, v = (sq - n * m * m) / (n - 1);
      sharpes.push(v > 0 ? m / Math.sqrt(v) * Math.sqrt(252) : NaN);
    }
    var band = paths.map(function (a, gi) { a.sort(); return { i: grid[gi], lo: quantile(a, 0.05), mid: quantile(a, 0.5), hi: quantile(a, 0.95) }; });
    var beaten = 0; sharpes.forEach(function (x) { if (bt.stats.sharpe > x) beaten++; });
    sharpes.sort(function (a, b) { return a - b; });
    return { band: band, sharpes: sharpes, beaten: 100 * beaten / sims };
  }

  var GRID = { signals: ['rs', 'rf', 'es', 'ef'], thresholds: [0, 0.5, 1, 1.5, 2], holds: HORIZONS };
  /* Every configuration, scored before and after a split date. */
  function search(ds, o, split) {
    var out = [];
    GRID.signals.forEach(function (sig) { GRID.thresholds.forEach(function (th) { GRID.holds.forEach(function (h) {
      var q = { signal: sig, threshold: th, hold: h, ticks: o.ticks, commission: o.commission, fade: o.fade, dropInferred: o.dropInferred };
      var a = backtest(ds, Object.assign({}, q, { hi: split - 1 })), b = backtest(ds, Object.assign({}, q, { lo: split }));
      out.push({ signal: sig, threshold: th, hold: h, train: a && a.stats, test: b && b.stats });
    }); }); });
    return out;
  }

  return { prepare: prepare, hac: hac, windowRet: windowRet, WINDOWS: WINDOWS, select: select, regression: regression, backtest: backtest, random: random, search: search, GRID: GRID, mean: mean, std: std, quantile: quantile };
})();
