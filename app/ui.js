/* ui.js: the interface. All statistics come from engine.js; this file only draws them. */
(function () {
  'use strict';
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var MS = 864e5, MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  var C = { ink: '#10211a', soft: '#4b5e55', minor: '#e4eee8', major: '#c3d8cb', build: '#c4261d', draw: '#1f4e9e', mark: '#ffd91a', band: '#d3dfd8', rule: '#a9bcb1' };
  var NAME = { crude: 'WTI', gas: 'Henry Hub gas' };
  var SIG = { rf: 'Forecast, rolling', rs: 'Seasonal, rolling', ef: 'Forecast, all past', es: 'Seasonal, all past' };
  var WIN = [['before', 'Day before'], ['release', 'Release day'], ['d1', 'Next day'], ['d3', 'Next 3 days'], ['d5', 'Next 5 days']];
  ['crude', 'gas'].forEach(function (k) { Engine.prepare(DATA[k]); });

  var S = { c: 'crude', signal: 'rf', dropInferred: false, lo: null, hi: null, view: 'reaction', window: 'release', keepRoll: false,
    hold: 1, threshold: 0, ticks: 1, commission: 2.5, fade: false, split: 2020, week: null };

  // ---------- formatting ----------
  function dt(d) { return new Date(d * MS); }
  function date(d) { var x = dt(d); return x.getUTCDate() + ' ' + MON[x.getUTCMonth()] + ' ' + x.getUTCFullYear(); }
  function month(d) { var x = dt(d); return MON[x.getUTCMonth()] + ' ' + x.getUTCFullYear(); }
  function year(d) { return dt(d).getUTCFullYear(); }
  function dayOf(y) { return Date.UTC(y, 0, 1) / MS; }
  function num(v, n) { if (v == null || !isFinite(v)) return 'n/a'; var s = Math.abs(v).toFixed(n); return (v < 0 && +s !== 0 ? '\u2212' : '') + s.replace(/\B(?=(\d{3})+(?!\d)(?=\.|$))/g, n ? '' : ','); }
  function sgn(v, n) { return (v > 0 && +v.toFixed(n) !== 0 ? '+' : '') + num(v, n); }
  function pct(v, n) { return sgn(v, n == null ? 2 : n) + '%'; }
  function price(v) { return (v < 0 ? '\u2212' : '') + '$' + Math.abs(v).toFixed(S.c === 'crude' ? 2 : 3); }
  function stock(v, plain) { // change in natural units
    if (v == null) return 'n/a';
    return S.c === 'crude' ? (plain ? num(Math.abs(v) / 1000, 1) : sgn(v / 1000, 1)) + ' million bbl' : (plain ? num(Math.abs(v), 0) : sgn(v, 0)) + ' Bcf';
  }
  function plural(n, w) { return num(n, 0) + ' ' + w + (n === 1 ? '' : 's'); }

  var ds = function () { return DATA[S.c]; };
  function opts(extra) { return Object.assign({ signal: S.signal, dropInferred: S.dropInferred, lo: S.lo, hi: S.hi, window: S.window, keepRoll: S.keepRoll, hold: S.hold, threshold: S.threshold, ticks: S.ticks, commission: S.commission, fade: S.fade }, extra || {}); }
  function bounds() { var d = ds(), e = d.events; return [d.day[e[0].pos], d.day[e[e.length - 1].pos]]; }
  function cur() { var e = ds().events; return e.find(function (x) { return x.week === S.week; }) || e[e.length - 1]; }

  // ---------- tooltip ----------
  var tip = $('#tip');
  function showTip(ev, html) {
    tip.innerHTML = html; tip.style.display = 'block';
    var w = tip.offsetWidth, h = tip.offsetHeight, x = ev.clientX + 14, y = ev.clientY + 14;
    if (x + w > innerWidth - 8) x = ev.clientX - w - 12;
    if (y + h > innerHeight - 8) y = ev.clientY - h - 12;
    tip.style.left = Math.max(6, x) + 'px'; tip.style.top = Math.max(6, y) + 'px';
  }
  function hideTip() { tip.style.display = 'none'; }

  // ---------- drawing helpers ----------
  function niceTicks(a, b, n) {
    var raw = (b - a) / n, p = Math.pow(10, Math.floor(Math.log(raw) / Math.LN10)), f = raw / p, st = (f < 1.5 ? 1 : f < 3.5 ? 2 : f < 7.5 ? 5 : 10) * p, out = [];
    for (var v = Math.ceil(a / st - 1e-9) * st; v <= b + st * 1e-6; v += st) out.push(Math.abs(v) < st * 1e-9 ? 0 : v);
    out.step = st; return out;
  }
  function L(x1, y1, x2, y2, c, w, d) { return '<line x1="' + x1.toFixed(1) + '" y1="' + y1.toFixed(1) + '" x2="' + x2.toFixed(1) + '" y2="' + y2.toFixed(1) + '" stroke="' + c + '" stroke-width="' + (w || 1) + '"' + (d ? ' stroke-dasharray="' + d + '"' : '') + '/>'; }
  function T(x, y, s, a, k) { return '<text x="' + x.toFixed(1) + '" y="' + y.toFixed(1) + '" text-anchor="' + (a || 'start') + '"' + (k ? ' class="k"' : '') + '>' + s + '</text>'; }
  /* Graph-paper frame: fine and heavy green rules, then axis labels. */
  function frame(el, h, m, xd, yd, o) {
    o = o || {};
    var w = Math.max(260, el.clientWidth), x = function (v) { return m.l + (v - xd[0]) / (xd[1] - xd[0]) * (w - m.l - m.r); }, y = function (v) { return h - m.b - (v - yd[0]) / (yd[1] - yd[0]) * (h - m.t - m.b); };
    var xt = o.xt || niceTicks(xd[0], xd[1], Math.max(3, w / 90)), yt = niceTicks(yd[0], yd[1], o.ny || Math.max(3, h / 55)), g = '', i, v;
    var eachMinor = function (ticks, d, f) { if (!ticks.step) return; var st = ticks.step / 5; for (v = Math.ceil(d[0] / st) * st; v <= d[1] + 1e-9; v += st) f(v); };
    eachMinor(yt, yd, function (v) { g += L(m.l, y(v), w - m.r, y(v), C.minor); });
    if (!o.noXminor) eachMinor(xt, xd, function (v) { g += L(x(v), m.t, x(v), h - m.b, C.minor); });
    xt.forEach(function (v) { g += L(x(v), m.t, x(v), h - m.b, C.major); });
    yt.forEach(function (v) { g += L(m.l, y(v), w - m.r, y(v), C.major) + T(m.l - 7, y(v) + 4, o.yf ? o.yf(v) : num(v, yt.step < 1 ? 1 : 0), 'end'); });
    xt.forEach(function (v) { g += T(x(v), h - m.b + 17, o.xf ? o.xf(v) : num(v, xt.step < 1 ? 1 : 0), 'middle'); });
    if (yd[0] < 0 && yd[1] > 0) g += L(m.l, y(0), w - m.r, y(0), C.ink, 1);
    return { w: w, h: h, x: x, y: y, m: m, g: g, done: function (s, label) { el.innerHTML = '<svg viewBox="0 0 ' + w + ' ' + h + '" height="' + h + '" role="img" aria-label="' + label + '">' + g + s + '</svg>'; return el.firstChild; } };
  }
  function yearTicks(a, b, w) { var y0 = year(a), y1 = year(b), st = Math.max(1, Math.ceil((y1 - y0 + 1) / Math.max(2, w / 48))), o = []; for (var y = y0; y <= y1; y++) if ((y - y0) % st === 0 && dayOf(y) >= a - 20) o.push(dayOf(y)); return o.length ? o : [a]; }
  function openReport(week) { S.week = week; S.view = 'report'; render(true); }
  function nearest(svg, pts, onPick, html) {
    function find(ev) { var r = svg.getBoundingClientRect(), k = svg.viewBox.baseVal.width / r.width, mx = (ev.clientX - r.left) * k, my = (ev.clientY - r.top) * k, b = null, bd = 600; pts.forEach(function (p) { var d = (p.x - mx) * (p.x - mx) + (p.y - my) * (p.y - my); if (d < bd) { bd = d; b = p; } }); return b; }
    svg.addEventListener('mousemove', function (ev) { var p = find(ev); svg.style.cursor = p ? 'pointer' : ''; if (p) showTip(ev, html(p)); else hideTip(); });
    svg.addEventListener('mouseleave', hideTip);
    svg.addEventListener('click', function (ev) { var p = find(ev); if (p) { hideTip(); onPick(p); } });
  }

  // ---------- the log strip ----------
  var body = $('#logbody'), cv = $('#logcanvas');
  function tracks(w) { var yr = 38, rest = w - yr; return { yr: yr, a: [yr, yr + rest * .38], b: [yr + rest * .38, yr + rest * .68], c: [yr + rest * .68, w] }; }
  function logRange() { var b = bounds(); return [b[0] - 10, b[1] + 10]; }
  function yOf(d) { var r = logRange(); return (d - r[0]) / (r[1] - r[0]) * body.clientHeight; }
  function dOf(y) { var r = logRange(); return Math.round(r[0] + y / body.clientHeight * (r[1] - r[0])); }
  var PMAX = { crude: 130, gas: 10 }, RMAX = { crude: 8, gas: 12 };
  function drawLog() {
    var w = body.clientWidth, h = body.clientHeight, k = devicePixelRatio || 1, g = cv.getContext('2d'), t = tracks(w), d = ds(), i, y;
    cv.width = w * k; cv.height = h * k; g.setTransform(k, 0, 0, k, 0, 0); g.fillStyle = '#fff'; g.fillRect(0, 0, w, h);
    [t.a, t.b, t.c].forEach(function (tr, ti) { var n = ti === 0 ? 12 : ti === 1 ? 8 : 5; for (i = 0; i <= n; i++) { g.fillStyle = i % (n / (n === 5 ? 5 : 4)) === 0 ? C.major : C.minor; g.fillRect(Math.round(tr[0] + (tr[1] - tr[0]) * i / n), 0, 1, h); } });
    var r = logRange();
    for (var yy = year(r[0]); yy <= year(r[1]); yy++) for (var q = 0; q < 4; q++) { y = Math.round(yOf(Date.UTC(yy, q * 3, 1) / MS)); if (y < 0) continue; g.fillStyle = q ? C.minor : C.rule; g.fillRect(q ? t.yr : 0, y, w, 1); }
    var bar = Math.max(1, h / d.events.length * .95), za = (t.a[0] + t.a[1]) / 2, zs = (t.a[1] - t.a[0]) / 2 / 3, rb = (t.b[0] + t.b[1]) / 2, rs = (t.b[1] - t.b[0]) / 2 / RMAX[S.c];
    d.events.forEach(function (e) {
      var z = e.z[S.signal], yy = yOf(d.day[e.pos]), q = Engine.windowRet(d, e.pos, -1, 0);
      if (z != null) { var len = Math.max(-3, Math.min(3, z)) * zs; g.fillStyle = z > 0 ? C.build : C.draw; g.fillRect(Math.min(za, za + len), yy - bar / 2, Math.abs(len), bar); }
      if (q && !q.bad) { var l = Math.max(-RMAX[S.c], Math.min(RMAX[S.c], q.r)) * rs; g.fillStyle = q.roll ? '#b9c6bf' : C.ink; g.fillRect(Math.min(rb, rb + l), yy - bar / 2, Math.abs(l), bar); }
    });
    g.fillStyle = C.ink; g.fillRect(Math.round(za), 0, 1, h); g.fillRect(Math.round(rb), 0, 1, h);
    g.beginPath(); for (i = 0; i < d.close.length; i++) { var px = t.c[0] + Math.max(0, Math.min(1, d.close[i] / PMAX[S.c])) * (t.c[1] - t.c[0]), py = yOf(d.day[i]); i ? g.lineTo(px, py) : g.moveTo(px, py); }
    g.strokeStyle = C.ink; g.lineWidth = 1.1; g.stroke();
    [t.a[0], t.b[0], t.c[0]].forEach(function (x) { g.fillStyle = C.ink; g.fillRect(Math.round(x), 0, 1, h); });
    g.fillStyle = C.soft; g.font = '600 13px ' + getComputedStyle(document.body).fontFamily;
    for (yy = year(r[0]) + 1; yy <= year(r[1]); yy++) if (yOf(dayOf(yy)) + 16 < h) g.fillText(yy, 5, yOf(dayOf(yy)) + 14);
    var hd = $('#loghead'), H = 62, mid = function (x) { return (x[0] + x[1]) / 2; };
    hd.innerHTML = '<svg viewBox="0 0 ' + w + ' ' + H + '" height="' + H + '" role="img" aria-label="Track headings">' + T(mid(t.a), 18, 'Surprise', 'middle', 1) + T(mid(t.b), 18, 'Release day', 'middle', 1) + T(mid(t.c), 18, 'Price', 'middle', 1) +
      '<text x="' + (t.a[0] + 5) + '" y="37" style="fill:' + C.draw + '">Draw</text><text x="' + (t.a[1] - 5) + '" y="37" text-anchor="end" style="fill:' + C.build + '">Build</text>' + T(mid(t.b), 37, '% move', 'middle') + T(mid(t.c), 37, S.c === 'crude' ? '$/bbl' : '$/MMBtu', 'middle') +
      T(t.a[0] + 5, 55, '\u22123\u03c3') + T(t.a[1] - 5, 55, '+3\u03c3', 'end') + T(t.b[0] + 5, 55, '\u2212' + RMAX[S.c]) + T(t.b[1] - 5, 55, '+' + RMAX[S.c], 'end') + T(t.c[0] + 5, 55, '0') + T(t.c[1] - 5, 55, PMAX[S.c], 'end') +
      [t.a[0], t.b[0], t.c[0]].map(function (x) { return L(x, 0, x, H, C.ink); }).join('') + '</svg>';
    placeBrush();
  }
  function placeBrush() {
    var b = bounds(), lo = S.lo == null ? b[0] : S.lo, hi = S.hi == null ? b[1] : S.hi, h = body.clientHeight, y0 = S.lo == null ? 1 : yOf(lo), y1 = S.hi == null ? h - 1 : yOf(hi);
    $('#shadeTop').style.cssText = 'top:0;height:' + Math.max(0, y0) + 'px'; $('#shadeBot').style.cssText = 'top:' + y1 + 'px;bottom:0';
    $('#hTop').style.top = y0 + 'px'; $('#hBot').style.top = y1 + 'px';
    [['#hTop', lo], ['#hBot', hi]].forEach(function (a) { var n = $(a[0]); n.setAttribute('aria-valuemin', b[0]); n.setAttribute('aria-valuemax', b[1]); n.setAttribute('aria-valuenow', a[1]); n.setAttribute('aria-valuetext', date(a[1])); });
    $('#logcursor').style.top = yOf(ds().day[cur().pos]) + 'px';
    $('#rangeText').textContent = month(lo) + ' to ' + month(hi) + ', ' + plural(Engine.select(ds(), opts()).length, 'report');
    $('#resetRange').disabled = S.lo == null && S.hi == null;
  }
  function setRange(a, b) {
    var q = bounds(); if (a > b) { var t = a; a = b; b = t; }
    if (b - a < 200) { b = Math.min(q[1], a + 200); a = Math.min(a, b - 200); }
    S.lo = a <= q[0] + 5 ? null : a; S.hi = b >= q[1] - 5 ? null : b; placeBrush(); later();
  }
  var pend; function later() { if (pend) return; pend = requestAnimationFrame(function () { pend = 0; draw(); save(); }); }
  body.addEventListener('pointerdown', function (ev) {
    var top = body.getBoundingClientRect().top, y0 = ev.clientY - top, id = ev.target.id, moved = false, b = bounds(), lo = S.lo == null ? b[0] : S.lo, hi = S.hi == null ? b[1] : S.hi;
    if (ev.button) return;
    if (id === 'hTop' || id === 'hBot') ev.target.focus();
    body.setPointerCapture(ev.pointerId);
    function mv(e) {
      var y = Math.max(0, Math.min(body.clientHeight, e.clientY - top)); if (!moved && Math.abs(y - y0) < 4) return; moved = true; hideTip();
      if (id === 'hTop') setRange(Math.min(dOf(y), hi - 200), hi); else if (id === 'hBot') setRange(lo, Math.max(dOf(y), lo + 200)); else setRange(dOf(y0), dOf(y));
    }
    function up() { body.removeEventListener('pointermove', mv); body.removeEventListener('pointerup', up); body.removeEventListener('pointercancel', up); if (!moved && id !== 'hTop' && id !== 'hBot') { var e = atY(y0); if (e) openReport(e.week); } }
    body.addEventListener('pointermove', mv); body.addEventListener('pointerup', up); body.addEventListener('pointercancel', up); ev.preventDefault();
  });
  function atY(y) { var d = dOf(y), k = ds(), best = null, bd = 1e9; k.events.forEach(function (e) { var q = Math.abs(k.day[e.pos] - d); if (q < bd) { bd = q; best = e; } }); return best; }
  function brief(e, extra) { var d = ds(), z = e.z[S.signal], q = Engine.windowRet(d, e.pos, -1, 0); return '<b>' + date(d.day[e.pos]) + '</b><br>Stocks ' + stock(e.change) + '<br>Expected ' + stock(e.exp[S.signal]) + '<br>Surprise ' + sgn(z, 2) + '\u03c3<br>Release day ' + (q && !q.bad ? pct(q.r) + (q.roll ? ' (contract roll)' : '') : 'n/a') + (extra || ''); }
  body.addEventListener('mousemove', function (ev) { if (ev.buttons) return; var e = atY(ev.clientY - body.getBoundingClientRect().top); if (e) showTip(ev, brief(e)); });
  body.addEventListener('mouseleave', hideTip);
  ['#hTop', '#hBot'].forEach(function (id, i) { $(id).addEventListener('keydown', function (ev) { var k = { ArrowUp: -30, ArrowDown: 30, PageUp: -365, PageDown: 365 }[ev.key]; if (!k) return; ev.preventDefault(); var b = bounds(), lo = S.lo == null ? b[0] : S.lo, hi = S.hi == null ? b[1] : S.hi; if (i) setRange(lo, Math.max(lo + 200, Math.min(b[1], hi + k))); else setRange(Math.min(hi - 200, Math.max(b[0], lo + k)), hi); }); });

  // ---------- controls ----------
  function seg(key, items, label) { return '<div class="ctl"><span>' + label + '</span><div class="seg" data-key="' + key + '">' + items.map(function (i) { return '<button data-v="' + i[0] + '" aria-pressed="' + (String(S[key]) === String(i[0])) + '">' + i[1] + '</button>'; }).join('') + '</div></div>'; }
  function slider(key, label, a, b, st, f) { return '<label class="ctl"><span>' + label + ' <b data-out="' + key + '">' + f(S[key]) + '</b></span><input type="range" data-key="' + key + '" min="' + a + '" max="' + b + '" step="' + st + '" value="' + S[key] + '"></label>'; }
  var FMT = { threshold: function (v) { return v ? num(v, 2) + '\u03c3' : 'none'; }, ticks: function (v) { return plural(+v, 'tick').replace(/^(\d+)/, function () { return num(v, v % 1 ? 1 : 0); }); }, commission: function (v) { return '$' + (+v).toFixed(2); }, split: function (v) { return v; } };
  function coerce(k, v) { return k === 'fade' ? v === 'true' : k === 'window' ? v : +v; }
  function wire(root) {
    $$('.seg[data-key]', root).forEach(function (s) { s.addEventListener('click', function (ev) { var b = ev.target.closest('button'); if (!b) return; var k = s.dataset.key; S[k] = coerce(k, b.dataset.v); $$('button', s).forEach(function (x) { x.setAttribute('aria-pressed', x === b); }); draw(); save(); }); });
    $$('input[type=range]', root).forEach(function (r) { r.addEventListener('input', function () { S[r.dataset.key] = +r.value; $('[data-out="' + r.dataset.key + '"]', root).textContent = FMT[r.dataset.key](S[r.dataset.key]); later(); }); });
    $$('input[type=checkbox][data-key]', root).forEach(function (r) { r.addEventListener('change', function () { S[r.dataset.key] = r.checked; draw(); save(); }); });
  }
  function csv(name, rows) { var a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([rows.map(function (r) { return r.join(','); }).join('\n')], { type: 'text/csv' })); a.download = name; a.click(); setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000); }
  function iso(d) { return dt(d).toISOString().slice(0, 10); }

  function read(items) { $('#say').textContent = ''; $('#read').innerHTML = items.map(function (i) { return '<div><dt>' + i[0] + '</dt><dd>' + i[1] + '</dd></div>'; }).join(''); }
  function empty(msg, ids) { $('#say').textContent = msg; $('#read').innerHTML = ''; ids.forEach(function (i) { $(i).innerHTML = ''; }); }

  // ---------- views ----------
  var V = {};

  V.reaction = {
    html: function () {
      return '<div class="controls">' + seg('window', WIN, 'Measure the return over') +
        '<label class="check"><input type="checkbox" data-key="keepRoll"' + (S.keepRoll ? ' checked' : '') + '> Keep contract-roll windows</label></div><p class="empty" id="say"></p><dl class="read" id="read"></dl>' +
        '<div class="sheet two"><div><h2 id="scT"></h2><p class="note">Hollow: off the scale. Click a dot to open the report.</p><div class="plot" id="sc"></div></div><div><h2>Average return by size of surprise</h2><div class="plot" id="bk"></div><div class="split"><h2>Slope by return window</h2><p class="note">% per 1\u03c3 surprise, 95% interval. Filled: |t| over 1.96. Click to select.</p><div class="plot" id="tm"></div></div></div></div>' +
        '<div class="sheet"><div><h2>Slope by year</h2><p class="note">% per 1\u03c3 surprise, 95% interval. Filled: interval excludes zero. Dashed: whole period. Click to mark the year.</p><div class="plot" id="yr"></div></div></div>';
    },
    draw: function () {
      var d = ds(), f = Engine.regression(d, opts()), w = S.window;
      if (!isFinite(f.coef)) return empty('Fewer than 20 usable reports. Mark a longer period.', ['#sc', '#bk', '#tm', '#yr']);
      read([['Slope per 1\u03c3', pct(f.coef)], ['95% interval', pct(f.coef - 1.96 * f.se) + ' to ' + pct(f.coef + 1.96 * f.se)], ['t-statistic', num(f.t, 2)], ['R\u00b2', num(100 * f.r2, 1) + '%'], ['Reports', num(f.n, 0)], ['Left out, contract roll', num(f.dropped, 0)]]);
      $('#scT').textContent = 'Surprise and return';
      // scatter
      var ys = f.points.map(function (p) { return Math.abs(p.r); }).sort(function (a, b) { return a - b; }), ym = Math.max(2, Math.ceil(Engine.quantile(ys, .99) * 1.1)), clip = function (v, m) { return Math.max(-m, Math.min(m, v)); };
      var q = frame($('#sc'), 430, { l: 44, r: 12, t: 10, b: 40 }, [-4, 4], [-ym, ym], { yf: function (v) { return num(v, 0) + '%'; } }), s = L(q.x(0), q.m.t, q.x(0), q.h - q.m.b, C.ink), pts = [];
      f.points.forEach(function (p) { var o = { x: q.x(clip(p.z, 4)), y: q.y(clip(p.r, ym)), e: p.e, r: p.r }; pts.push(o); var c = p.z > 0 ? C.build : C.draw, out = Math.abs(p.z) > 4 || Math.abs(p.r) > ym; s += '<circle cx="' + o.x.toFixed(1) + '" cy="' + o.y.toFixed(1) + '" r="3.2" fill="' + (out ? '#fff' : c) + '" stroke="' + c + '" stroke-width="' + (out ? 1.4 : 0) + '" fill-opacity="' + (out ? 1 : .55) + '"/>'; });
      var yl = function (z) { return q.y(clip(f.intercept + f.coef * z, ym)); };
      s += L(q.x(-4), yl(-4), q.x(4), yl(4), '#fff', 7) + L(q.x(-4), yl(-4), q.x(4), yl(4), C.ink, 3) + T(q.x(-4), q.h - 4, 'Bigger draw than expected') + T(q.x(4), q.h - 4, 'Bigger build than expected', 'end');
      nearest(q.done(s, 'Scatter of surprise against return'), pts, function (p) { openReport(p.e.week); }, function (p) { return brief(p.e, w === 'release' ? '' : '<br>' + WIN.find(function (x) { return x[0] === w; })[1] + ' ' + pct(p.r)); });
      // buckets
      var B = [['Big draw', -1e9, -1], ['Draw', -1, -.25], ['In line', -.25, .25], ['Build', .25, 1], ['Big build', 1, 1e9]].map(function (b) { var r = f.points.filter(function (p) { return p.z > b[1] && p.z <= b[2]; }).map(function (p) { return p.r; }); return { n: b[0], k: r.length, v: r.length ? Engine.mean(r) : 0 }; });
      var bm = Math.max(.5, Math.max.apply(0, B.map(function (b) { return Math.abs(b.v); })) * 1.35), el = $('#bk'), W = Math.max(260, el.clientWidth), x0 = 74, xr = W - 62, xm = (x0 + xr) / 2, xx = function (v) { return xm + v / bm * (xr - xm - 34); }; s = '';
      B.forEach(function (b, i) { var y = 8 + i * 27, a = xx(Math.min(0, b.v)), z = xx(Math.max(0, b.v)); s += T(0, y + 15, b.n, 'start', 1) + '<rect x="' + a.toFixed(1) + '" y="' + (y + 2) + '" width="' + Math.max(1, z - a).toFixed(1) + '" height="18" fill="' + (i < 2 ? C.draw : i > 2 ? C.build : C.soft) + '"/>' + T(b.v >= 0 ? z + 5 : a - 5, y + 16, b.k ? pct(b.v) : 'n/a', b.v >= 0 ? 'start' : 'end', 1) + T(W, y + 15, num(b.k, 0), 'end'); });
      el.innerHTML = '<svg viewBox="0 0 ' + W + ' 160" height="160" role="img" aria-label="Average return by surprise bucket">' + L(xm, 2, xm, 142, C.ink) + s + T(W, 157, 'reports', 'end') + '</svg>';
      // timing ladder
      var R = WIN.map(function (a) { var g = Engine.regression(d, opts({ window: a[0] })); return { k: a[0], n: a[1], b: g.coef, lo: g.coef - 1.96 * g.se, hi: g.coef + 1.96 * g.se, t: g.t }; }), mx = Math.max.apply(0, R.map(function (r) { return Math.max(Math.abs(r.lo), Math.abs(r.hi)); })) * 1.05;
      el = $('#tm'); W = Math.max(260, el.clientWidth); x0 = 92; xx = function (v) { return x0 + (v + mx) / (2 * mx) * (W - x0 - 52); }; s = '';
      niceTicks(-mx, mx, 4).forEach(function (v) { s += L(xx(v), 0, xx(v), 140, v ? C.major : C.ink) + T(xx(v), 156, num(v, 1) + '%', 'middle'); });
      R.forEach(function (r, i) { var y = 14 + i * 28; s += '<g class="hit" data-w="' + r.k + '"><rect x="0" y="' + (y - 13) + '" width="' + W + '" height="26" fill="' + (r.k === w ? C.mark : '#fff') + '" fill-opacity="' + (r.k === w ? .55 : 0) + '"/>' + T(4, y + 4, r.n, 'start', r.k === w) + L(xx(r.lo), y, xx(r.hi), y, C.ink, 2) + '<circle cx="' + xx(r.b).toFixed(1) + '" cy="' + y + '" r="5" fill="' + (Math.abs(r.t) > 1.96 ? C.ink : '#fff') + '" stroke="' + C.ink + '" stroke-width="2"/>' + T(W - 3, y + 4, 't ' + num(r.t, 1), 'end') + '</g>'; });
      el.innerHTML = '<svg viewBox="0 0 ' + W + ' 160" height="160" role="img" aria-label="Slope in each return window">' + s + '</svg>';
      $$('[data-w]', el).forEach(function (n) { n.addEventListener('click', function () { S.window = n.dataset.w; render(); }); });
      // years
      var by = {}; f.points.forEach(function (p) { (by[year(d.day[p.e.pos])] = by[year(d.day[p.e.pos])] || []).push(p); });
      var Y = Object.keys(by).map(function (y) { var g = Engine.hac(by[y].map(function (p) { return p.r; }), by[y].map(function (p) { return p.z; }), 2); return { y: +y, b: g.coef, lo: g.coef - 1.96 * g.se, hi: g.coef + 1.96 * g.se, n: g.n }; }).filter(function (r) { return isFinite(r.b); });
      if (!Y.length) { $('#yr').innerHTML = '<p class="note">No year in this period has 20 usable reports.</p>'; return; }
      var a = 0, b = 0; Y.forEach(function (r) { a = Math.min(a, r.lo); b = Math.max(b, r.hi); });
      var y0 = Y[0].y - .6, y1 = Y[Y.length - 1].y + .6, tk = Y.map(function (r) { return r.y; }), skip = Math.ceil(tk.length / Math.max(3, $('#yr').clientWidth / 46)); tk = tk.filter(function (v, i) { return i % skip === 0; });
      q = frame($('#yr'), 210, { l: 44, r: 12, t: 8, b: 26 }, [y0, y1], [a * 1.05 - .05, b * 1.05 + .05], { xt: tk, xf: String, noXminor: true, ny: 4, yf: function (v) { return num(v, 1) + '%'; } }); s = '';
      s += L(q.x(y0), q.y(f.coef), q.x(y1), q.y(f.coef), C.ink, 1.5, '6 4');
      var yp = Y.map(function (r) { var c = C.ink; s += L(q.x(r.y), q.y(r.lo), q.x(r.y), q.y(r.hi), c, 2) + '<circle cx="' + q.x(r.y).toFixed(1) + '" cy="' + q.y(r.b).toFixed(1) + '" r="5" fill="' + (r.lo > 0 || r.hi < 0 ? c : '#fff') + '" stroke="' + c + '" stroke-width="2"/>'; return { x: q.x(r.y), y: q.y(r.b), r: r }; });
      nearest(q.done(s, 'Yearly slopes'), yp, function (p) { setRange(dayOf(p.r.y), dayOf(p.r.y + 1) - 1); }, function (p) { return '<b>' + p.r.y + '</b><br>' + pct(p.r.b) + ' per 1\u03c3<br>95% interval ' + pct(p.r.lo) + ' to ' + pct(p.r.hi) + '<br>' + plural(p.r.n, 'report'); });
    }
  };

  V.strategy = {
    html: function () {
      return '<div class="controls">' + seg('fade', [['false', 'Trade with the surprise'], ['true', 'Trade against it']], 'Direction') + seg('hold', [[1, '1 day'], [3, '3 days'], [5, '5 days']], 'Hold') +
        slider('threshold', 'Ignore surprises under', 0, 2.5, .25, FMT.threshold) + slider('ticks', 'Slippage per side', 0, 4, .5, FMT.ticks) + slider('commission', 'Commission per side', 0, 10, .5, FMT.commission) + '</div><p class="empty" id="say"></p><dl class="read" id="read"></dl>' +
        '<div class="sheet two"><div><h2>Profit and loss after costs</h2><p class="note">% of contract value, not compounded. Shaded: middle 90% of 1,000 random-direction runs. Dashed: their median.</p><div class="plot" id="eq"></div><h2 style="margin-top:8px">Drawdown</h2><div class="plot" id="dd"></div></div><div><h2>Results</h2><table class="facts"><tbody id="st"></tbody></table><div class="split"><h2>Sharpe of 1,000 random-direction runs</h2><div class="plot" id="hs"></div></div></div></div>' +
        '<div class="sheet two"><div><div style="display:flex;justify-content:space-between;align-items:center;gap:12px"><h2>Trades, by size of result</h2><button class="btn" id="dl">Download trades (CSV)</button></div><div class="scroll"><table><thead><tr><th>Entry</th><th>Side</th><th>Surprise</th><th>Entry price</th><th>Exit price</th><th>Net</th></tr></thead><tbody id="tr"></tbody></table></div></div><div><h2>Sharpe by slippage</h2><p class="note">Same commission at each level.</p><div class="plot" id="cs"></div></div></div>';
    },
    draw: function () {
      var d = ds(), o = opts(), bt = Engine.backtest(d, o);
      if (!bt || bt.trades.length < 2) return empty('No trades. Lower the filter or mark a longer period.', ['#eq', '#dd', '#st', '#hs', '#tr', '#cs']);
      $('#say').textContent = '';
      var s = bt.stats, rd = Engine.random(d, o, bt, 1000, 140), n = bt.pnl.length, day = function (i) { return d.day[bt.start + i]; };
      var eq = [], c = 0, pk = -1e9, dd = []; for (var i = 0; i < n; i++) { c += 100 * bt.pnl[i]; pk = Math.max(pk, c); eq.push(c); dd.push(c - pk); }
      var lo = Math.min.apply(0, eq), hi = Math.max.apply(0, eq); rd.band.forEach(function (b) { lo = Math.min(lo, b.lo); hi = Math.max(hi, b.hi); });
      var pad = (hi - lo) * .05, xt = yearTicks(day(0), day(n - 1), $('#eq').clientWidth), fx = { xt: xt, xf: function (v) { return year(v); }, noXminor: true, yf: function (v) { return num(v, 0) + '%'; } }, M = { l: 52, r: 12, t: 8, b: 24 };
      var q = frame($('#eq'), 330, M, [day(0), day(n - 1)], [lo - pad, hi + pad], fx), step = Math.max(1, Math.floor(n / 1400)), path = function (a, y) { var p = ''; for (var i = 0; i < a.length; i += step) p += (p ? 'L' : 'M') + q.x(day(i)).toFixed(1) + ' ' + y(a[i]).toFixed(1); return p + 'L' + q.x(day(a.length - 1)).toFixed(1) + ' ' + y(a[a.length - 1]).toFixed(1); };
      var g = '<path d="M' + rd.band.map(function (b) { return q.x(day(b.i)).toFixed(1) + ' ' + q.y(b.hi).toFixed(1); }).join('L') + 'L' + rd.band.slice().reverse().map(function (b) { return q.x(day(b.i)).toFixed(1) + ' ' + q.y(b.lo).toFixed(1); }).join('L') + 'Z" fill="' + C.band + '" fill-opacity=".75"/><path d="M' + rd.band.map(function (b) { return q.x(day(b.i)).toFixed(1) + ' ' + q.y(b.mid).toFixed(1); }).join('L') + '" fill="none" stroke="' + C.soft + '" stroke-dasharray="5 4"/>';
      g += L(M.l, q.y(0), q.w - M.r, q.y(0), C.ink) + '<path d="' + path(eq, q.y) + '" fill="none" stroke="' + C.ink + '" stroke-width="2.2" stroke-linejoin="round"/><g class="x"></g>';
      var svg = q.done(g, 'Cumulative profit and loss');
      var q2 = frame($('#dd'), 110, M, [day(0), day(n - 1)], [Math.min(-1, s.maxdd * 1.08), 0], Object.assign({}, fx, { ny: 3 })), dp = path(dd, q2.y);
      q2.done('<path d="' + dp + 'L' + q2.x(day(n - 1)).toFixed(1) + ' ' + q2.y(0) + 'L' + q2.x(day(0)).toFixed(1) + ' ' + q2.y(0) + 'Z" fill="' + C.build + '" fill-opacity=".2"/><path d="' + dp + '" fill="none" stroke="' + C.build + '" stroke-width="1.4"/>', 'Drawdown');
      svg.addEventListener('mousemove', function (ev) { var r = svg.getBoundingClientRect(), v = ((ev.clientX - r.left) * q.w / r.width - M.l) / (q.w - M.l - M.r), i = Math.round(v * (n - 1)); if (v < 0 || v > 1) return hideTip(); var t = day(0) + v * (day(n - 1) - day(0)), a = 0, b = n - 1; while (a < b) { var m = a + b >> 1; if (day(m) < t) a = m + 1; else b = m; } i = a; var bd = rd.band.reduce(function (p, x) { return Math.abs(x.i - i) < Math.abs(p.i - i) ? x : p; }); $('.x', svg).innerHTML = L(q.x(day(i)), M.t, q.x(day(i)), q.h - M.b, C.ink, 1) + '<circle cx="' + q.x(day(i)) + '" cy="' + q.y(eq[i]) + '" r="4.5" fill="' + C.mark + '" stroke="' + C.ink + '" stroke-width="1.5"/>'; showTip(ev, '<b>' + date(day(i)) + '</b><br>Strategy ' + pct(eq[i], 0) + '<br>Random 90% ' + pct(bd.lo, 0) + ' to ' + pct(bd.hi, 0) + '<br>Below its high ' + pct(dd[i], 0)); });
      svg.addEventListener('mouseleave', function () { $('.x', svg).innerHTML = ''; hideTip(); });
      $('#st').innerHTML = [['Trades', num(s.trades, 0)], ['Beats random runs', num(rd.beaten, 0) + '%'], ['Total', pct(s.total, 0)], ['Sharpe ratio', num(s.sharpe, 2)], ['Winning trades', num(s.hit, 0) + '%'], ['Deepest drop', pct(s.maxdd, 0)], ['Average trade, after costs', sgn(s.avgNet, 1) + ' bp'], ['Average cost, round trip', num(s.avgCost, 1) + ' bp'], ['Yearly volatility', num(s.vol, 0) + '%']].map(function (r) { return '<tr><td>' + r[0] + '</td><td>' + r[1] + '</td></tr>'; }).join('');
      // histogram
      var A = rd.sharpes, h0 = Math.min(A[0], s.sharpe) - .05, h1 = Math.max(A[A.length - 1], s.sharpe) + .05, nb = 32, cnt = []; for (i = 0; i < nb; i++) cnt.push(0); A.forEach(function (v) { cnt[Math.min(nb - 1, Math.floor((v - h0) / (h1 - h0) * nb))]++; });
      var el = $('#hs'), W = Math.max(260, el.clientWidth), mx = Math.max.apply(0, cnt), X = function (v) { return (v - h0) / (h1 - h0) * W; }; g = '';
      niceTicks(h0, h1, 5).forEach(function (v) { g += L(X(v), 22, X(v), 142, C.major) + T(Math.max(8, Math.min(W - 10, X(v))), 158, num(v, 1), 'middle'); });
      cnt.forEach(function (k, i) { var hh = k / mx * 108; g += '<rect x="' + (i * W / nb + .5).toFixed(1) + '" y="' + (142 - hh).toFixed(1) + '" width="' + (W / nb - 1).toFixed(1) + '" height="' + hh.toFixed(1) + '" fill="' + C.rule + '"/>'; });
      var sx = X(s.sharpe), right = sx > W / 2; g += L(0, 142, W, 142, C.ink) + L(sx, 18, sx, 142, C.ink, 6) + L(sx, 19, sx, 141, C.mark, 3) + T(sx + (right ? -6 : 6), 14, '' + num(s.sharpe, 2), right ? 'end' : 'start', 1);
      el.innerHTML = '<svg viewBox="0 0 ' + W + ' 164" height="164" role="img" aria-label="Distribution of random Sharpe ratios">' + g + '</svg><p class="note">Sharpe ratio</p>';
      // trades
      var tr = bt.trades.slice().sort(function (a, b) { return Math.abs(b.net) - Math.abs(a.net); });
      $('#tr').innerHTML = tr.slice(0, 60).map(function (t) { return '<tr class="go" tabindex="0" data-w="' + t.e.week + '"><td>' + date(d.day[t.pos]) + '</td><td>' + (t.dir > 0 ? 'Long' : 'Short') + '</td><td class="' + (t.z > 0 ? 'dn' : 'up') + '">' + sgn(t.z, 2) + '\u03c3</td><td>' + price(t.price) + '</td><td>' + price(t.exit) + '</td><td><b>' + pct(100 * t.net, 1) + '</b></td></tr>'; }).join('');
      goRows($('#tr'));
      $('#dl').onclick = function () { csv('trades_' + S.c + '.csv', [['entry', 'side', 'surprise_z', 'entry_price', 'exit_price', 'hold_days', 'gross_pct', 'cost_pct', 'net_pct']].concat(bt.trades.map(function (t) { return [iso(d.day[t.pos]), t.dir > 0 ? 'long' : 'short', t.z, t.price, t.exit, S.hold, (100 * t.gross).toFixed(4), (100 * t.cost).toFixed(4), (100 * t.net).toFixed(4)]; }))); };
      // cost curve
      var K = [0, 1, 2, 3, 4].map(function (k) { return [k, Engine.backtest(d, opts({ ticks: k })).stats.sharpe]; }), ks = K.map(function (k) { return k[1]; }), a = Math.min(0, Math.min.apply(0, ks)), b = Math.max(0, Math.max.apply(0, ks)), p2 = Math.max(.1, (b - a) * .15);
      q = frame($('#cs'), 230, { l: 40, r: 16, t: 8, b: 40 }, [0, 4], [a - p2, b + p2], { xt: [0, 1, 2, 3, 4], ny: 5, noXminor: true, yf: function (v) { return num(v, 1); } });
      q.done('<path d="M' + K.map(function (k) { return q.x(k[0]) + ' ' + q.y(k[1]); }).join('L') + '" fill="none" stroke="' + C.ink + '" stroke-width="2"/>' + K.map(function (k) { return '<circle cx="' + q.x(k[0]) + '" cy="' + q.y(k[1]) + '" r="5" fill="' + (k[0] === S.ticks ? C.mark : '#fff') + '" stroke="' + C.ink + '" stroke-width="2"/>'; }).join('') + T(q.x(2), q.h - 4, 'Ticks of slippage per side', 'middle'), 'Sharpe by slippage');
    }
  };
  function goRows(root) { $$('tr.go', root).forEach(function (r) { r.addEventListener('click', function () { openReport(+r.dataset.w); }); r.addEventListener('keydown', function (e) { if (e.key === 'Enter') openReport(+r.dataset.w); }); }); }

  V.search = {
    html: function () {
      return '<div class="controls">' +
        slider('split', 'Split the log at the start of', 2013, 2024, 1, FMT.split) + seg('fade', [['false', 'Trade with the surprise'], ['true', 'Trade against it']], 'Direction') + '</div><p class="empty" id="say"></p><dl class="read" id="read"></dl><p class="note" style="margin-bottom:8px">Yellow: positive. Grey: negative. Outlined: highest Sharpe before the split with 30 or more trades. Uses the whole log. Click a cell to open it in Strategy.</p>' +
        '<div class="sheet half"><div><h2 id="t1"></h2><div id="h1"></div></div><div><h2 id="t2"></h2><div id="h2"></div></div></div><div class="sheet"><div><h2>Sharpe before and after the split</h2><p class="note">One dot per setup.</p><div class="plot" id="sp"></div></div></div>';
    },
    draw: function () {
      var d = ds(), o = opts(), R = Engine.search(d, o, dayOf(S.split)), best = R.filter(function (r) { return r.train.trades >= 30; }).sort(function (a, b) { return b.train.sharpe - a.train.sharpe; })[0];
      var pos = function (k) { return R.filter(function (r) { return r[k].sharpe > 0; }).length; };
      read([['Best setup before ' + S.split, SIG[best.signal] + ', ' + (best.threshold ? 'over ' + best.threshold + '\u03c3' : 'all') + ', ' + plural(best.hold, 'day')], ['Its Sharpe before', num(best.train.sharpe, 2)], ['Its Sharpe from ' + S.split, num(best.test.sharpe, 2)], ['Positive before', pos('train') + ' of 60'], ['Positive from ' + S.split, pos('test') + ' of 60']]);
      $('#t1').textContent = 'Sharpe before ' + S.split; $('#t2').textContent = 'Sharpe from ' + S.split;
      [['train', '#h1'], ['test', '#h2']].forEach(function (z) {
        var h = '<table class="heat"><thead><tr><th>Expectation, hold</th>' + Engine.GRID.thresholds.map(function (t) { return '<th>' + (t ? 'over ' + t + '\u03c3' : 'all') + '</th>'; }).join('') + '</tr></thead><tbody>';
        Engine.GRID.signals.forEach(function (sg) { Engine.GRID.holds.forEach(function (hd) { h += '<tr><td>' + SIG[sg] + ', ' + hd + 'd</td>' + Engine.GRID.thresholds.map(function (th) { var i = R.findIndex(function (r) { return r.signal === sg && r.hold === hd && r.threshold === th; }), r = R[i], v = r[z[0]].sharpe, k = Math.min(1, Math.abs(v) / .7), bg = !isFinite(v) ? '#fff' : v > 0 ? 'rgba(255,217,26,' + (.3 + .7 * k).toFixed(2) + ')' : 'rgba(75,94,85,' + (.06 + .3 * k).toFixed(2) + ')'; return '<td><button data-i="' + i + '" class="' + (r === best ? 'best' : '') + '" style="background:' + bg + '">' + (isFinite(v) ? num(v, 2) : 'none') + '</button></td>'; }).join('') + '</tr>'; }); });
        var el = $(z[1]); el.innerHTML = h + '</tbody></table>';
        $$('button', el).forEach(function (b) { var r = R[+b.dataset.i]; b.addEventListener('mousemove', function (ev) { showTip(ev, cfg(r)); }); b.addEventListener('mouseleave', hideTip); b.addEventListener('click', function () { load(r); }); });
      });
      function cfg(r) { return '<b>' + SIG[r.signal] + '</b><br>' + (r.threshold ? 'Over ' + r.threshold + '\u03c3' : 'All surprises') + ', hold ' + plural(r.hold, 'day') + '<br>Before: ' + num(r.train.sharpe, 2) + ' on ' + plural(r.train.trades, 'trade') + '<br>After: ' + num(r.test.sharpe, 2) + ' on ' + plural(r.test.trades, 'trade'); }
      function load(r) { S.signal = r.signal; S.threshold = r.threshold; S.hold = r.hold; S.view = 'strategy'; hideTip(); render(true); }
      var A = R.filter(function (r) { return isFinite(r.train.sharpe) && isFinite(r.test.sharpe); }), m = Math.max.apply(0, A.map(function (r) { return Math.max(Math.abs(r.train.sharpe), Math.abs(r.test.sharpe)); })) * 1.1;
      var q = frame($('#sp'), 340, { l: 48, r: 14, t: 10, b: 40 }, [-m, m], [-m, m], { yf: function (v) { return num(v, 1); }, xf: function (v) { return num(v, 1); } });
      var s = L(q.x(0), q.m.t, q.x(0), q.h - q.m.b, C.ink) + T(q.x(-m), q.h - 4, 'Across: Sharpe before ' + S.split + '. Up: Sharpe from ' + S.split + '.');
      var P = A.map(function (r) { var p = { x: q.x(r.train.sharpe), y: q.y(r.test.sharpe), r: r }; s += '<circle cx="' + p.x.toFixed(1) + '" cy="' + p.y.toFixed(1) + '" r="' + (r === best ? 8 : 5) + '" fill="' + (r === best ? C.mark : C.ink) + '" fill-opacity="' + (r === best ? 1 : .6) + '" stroke="' + C.ink + '" stroke-width="' + (r === best ? 2.5 : 0) + '"/>'; return p; });
      nearest(q.done(s, 'Sharpe before and after the split for each setup'), P, function (p) { load(p.r); }, function (p) { return cfg(p.r); });
    }
  };

  var SRC = { eia_archive: 'Confirmed in EIA\u2019s report archive', eia_schedule: 'Confirmed in EIA\u2019s holiday schedule', rule_standard: 'Normal weekday, no holiday that week', rule_holiday: 'Estimated: holiday week' };
  V.report = {
    html: function () {
      return '<div class="controls"><button class="btn" id="pv">Earlier report</button><button class="btn" id="nx">Later report</button><label class="ctl"><span>Go to date</span><input type="date" id="jump" style="border:1px solid var(--rule);background:#fff;padding:4px 7px"></label></div><p class="empty" id="say"></p><dl class="read" id="read"></dl>' +
        '<div class="sheet two"><div><h2>Price around the release</h2><p class="note" id="pn"></p><div class="plot" id="pp"></div></div><div><h2>Change in stocks</h2><div class="plot" id="ex"></div><div class="split"><h2>Details</h2><table class="facts"><tbody id="ft"></tbody></table></div></div></div>' +
        '<div class="sheet half"><div><h2>Largest surprises in the marked period</h2><div class="scroll"><table><thead><tr><th>Release</th><th>Surprise</th><th>Release day</th><th>Next 5 days</th></tr></thead><tbody id="b1"></tbody></table></div></div><div><h2>Closest surprises to this one</h2><div class="scroll"><table><thead><tr><th>Release</th><th>Surprise</th><th>Release day</th><th>Next 5 days</th></tr></thead><tbody id="b2"></tbody></table></div></div></div>';
    },
    draw: function () {
      var d = ds(), e = cur(), E = d.events, i = E.indexOf(e), z = e.z[S.signal], ex = e.exp[S.signal], q0 = Engine.windowRet(d, e.pos, -1, 0); S.week = e.week;
      read([['Released', date(d.day[e.pos]) + ', ' + e.time + ' ET'], ['Week ending', date(e.week)], ['Change', stock(e.change)], ['Expected', stock(ex)], ['Surprise', sgn(z, 2) + '\u03c3'], ['Release day', q0.bad ? 'n/a' : pct(q0.r)]]);
      $('#pv').disabled = i === 0; $('#nx').disabled = i === E.length - 1; $('#pv').onclick = function () { go(E[i - 1]); }; $('#nx').onclick = function () { go(E[i + 1]); };
      function go(x) { S.week = x.week; draw(); placeBrush(); save(); }
      var j = $('#jump'); j.min = iso(bounds()[0]); j.max = iso(bounds()[1]); j.value = iso(d.day[e.pos]); j.onchange = function () { if (!j.value) return; var t = Date.parse(j.value) / MS, b = E.reduce(function (p, x) { return Math.abs(d.day[x.pos] - t) < Math.abs(d.day[p.pos] - t) ? x : p; }); go(b); };
      // price path
      var a = Math.max(0, e.pos - 10), b = Math.min(d.close.length - 1, e.pos + 10), v = d.close.slice(a, b + 1), lo = Math.min.apply(0, v), hi = Math.max.apply(0, v), pd = (hi - lo) * .12 || 1, tk = []; for (var k = a; k <= b; k += 5) tk.push(k - e.pos);
      var q = frame($('#pp'), 340, { l: 58, r: 14, t: 24, b: 40 }, [-10.5, 10.5], [lo - pd, hi + pd], { xt: [-10, -5, 0, 5, 10], noXminor: true, xf: function (v) { return v ? sgn(v, 0) : 'Release'; }, yf: function (x) { return (x < 0 ? '\u2212$' : '$') + Math.abs(x).toFixed(hi - lo < 1 ? 2 : hi - lo < 8 ? 1 : 0); } });
      var top = q.m.t, bot = q.h - q.m.b, s = '<rect x="' + q.x(-1) + '" y="' + top + '" width="' + (q.x(0) - q.x(-1)) + '" height="' + (bot - top) + '" fill="' + C.mark + '" fill-opacity=".5"/>' + T((q.x(-1) + q.x(0)) / 2, top - 7, 'report out', 'middle', 1), roll = false;
      for (k = a; k <= b; k++) if (d.isRoll[k]) { roll = true; s += '<rect x="' + q.x(k - e.pos - .5) + '" y="' + top + '" width="' + (q.x(1) - q.x(0)) + '" height="' + (bot - top) + '" fill="' + C.soft + '" fill-opacity=".16"/>'; }
      s += '<path d="M' + v.map(function (p, n) { return q.x(a + n - e.pos).toFixed(1) + ' ' + q.y(p).toFixed(1); }).join('L') + '" fill="none" stroke="' + C.ink + '" stroke-width="2.2"/>';
      var P = v.map(function (p, n) { var o = { x: q.x(a + n - e.pos), y: q.y(p), i: a + n }; s += '<circle cx="' + o.x.toFixed(1) + '" cy="' + o.y.toFixed(1) + '" r="' + (a + n === e.pos ? 6 : 3.5) + '" fill="' + (a + n === e.pos ? (z > 0 ? C.build : C.draw) : C.ink) + '"/>'; return o; }); s += T(q.x(0), q.h - 4, 'Trading sessions from the release', 'middle');
      nearest(q.done(s, 'Price path around the release'), P, function () { }, function (p) { return '<b>' + date(d.day[p.i]) + '</b><br>Close ' + price(d.close[p.i]) + (p.i ? '<br>Day ' + pct(100 * (d.close[p.i] / d.close[p.i - 1] - 1)) : ''); });
      $('#pn').textContent = 'Daily closes of the front contract.' + (roll ? ' Grey: contract roll days.' : '');
      // expectations
      var B = [['Forecast', e.exp[S.signal[0] + 'f'], C.rule], ['5-year average', e.exp.rs, C.rule], ['Actual', e.change, z > 0 ? C.build : C.draw]], el = $('#ex'), W = Math.max(260, el.clientWidth), mx = Math.max.apply(0, B.map(function (r) { return Math.abs(r[1]); })) || 1, mn = Math.min(0, Math.min.apply(0, B.map(function (r) { return r[1]; }))), Mx = Math.max(0, Math.max.apply(0, B.map(function (r) { return r[1]; }))), x0 = 98, room = W - x0 - (mn < 0 && Mx > 0 ? 190 : 95), sc = room / ((Mx - mn) || 1), zx = x0 + (mn < 0 ? 95 - (Mx > 0 ? 0 : 0) : 0) - mn * sc; s = '';
      B.forEach(function (r, n) { var y = 4 + n * 30, w = Math.abs(r[1]) * sc, x = r[1] < 0 ? zx - w : zx; s += T(0, y + 16, r[0], 'start', n === 2) + '<rect x="' + x.toFixed(1) + '" y="' + (y + 2) + '" width="' + Math.max(1, w).toFixed(1) + '" height="20" fill="' + r[2] + '"/>' + T(r[1] < 0 ? x - 5 : x + w + 5, y + 17, stock(r[1]), r[1] < 0 ? 'end' : 'start', 1); });
      el.innerHTML = '<svg viewBox="0 0 ' + W + ' 96" height="96" role="img" aria-label="Expected and actual change">' + s + L(zx, 0, zx, 94, C.ink) + '</svg>';
      function ret(w) { var x = Engine.WINDOWS[w], r = Engine.windowRet(d, e.pos, x[0], x[1]); return !r ? 'Not yet available' : r.bad ? 'Price went negative' : pct(r.r) + (r.roll ? ', crosses a roll' : ''); }
      $('#ft').innerHTML = [['Total stocks', S.c === 'crude' ? num(e.level / 1000, 1) + ' million bbl' : num(e.level, 0) + ' Bcf']].concat(WIN.map(function (w) { return [w[1], ret(w[0])]; }), [['Release date', SRC[e.source] || e.source]]).map(function (r) { return '<tr><td>' + r[0] + '</td><td style="white-space:normal">' + r[1] + '</td></tr>'; }).join('');
      // tables
      var sel = Engine.select(d, opts()).filter(function (x) { return x.z[S.signal] != null; });
      function rows(list) { return list.map(function (x) { var r = Engine.windowRet(d, x.pos, -1, 0), f = Engine.windowRet(d, x.pos, 0, 5), zz = x.z[S.signal], c = function (r) { return !r || r.bad ? 'n/a' : r.roll ? 'roll' : pct(r.r, 1); }; return '<tr class="go" tabindex="0" data-w="' + x.week + '"><td>' + date(d.day[x.pos]) + '</td><td class="' + (zz > 0 ? 'dn' : 'up') + '">' + sgn(zz, 2) + '\u03c3</td><td>' + c(r) + '</td><td>' + c(f) + '</td></tr>'; }).join(''); }
      $('#b1').innerHTML = rows(sel.slice().sort(function (p, q) { return Math.abs(q.z[S.signal]) - Math.abs(p.z[S.signal]); }).slice(0, 25));
      var like = sel.filter(function (x) { return x !== e; }).sort(function (p, q) { return Math.abs(p.z[S.signal] - z) - Math.abs(q.z[S.signal] - z); }).slice(0, 25);
      $('#b2').innerHTML = rows(like);
      goRows($('#b1')); goRows($('#b2'));
    }
  };

  V.data = {
    html: function () {
      return '<div class="controls"><button class="btn" id="dlall">Download reports (CSV)</button></div><div class="sheet"><div><h2>Reports in the marked period</h2><div class="scroll tall"><table><thead><tr><th>Release</th><th>Week ending</th><th>Stocks</th><th>Change</th><th>Forecast</th><th>5-year average</th><th>Surprise</th><th>Close</th><th>Day before</th><th>Release day</th><th>Next day</th><th>Next 3 days</th><th>Next 5 days</th><th>Date source</th></tr></thead><tbody id="all"></tbody></table></div></div></div>' +
        '<p class="note" style="margin-top:10px">Sources: <a href="https://www.eia.gov/opendata/">EIA Open Data</a>, <a href="https://ir.eia.gov/ngs/archngshistory.xls">EIA gas history</a>, <a href="https://www.eia.gov/petroleum/supply/weekly/archive/">EIA report archive</a>, Yahoo Finance front-month futures. \u201cRoll\u201d: window crosses a contract roll. Prices to ' + date(ds().day[ds().day.length - 1]) + '.</p>';
    },
    draw: function () {
      var D = ds(), g = S.signal[0], cell = function (e, w) { var x = Engine.WINDOWS[w], q = Engine.windowRet(D, e.pos, x[0], x[1]); return '<td>' + (!q || q.bad ? 'n/a' : q.roll ? 'roll' : pct(q.r)) + '</td>'; }, u = function (v) { return S.c === 'crude' ? sgn(v / 1000, 1) : sgn(v, 0); };
      $('#all').innerHTML = Engine.select(D, opts()).reverse().map(function (e) { var z = e.z[S.signal]; return '<tr class="go" tabindex="0" data-w="' + e.week + '"><td>' + date(D.day[e.pos]) + '</td><td>' + date(e.week) + '</td><td>' + (S.c === 'crude' ? num(e.level / 1000, 1) : num(e.level, 0)) + '</td><td>' + u(e.change) + '</td><td>' + u(e.exp[g + 'f']) + '</td><td>' + u(e.exp.rs) + '</td><td class="' + (z > 0 ? 'dn' : 'up') + '">' + sgn(z, 2) + '\u03c3</td><td>' + price(D.close[e.pos]) + '</td>' + ['before', 'release', 'd1', 'd3', 'd5'].map(function (w) { return cell(e, w); }).join('') + '<td>' + ({ eia_archive: 'Archive', eia_schedule: 'Schedule', rule_standard: 'Standard', rule_holiday: 'Estimated' }[e.source]) + '</td></tr>'; }).join('');
      goRows($('#all'));
      $('#dlall').onclick = function () { var d = ds(), r = function (e, w) { var x = Engine.WINDOWS[w], q = Engine.windowRet(d, e.pos, x[0], x[1]); return q && !q.bad ? q.r.toFixed(4) : ''; }, roll = function (e, w) { var x = Engine.WINDOWS[w], q = Engine.windowRet(d, e.pos, x[0], x[1]); return q ? +q.roll : ''; };
        csv('reports_' + S.c + '.csv', [['week_ending', 'release_day', 'date_source', 'stocks', 'change', 'expected_seasonal', 'expected_forecast', 'z_seasonal', 'z_forecast', 'close', 'ret_day_before', 'ret_release', 'ret_next1', 'ret_next3', 'ret_next5', 'release_crosses_roll', 'next5_crosses_roll']].concat(d.events.map(function (e) { return [iso(e.week), iso(d.day[e.pos]), e.source, e.level, e.change, e.exp.rs, e.exp.rf, e.z.rs, e.z.rf, d.close[e.pos], r(e, 'before'), r(e, 'release'), r(e, 'd1'), r(e, 'd3'), r(e, 'd5'), roll(e, 'release'), roll(e, 'd5')]; }))); };
    }
  };

  // ---------- shell ----------
  var st; function save() { clearTimeout(st); st = setTimeout(function () { try { history.replaceState(null, '', '#' + encodeURIComponent(JSON.stringify(S))); } catch (e) { } }, 250); }
  try { var h = JSON.parse(decodeURIComponent(location.hash.slice(1))); Object.keys(S).forEach(function (k) { if (k in h && (S[k] === null || typeof h[k] === typeof S[k])) S[k] = h[k]; }); if (!DATA[S.c] || !V[S.view] || !SIG[S.signal] || !Engine.WINDOWS[S.window]) throw 0; } catch (e) { if (!V[S.view]) S.view = 'reaction'; if (!DATA[S.c]) S.c = 'crude'; if (!SIG[S.signal]) S.signal = 'rf'; if (!Engine.WINDOWS[S.window]) S.window = 'release'; }
  function draw() { V[S.view].draw(); }
  function render(scrollTop) {
    hideTip(); var v = $('#view'), y = v.scrollTop;
    $$('#commodity button').forEach(function (b) { b.setAttribute('aria-pressed', b.dataset.v === S.c); }); $('#signal').value = S.signal; $('#inferred').checked = S.dropInferred;
    $$('.tabs button').forEach(function (b) { var on = b.dataset.v === S.view; b.setAttribute('aria-selected', on); b.tabIndex = on ? 0 : -1; }); v.setAttribute('aria-labelledby', 'tab-' + S.view);
    v.innerHTML = V[S.view].html(); wire(v); drawLog(); draw(); v.scrollTop = scrollTop ? 0 : y; save();
  }
  $('#commodity').addEventListener('click', function (e) { var b = e.target.closest('button'); if (b && b.dataset.v !== S.c) { var w = ds().day[cur().pos]; S.c = b.dataset.v; S.week = ds().events.reduce(function (p, x) { return Math.abs(ds().day[x.pos] - w) < Math.abs(ds().day[p.pos] - w) ? x : p; }).week; render(); } });
  $('#signal').addEventListener('change', function () { S.signal = this.value; render(); });
  $('#inferred').addEventListener('change', function () { S.dropInferred = this.checked; render(); });
  $('#resetRange').addEventListener('click', function () { S.lo = S.hi = null; placeBrush(); draw(); save(); });
  var tabs = $('.tabs'); tabs.addEventListener('click', function (e) { var b = e.target.closest('button'); if (b) { S.view = b.dataset.v; render(true); } });
  tabs.addEventListener('keydown', function (e) { var k = { ArrowRight: 1, ArrowLeft: -1 }[e.key]; if (!k) return; var a = $$('button', tabs), i = (a.findIndex(function (b) { return b.dataset.v === S.view; }) + k + a.length) % a.length; S.view = a[i].dataset.v; render(true); a[i].focus(); });
  var rt; addEventListener('resize', function () { clearTimeout(rt); rt = setTimeout(function () { render(); }, 120); });
  render();
  new ResizeObserver(function () { drawLog(); }).observe(body);
})();
