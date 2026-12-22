# Do EIA weekly inventory surprises move energy futures?

**Short answer:** yes for crude, at least before 2020. A bigger-than-expected build pushes WTI down on
release day, with the expected sign and a robust t-stat. For natural gas the reaction is weak once you
only have free expectation proxies. **I found nothing tradable from daily closes.** There is no
significant drift after the release close, trading every surprise loses money after costs at each holding
period, and the best in-sample configuration fails out of sample.

The numbers: before 2020, a one-standard-deviation surprise build moved WTI by about -0.45% on release
day (t about -4.5). Since 2020 the estimate is much smaller and not significant.

![the interactive app](figures/app.png)

## Interactive app
Download **`Inventory_Surprise_Log.html`** and double-click it (GitHub shows only its source code). It is one file with the data and the
calculation engine inside: no server, internet connection or API key. Mark any period on the log at the
left and every regression, backtest and 1,000-draw random band is recomputed for it. Views: reaction,
strategy, 60-setup search with a movable train/test split, single reports, and data. The app shows charts, tables and numbers only; the interpretation is in this file. The engine is
a JavaScript port of `src/`; `tests/test_app_parity.py` checks it against 120 regressions, 240 backtest
results and the cost grid in `results/`. Rebuild with `python build_app.py`.

---

## 1. Question
1. Do release-day returns of front-month WTI (CL) and Henry Hub (NG) futures respond to the
   *unexpected* part of the weekly EIA inventory change?
2. Is the sign right? A bigger build than expected should be bearish.
3. Is any of the response tradable by someone who only sees daily closes, after costs?

## 2. Data (all free)

| Item | Source | Coverage | Notes |
|---|---|---|---|
| Crude stocks ex-SPR (WCESTUS1) | EIA API v2, or EIA's keyless `.xls` of the same series | 1982– | Used from 1982 so the 5-year norms exist by 2010 |
| Lower-48 working gas (NW2_EPG0_SWO_R48_BCF) | EIA API v2 / `.xls` | 2010– | Current five-region methodology |
| Gas storage, legacy three-region | EIA `archngshistory.xls` | 1993–2015 | Supplies pre-2010 **weekly changes** only. Over 305 overlapping weeks it matches the new series with correlation 0.9999 and a mean absolute gap of 0.85 Bcf |
| Front-month futures | **yfinance `CL=F`, `NG=F`** | 2010– | Primary source, see below |
| NYMEX contract-1 settles (RCLC1, RNGC1) | EIA | to **2024-04-05** | EIA stopped republishing NYMEX prices, so it can't cover 2024–26. Used as a cross-check |
| Actual WPSR release dates | EIA WPSR archive index | 2011-08– | 797 crude reports with confirmed dates |
| WNGSR holiday schedule | ir.eia.gov/ngs/schedule.html | 2025–27 | 8 confirmed gas holiday dates |

**Why yfinance as the primary price source:** EIA's futures series stops in April 2024, so it can't
cover the whole sample. Over the 2010–2024 overlap, yfinance daily returns correlate **0.99995** with
EIA's contract-1 settles, and only 0.03% of days differ by more than 0.5% in level. That is also
evidence that Yahoo rolls at contract expiry, the same way EIA's contract-1 series does. Re-running
the event study on EIA prices gives the same answer (see robustness).

**API key:** get a free key at https://www.eia.gov/opendata/register.php and put
`EIA_API_KEY=...` in a `.env` file at the repo root (see `.env.example`). The code reads it from
there; it is never hard-coded, logged or written to the cache. `.env` is in `.gitignore`.
With a key, `src/data.py` calls **EIA API v2** through the `/v2/seriesid/` route (paginated, 5,000
rows per page). Without one, it falls back to EIA's keyless spreadsheets of the same series. Each
cached file in `data/raw/` has a `.meta.json` saying which path produced it.

*The results in this repo were rebuilt through API v2.* Checked against the spreadsheet pulls:
- **Inventories:** identical, every week and every value.
- **Futures prices:** identical on every shared date. The API also includes some exchange holidays
  (for example 2019-12-25) carrying a price. These are dropped so they can't act as fake trading days.

Not everything comes from the EIA API:
- **Futures prices** come from yfinance, because EIA's futures series ends in April 2024.
- **Crude release dates** are scraped from the EIA WPSR archive web page.
- **Pre-2010 gas history** comes from EIA's legacy spreadsheet.

None of these are available through the API.

### Continuous-contract roll problem
`CL=F` / `NG=F` are *not* back-adjusted. On the day after expiry they jump from the expiring contract
to the next one, so a close-to-close return across that day mixes two different instruments and is
not a return anyone earned. The code computes every contract's last trading day from the CME rules:
- CL: 3 business days before the 25th of the prior month, or 4 if the 25th is not a business day.
- NG: 3 business days before the 1st of the delivery month.

Tests check the rule against known expiries: CL May-2020 on 2020-04-21, CL Feb-2020, and NG Dec-2025.
The expiry day and the next trading day are marked as roll-risk days. Any return window containing
one is excluded. That removes about 11–12% of release-day windows. Keeping them weakens the crude
estimate (t from -3.8 to -2.5) and wipes out gas, which shows why the filter matters. Windows that
touch a non-positive price (WTI on 20 Apr 2020) are also excluded.

### Release-date table
Normal schedule: crude on Wednesday at 10:30 ET for the week ending the previous Friday, gas on
Thursday at 10:30 ET. Holidays move these. `build_release_table` gives every report a `date_source`:

| date_source | meaning | crude | gas |
|---|---|---:|---:|
| `eia_archive` | real date from EIA's archive | 795 | 0 |
| `eia_schedule` | real date from EIA's published holiday schedule | 0 | 8 |
| `rule_standard` | no holiday that week, standard day applies | 72 | 723 |
| `rule_holiday` | holiday week, shift is our guess → **`inferred = True`** | 10 | 148 |

EIA twice held a report back and published two at once: crude on 2022-06-29 and 2023-11-15, gas on
[2023-11-16](https://www.eia.gov/pressroom/releases/press545.php). One day's return cannot be split
between two reports, so those weeks (`eia_combined`, 4 crude and 2 gas) are left out, giving 877 crude
and 879 gas events. For gas this relies on EIA's notices, since there is no archive of release dates.
The crude archive also lists two re-issues (2022-06-17, 2023-11-03); the first date is the one used.

**How far to trust the rule:** across the 797 crude weeks where the true date is known, the rule
matches **99.9%** of normal weeks (678 of 679). It
matches **98.3%** of holiday weeks. Caveat: the holiday rules (for example, "Christmas on a Tue/Wed
pushes the WPSR to Friday") were *calibrated* on this same archive, so the holiday-week figure is
in-sample. That is the reason holiday-rule weeks stay flagged as inferred and every regression is shown
with and without them. Release dates that fall on non-trading days map to the next session.

## 3. Method

### Surprise definition (no lookahead anywhere)
Analyst consensus surveys aren't free, so two transparent proxies stand in for them:

1. **Seasonal:** the average change in the same calendar week over the previous 5 years, matched
   by date ±3 days to avoid week-53 drift. Only earlier years are used.
2. **Forecast:** OLS `change_t = a + b·seasonal_t + c·change_{t-1}`, refit before *every* report on
   the previous 156 weeks (rolling) or all prior weeks (expanding). `change_{t-1}` was published a week
   before report t.

`surprise = actual − expected`, then `z = surprise / std(previous 104 surprises)`. The `.shift(1)`
means week t's own surprise never enters its own scale. The z-score is not demeaned: the surprise is
already actual minus expected, and subtracting a rolling mean would be a second, ad-hoc expectation.
A positive z means a bigger build (or smaller draw) than expected, so the expected slope is
**negative**.

**No-lookahead is tested, not just asserted.** `tests/test_no_lookahead.py` replaces all data from
week t onward with absurd values and checks that every expectation and z-score up to t is unchanged.
As a sanity check, deliberately removing the `.shift(1)` makes those tests fail.

**How good are the proxies?** (2010–2026)

| | RMSE | R² vs actual change |
|---|---:|---:|
| crude, seasonal | 4.95 mn bbl | 0.02 |
| crude, forecast | 4.70 mn bbl | 0.11 |
| gas, seasonal | 44 Bcf | 0.80 |
| gas, forecast | 42 Bcf | 0.82 |

Real gas analysts model the weather and these proxies do not. Our gas
"surprise" is therefore mostly *expected* by the market. This is classic **errors-in-variables**: it
biases the slope toward zero, so our coefficients are best read as **lower bounds**.

### Returns and regressions
- Release-day return: `close(release day) / close(prior day) − 1`, in %. The release (10:30 ET, or noon
  on some holiday gas weeks) comes before NYMEX settlement (14:30 ET).
- Regression: `r = a + b·z + e`, OLS with **Newey-West (HAC) standard errors, 4 lags**. The events are
  weekly and don't overlap. HAC guards against volatility clustering and mild serial correlation.
  Four lags is about a month of events, close to the usual `4(n/100)^{2/9}` rule.
- **Placebo:** the same regression on the return of the day *before* the release. It should be ~0.
- **Drift:** `close(release + h) / close(release) − 1` for h = 1, 3, 5. This is the only part a
  daily-close trader can capture.

### Backtest
- **Signal:** at the release-day close, go short if z > 0 and long if z < 0, only when |z| ≥ threshold.
  Hold h days. Trades whose holding window crosses a roll are skipped.
- **Sizing:** one contract's notional per trade, with fixed contracts during the trade. P&L is a
  fraction of entry notional. Equity is **additive**, not compounded, because each trade risks the
  same size and compounding would flatter results.
- **Costs** (`CostModel`): per side, `slippage_ticks × tick + commission / multiplier`, divided by the
  entry price. Default: 1 tick + $2.50 per side. CL tick = $0.01 × 1,000 bbl; NG tick = $0.001 ×
  10,000 MMBtu (both $10 per tick). Round trip that is about 3.9 bp for CL and 8.2 bp for NG.
- **Sharpe:** daily P&L mean / std × √252, counting flat days as zero (account Sharpe).
- **Random baseline:** the same entry dates, holding periods and costs, but each direction is a coin
  flip, over 1,000 draws. Its median Sharpe is slightly negative because it still pays costs.

## 4. Results

### 4.1 Event study: release-day % return per 1-sd surprise (Newey-West t)

| commodity | expectation | period | n | slope | t | R² | slope excl. inferred dates (t) |
|---|---|---|---:|---:|---:|---:|---|
| crude | seasonal | full | 782 | -0.27 | -3.0 | 0.012 | -0.27 (-3.0) |
| crude | seasonal | pre-2020 | 464 | **-0.45** | **-4.2** | 0.046 | -0.45 (-4.2) |
| crude | seasonal | 2020+ | 318 | -0.02 | -0.2 | 0.000 | -0.02 (-0.2) |
| crude | forecast | full | 782 | -0.33 | -3.8 | 0.018 | -0.33 (-3.8) |
| crude | forecast | pre-2020 | 464 | **-0.49** | **-4.6** | 0.055 | -0.49 (-4.6) |
| crude | forecast | 2020+ | 318 | -0.11 | -0.8 | 0.001 | -0.11 (-0.8) |
| gas | seasonal | full | 770 | -0.11 | -1.0 | 0.001 | -0.16 (-1.2) |
| gas | seasonal | pre-2020 | 456 | -0.07 | -0.5 | 0.001 | -0.16 (-1.0) |
| gas | seasonal | 2020+ | 314 | -0.18 | -0.8 | 0.002 | -0.17 (-0.7) |
| gas | forecast | full | 770 | -0.19 | -1.6 | 0.004 | -0.28 (-2.1) |
| gas | forecast | pre-2020 | 456 | -0.17 | -1.2 | 0.004 | -0.31 (-2.1) |
| gas | forecast | 2020+ | 314 | -0.22 | -1.1 | 0.003 | -0.22 (-0.9) |

![scatter](figures/scatter_surprise_vs_return.png)
![coefficient by period](figures/coefficient_by_period.png)

**Expected-sign check:** all 12 slopes are negative, so the data agree with "bigger build → lower
price." The bucket table (`results/sign_buckets.csv`) tells the same story without a linear model.
Crude averages **+0.77%** on release day after big surprise draws (z < -1, forecast model) and **-0.42%**
after big surprise builds (z > 1). Gas shows the pattern only at the bearish end: **-0.87%** after big builds.

**Robustness of the crude result** (full sample, slope (t)):

| variant | seasonal | forecast |
|---|---|---|
| baseline (yfinance, rolling windows, roll days dropped) | -0.27 (-3.0) | -0.33 (-3.8) |
| EIA contract-1 settles, 2010–2024/04 | -0.25 (-2.5) | -0.32 (-3.3) |
| expanding instead of rolling windows | -0.22 (-2.5) | -0.20 (-2.2) |
| roll-day windows kept (contaminated) | -0.19 (-1.4) | -0.27 (-2.5) |

**R² is tiny (1–5%).** Even where the effect is "real", inventories explain a sliver of release-day
variance. Most of the move comes from other things: OPEC headlines, macro news, and other lines in
the same report (gasoline, distillates, Cushing, refinery runs). The American Petroleum Institute
(API) survey on Tuesday evening also matters: it falls *inside* our prior-close → release-close window
and front-runs part of the EIA number.

### 4.2 Placebo and drift
| | crude (forecast) | gas (forecast) |
|---|---|---|
| placebo: day before release | -0.12 (t -1.3) | **-0.29 (t -1.9)**; seasonal -0.36 (t -2.5) |
| drift, +1 day | +0.15 (t 1.4) | +0.10 (t 0.9) |
| drift, +3 days | +0.21 (t 1.2) | +0.23 (t 0.9) |
| drift, +5 days | +0.26 (t 1.1) | +0.08 (t 0.2) |

- **The gas placebo is significant, and it is not a lookahead bug.** The lookahead tests pass and
  the placebo window ends before the release. The likely explanation: cold or hot weather pushes
  prices *during the week* and also drives the storage number. Our proxy ignores weather, so part of
  our "surprise" was already priced before the release. This is the strongest evidence that the gas
  proxy is poor, and why the gas results say little about how gas reacts to *true* surprises.
- **Drift is zero or slightly *reverses*.** Full-sample post-release slopes are positive, the
  opposite of momentum (only the gas seasonal 5-day slope is slightly negative, -0.06), and none is significant over the full sample. The crude 2020+ subsample shows a borderline
  reversal (5-day t ≈ 1.7–2.1). That is one sub-period out of many, so I don't treat it as a finding.

### 4.3 Backtest after costs (forecast model, all signals, 1 tick + $2.50 per side)

| commodity | hold | period | trades | total return (% of notional) | Sharpe | hit rate | max DD | beats % of random |
|---|---:|---|---:|---:|---:|---:|---:|---:|
| crude | 1 | full | 820 | -140 | -0.42 | 48.2% | -175 | 8% |
| crude | 3 | full | 733 | -127 | -0.25 | 48.8% | -156 | 21% |
| crude | 5 | full | 642 | -147 | -0.24 | 51.2% | -228 | 22% |
| crude | 1 | full excl. Mar–May 2020 | 807 | -57 | -0.22 | 48.3% | -91 | 32% |
| gas | 1 | full | 821 | -199 | -0.52 | 46.2% | -214 | 9% |
| gas | 3 | full | 728 | -180 | -0.27 | 49.5% | -246 | 22% |
| gas | 5 | full | 638 | -72 | -0.09 | 50.0% | -238 | 48% |

The seasonal model, train/test splits and every horizon are in `results/backtest_baseline.csv`.
"Total return" is the sum of per-trade returns on one contract's notional, not compounded. Trades
in the March–May 2020 crash account for about 84 of the -140 points, and four short trades entered
at $14–20 lost about 94 points between them. The table therefore also shows the full sample without
that window. The strategy loses money
either way.

![equity vs random](figures/equity_vs_random.png)

**Cost sensitivity** (forecast model, 1-day hold, $2.50 commission per side; full grid in `results/cost_sensitivity.csv`):

| slippage per side | CL cost per round trip | CL total / Sharpe | NG cost per round trip | NG total / Sharpe |
|---:|---:|---|---:|---|
| 0 ticks | 0.8 bp | -115% / -0.35 | 1.6 bp | -146% / -0.38 |
| 1 tick | 3.9 bp | -140% / -0.42 | 8.2 bp | -199% / -0.52 |
| 2 ticks | 6.9 bp | -166% / -0.50 | 14.8 bp | -253% / -0.65 |
| 3 ticks | 10.0 bp | -191% / -0.57 | 21.3 bp | -307% / -0.79 |

**Even at zero cost the strategy loses money.** The problem is not costs, it's the lack of any edge
after the close. Costs only make it worse, and they hurt NG roughly twice as much as CL because
NG's tick is larger relative to its price.

### 4.4 Robustness: thresholds, windows and out of sample
The grid covers 2 window types (rolling or expanding) × 2 models × 5 z-thresholds (0, 0.5, 1, 1.5, 2) ×
3 holding periods = **60 configurations per commodity**, each run on train (≤2019) and on test (2020+).

| | share of configs with Sharpe > 0, train ≤2019 | share with Sharpe > 0, test 2020+ | best test Sharpe |
|---|---:|---:|---:|
| crude, rolling | 67% | **0%** | -0.18 |
| crude, expanding | 60% | **0%** | -0.08 |
| gas, rolling | 30% | 13% | 0.18 |
| gas, expanding | 43% | 17% | 0.18 |

Trading only big surprises does not help out of sample. For example, crude forecast with a 1-day hold:
the |z| ≥ 1.5 filter gives Sharpe +0.37 on 74 train trades and **-0.60** on 43 test trades.

**Out-of-sample protocol:** pick the single best train-period configuration (minimum 30 trades), then
evaluate only that one on 2020+.

| commodity | chosen config | train Sharpe (trades) | **test Sharpe (trades)** | test total |
|---|---|---|---|---:|
| crude | rolling, seasonal, \|z\| ≥ 1.5, hold 3 | +0.59 (56) | **-0.31 (37)** | -45% |
| gas | rolling, seasonal, \|z\| ≥ 1.0, hold 5 | +0.53 (85) | **-0.31 (57)** | -76% |

The in-sample winners are what you'd expect from luck after searching about 50 configurations, and
both lose money out of sample.

## 5. Limitations (and how each one cuts)
- **No consensus data.** The proxies are much worse than a real survey, especially for gas because
  they have no weather input. This attenuates the release-day slopes toward zero, so the true reaction
  is probably larger than what we measure. It does *not* explain the lack of drift: drift is measured
  after the market has already seen the real number.
- **Daily, not intraday.** The 10:30 reaction is complete within minutes. Daily data can show that
  the reaction exists, but cannot test whether the first seconds or minutes after 10:30 can be
  traded, which is where any real edge would sit (and where HFT competition is fiercest). The
  prior-close → release-close window also includes the API survey (Tuesday 16:30 ET) and any news
  from that day.
- **Only the headline number.** The WPSR also reports Cushing stocks, gasoline, distillates, refinery
  utilisation, imports and exports. Traders react to the combination, and we use one line.
- **Roll effects.** The continuous contract's roll jumps are handled by dropping windows that cross
  an expiry, which loses about 11% of events. The expiry rule approximates the CME calendar using NYSE
  holidays. Skipping roll-window trades slightly *favours* the backtest, since a real trader would pay
  to roll.
- **Data vintages.** We use EIA's current values, not first-release values. Crude weekly stocks are
  essentially never revised. Gas storage is occasionally revised or reclassified.
- **Inferred release dates.** These cover 10 crude and 148 gas weeks. Dropping them barely changes
  crude and makes gas slightly *stronger*, which hints that some gas holiday dates are mis-aligned.
- **Front-month only.** The front month is the most liquid contract but also the noisiest around
  expiry. The second month would avoid most roll issues; this repo does not test it.
- **Multiple testing.** This repo reports many regressions. A t of about -4.5 for crude before 2020
  survives any reasonable correction. A t of about 2 in a single sub-sample does not.

## 6. Repo layout
```
src/data.py          EIA/yfinance download + cache, gas legacy splice, release-date table, roll calendar
src/surprises.py     seasonal + rolling-forecast expectations, z-scores (strictly past information)
src/event_study.py   release-day/placebo/drift returns, contamination flags, Newey-West regressions
src/backtest.py      cost model, trades, daily mark-to-market, random baseline, cost sensitivity
run_analysis.py      runs everything -> results/*.csv, figures/*.png
app/                 interactive app source; build_app.py packs it into Inventory_Surprise_Log.html
notebooks/report.ipynb  narrated walk-through of the results (executed, outputs saved)
tests/               no-lookahead, release dates & alignment, return calcs, cost model, app parity (42 tests)
data/raw/            cached raw pulls (delete or use --refresh to re-download)
```

## 7. Reproduce
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env    # then paste your EIA key into .env
pytest -q               # 42 tests
python run_analysis.py --refresh   # re-download everything (EIA API v2 + yfinance), ~3 min
python run_analysis.py             # later runs reuse data/raw/ and work offline
python build_app.py                # rebuild the interactive app
jupyter nbconvert --to notebook --execute --inplace notebooks/report.ipynb
```
