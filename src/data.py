"""
data.py: downloading, caching and aligning every input the study needs.

Four kinds of data come from here:

1. Weekly inventories (EIA)
   - Crude: U.S. commercial crude stocks excluding SPR, series WCESTUS1 (thousand bbl),
     published in the Weekly Petroleum Status Report (WPSR).
   - Gas: Lower-48 working gas in underground storage, series NW2_EPG0_SWO_R48_BCF (Bcf),
     published in the Weekly Natural Gas Storage Report (WNGSR). EIA starts this series in
     2010 because the survey methodology changed then.

2. Daily front-month futures prices
   - The primary source is yfinance (CL=F, NG=F). EIA's own NYMEX contract-1 series
     (RCLC1, RNGC1) STOP on 2024-04-05: EIA no longer republishes NYMEX prices, so EIA
     alone cannot cover 2024-2026. We still download EIA's series and use it as an
     independent cross-check over 2010-2024 (see run_analysis.py).

3. A release-date table (when each weekly report actually came out)
   - Crude: real release dates scraped from EIA's WPSR archive (Aug 2011 onward).
   - Gas: EIA publishes its holiday schedule only for the current/next years
     (2025-2027 at the time of writing); those dates are hard-coded below as "confirmed".
   - Everything else is INFERRED from the normal schedule plus a holiday-shift rule. Weeks
     whose date depends on that holiday rule are flagged so results can be shown with and
     without them.

4. A futures roll calendar
   - Continuous "=F" tickers jump from one contract to the next at expiry. A return that
     spans that jump mixes two different contracts, so it is not a tradable return. We
     compute each contract's last trading day from the CME rules and flag any return
     window that crosses one.

Every network pull is cached under data/raw/, so later runs work offline and give the
same numbers.
"""
from __future__ import annotations

import io
import json
import os
import re
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import holidays
import numpy as np
import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
PROCESSED_DIR = ROOT / "data" / "processed"

START_DATE = "2010-01-01"
USER_AGENT = {"User-Agent": "Mozilla/5.0 (research script)"}

# ---------------------------------------------------------------------------
# Contract specifications. These drive the cost model and the roll calendar.
# CL: 1,000 bbl, tick $0.01/bbl  -> $10 per tick per contract
# NG: 10,000 MMBtu, tick $0.001  -> $10 per tick per contract
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Commodity:
    name: str             # "crude" | "gas"
    inventory_series: str  # EIA series id for the weekly inventory level
    futures_series: str    # EIA series id for NYMEX contract 1 (ends Apr-2024)
    yf_ticker: str
    tick_size: float
    multiplier: float
    std_release_weekday: int  # Mon=0 ... Wed=2, Thu=3
    std_release_time: str
    unit: str


COMMODITIES = {
    "crude": Commodity("crude", "WCESTUS1", "RCLC1", "CL=F", 0.01, 1_000, 2, "10:30", "kbbl"),
    "gas": Commodity("gas", "NW2_EPG0_SWO_R48_BCF", "RNGC1", "NG=F", 0.001, 10_000, 3, "10:30", "Bcf"),
}

# EIA "dnav" spreadsheet locations. These are the same data as API v2 and need no key.
# They are used only when no EIA_API_KEY is configured.
_XLS_URLS = {
    "WCESTUS1": "https://www.eia.gov/dnav/pet/hist_xls/WCESTUS1w.xls",
    "NW2_EPG0_SWO_R48_BCF": "https://www.eia.gov/dnav/ng/hist_xls/NW2_EPG0_SWO_R48_BCFw.xls",
    "RCLC1": "https://www.eia.gov/dnav/pet/hist_xls/RCLC1d.xls",
    "RNGC1": "https://www.eia.gov/dnav/ng/hist_xls/RNGC1d.xls",
}
# API v2 "seriesid" route: the documented backward-compatible way to fetch a v1 series id.
_API_IDS = {
    "WCESTUS1": "PET.WCESTUS1.W",
    "NW2_EPG0_SWO_R48_BCF": "NG.NW2_EPG0_SWO_R48_BCF.W",
    "RCLC1": "PET.RCLC1.D",
    "RNGC1": "NG.RNGC1.D",
}

WPSR_ARCHIVE_URL = "https://www.eia.gov/petroleum/supply/weekly/archive/"

# Gas holiday releases copied from EIA's published WNGSR schedule
# (https://ir.eia.gov/ngs/schedule.html, read 2026-11-22). EIA only publishes the
# current/next years, so these are the only gas dates we treat as confirmed holiday dates.
# Format: release date -> release time (ET).
GAS_SCHEDULE_CONFIRMED = {
    "2025-01-03": "10:30",  # New Year's Day
    "2025-01-08": "12:00",  # National Day of Mourning (President Carter)
    "2025-06-18": "12:00",  # Juneteenth
    "2025-11-14": "10:30",  # Veterans Day
    "2025-11-26": "12:00",  # Thanksgiving
    "2025-12-29": "12:00",  # Christmas (moved to the following Monday)
    "2025-12-31": "12:00",  # New Year's Day
    "2026-11-13": "10:30",  # Veterans Day
    "2026-11-25": "12:00",  # Thanksgiving
}

# One-off federal closures that the `holidays` package does not know about. They matter
# because EIA shifts its releases when the government is closed.
EXTRA_FEDERAL_CLOSURES = [
    "2018-12-05",  # National Day of Mourning, President G.H.W. Bush
    "2019-12-24",  # Executive order: Christmas Eve
    "2020-12-24",  # Executive order: Christmas Eve
    "2024-12-24",  # Executive order: Christmas Eve
    "2025-01-09",  # National Day of Mourning, President Carter
    "2017-01-20",  # Inauguration Day (a federal holiday for DC-area agencies like EIA)
    "2021-01-20",  # Inauguration Day
    "2025-12-24",  # Executive order: Christmas Eve
    "2025-12-26",  # Executive order: day after Christmas
]


# ---------------------------------------------------------------------------
# EIA download helpers
# ---------------------------------------------------------------------------

def get_api_key() -> str | None:
    """Read EIA_API_KEY from the environment or a .env file at the repo root.
    The key is never written to disk by this code and never hard-coded."""
    try:
        from dotenv import load_dotenv

        load_dotenv(ROOT / ".env")
    except ImportError:  # python-dotenv is optional
        pass
    key = os.environ.get("EIA_API_KEY", "").strip()
    return key or None


def _fetch_api_v2(series: str, api_key: str) -> pd.DataFrame:
    """Fetch a full series from EIA API v2 using pagination (5,000 rows per page)."""
    url = f"https://api.eia.gov/v2/seriesid/{_API_IDS[series]}"
    rows, offset = [], 0
    while True:
        r = requests.get(url, params={"api_key": api_key, "offset": offset, "length": 5000}, timeout=60)
        r.raise_for_status()
        data = r.json()["response"]["data"]
        rows.extend(data)
        if len(data) < 5000:
            break
        offset += 5000
    df = pd.DataFrame(rows)
    out = pd.DataFrame({"date": pd.to_datetime(df["period"]), "value": pd.to_numeric(df["value"], errors="coerce")})
    return out.dropna().sort_values("date").reset_index(drop=True)


def _fetch_xls(series: str) -> pd.DataFrame:
    """Fallback: EIA's keyless spreadsheet download of the same series."""
    r = requests.get(_XLS_URLS[series], headers=USER_AGENT, timeout=60)
    r.raise_for_status()
    df = pd.read_excel(io.BytesIO(r.content), sheet_name="Data 1", skiprows=2)
    df.columns = ["date", "value"]
    df["date"] = pd.to_datetime(df["date"])
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    return df.dropna().sort_values("date").reset_index(drop=True)


def fetch_eia_series(series: str, refresh: bool = False) -> pd.DataFrame:
    """Return a [date, value] frame for an EIA series, cached in data/raw/eia_<series>.csv.

    If EIA_API_KEY is set, API v2 is used. Otherwise the identical keyless spreadsheet is
    used. Either way the cached CSV has the same schema."""
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    path = RAW_DIR / f"eia_{series}.csv"
    if path.exists() and not refresh:
        return pd.read_csv(path, parse_dates=["date"])
    key = get_api_key()
    df = _fetch_api_v2(series, key) if key else _fetch_xls(series)
    df.to_csv(path, index=False)
    # Record where the data came from, without the key.
    (RAW_DIR / f"eia_{series}.meta.json").write_text(
        json.dumps({"series": series, "source": "api_v2" if key else "dnav_xls", "pulled": str(date.today())})
    )
    return df


# ---------------------------------------------------------------------------
# Inventories
# ---------------------------------------------------------------------------

GAS_LEGACY_URL = "https://ir.eia.gov/ngs/archngshistory.xls"


def fetch_gas_legacy(refresh: bool = False) -> pd.DataFrame:
    """EIA's archived three-region WNGSR history (1993-12-31 to 2015-11-06), as originally
    published under the pre-2015 methodology. The current five-region series only goes
    back to 2010. We use the legacy file for pre-2010 weekly changes so the 5-year
    seasonal norm and the forecast model have enough history by 2010."""
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    path = RAW_DIR / "eia_gas_legacy_3region.csv"
    if path.exists() and not refresh:
        return pd.read_csv(path, parse_dates=["date"])
    r = requests.get(GAS_LEGACY_URL, headers=USER_AGENT, timeout=60)
    r.raise_for_status()
    raw = pd.read_excel(io.BytesIO(r.content), sheet_name=0, header=None)
    hdr = raw.index[raw[0].astype(str).str.strip().eq("Week ending")][0]
    body = raw.iloc[hdr + 1:, [0, 7]]
    body.columns = ["date", "value"]
    body = body[pd.to_datetime(body["date"], errors="coerce").notna()]
    df = pd.DataFrame({"date": pd.to_datetime(body["date"]), "value": pd.to_numeric(body["value"], errors="coerce")})
    df = df.dropna().sort_values("date").reset_index(drop=True)
    df.to_csv(path, index=False)
    return df


def load_inventory(commodity: str, refresh: bool = False) -> pd.DataFrame:
    """Weekly inventory level and week-over-week change, indexed by the week-ending Friday.

    Note on vintages: these are EIA's *current* values. Crude weekly stocks are almost
    never revised. Gas storage is occasionally revised or reclassified, so for a few
    weeks our 'actual change' can differ slightly from the number traders saw on release
    day. This is listed under Limitations."""
    c = COMMODITIES[commodity]
    df = fetch_eia_series(c.inventory_series, refresh)
    df = df.rename(columns={"date": "week_ending", "value": "level"}).set_index("week_ending")
    df["change"] = df["level"].diff()
    # Gaps would make diff() span two weeks. Mark them so they are never used.
    gap = df.index.to_series().diff().dt.days
    df.loc[gap != 7, "change"] = np.nan
    if commodity == "gas":
        # Splice: before the current series starts, take weekly CHANGES from the legacy
        # three-region file. Changes rather than levels, so the methodology break in
        # levels doesn't create a fake jump. These rows only feed the expectation models;
        # price data, and so events, start in 2010.
        leg = fetch_gas_legacy(refresh).set_index("date")["value"].rename("level").to_frame()
        leg["change"] = leg["level"].diff()
        lgap = leg.index.to_series().diff().dt.days
        leg.loc[lgap != 7, "change"] = np.nan
        first = df.index.min()
        # The current series' first week has no prior level, so take that week's change
        # from the legacy file, which uses the same methodology on both sides of the diff.
        if pd.isna(df.loc[first, "change"]) and first in leg.index:
            df.loc[first, "change"] = leg.loc[first, "change"]
        leg = leg[leg.index < first]
        leg["source"] = "legacy_3region"
        df["source"] = "current_5region"
        df = pd.concat([leg, df]).sort_index()
    return df


# ---------------------------------------------------------------------------
# Prices
# ---------------------------------------------------------------------------

def load_prices_yf(commodity: str, refresh: bool = False) -> pd.Series:
    """Daily close of the continuous front-month future from Yahoo Finance, cached.

    Caveat: "=F" tickers are not back-adjusted. Each roll creates an artificial jump,
    which we handle with the roll calendar below, not by adjusting prices."""
    c = COMMODITIES[commodity]
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    path = RAW_DIR / f"yf_{c.yf_ticker.replace('=', '')}.csv"
    if not path.exists() or refresh:
        import yfinance as yf

        h = yf.Ticker(c.yf_ticker).history(start=START_DATE, auto_adjust=False)
        if h.empty:
            raise RuntimeError(f"yfinance returned no data for {c.yf_ticker}")
        out = pd.DataFrame({"date": h.index.tz_localize(None).normalize(), "close": h["Close"].values})
        out.to_csv(path, index=False)
    s = pd.read_csv(path, parse_dates=["date"]).set_index("date")["close"]
    return drop_non_sessions(s[~s.index.duplicated()].sort_index()).rename(commodity)


def drop_non_sessions(s: pd.Series) -> pd.Series:
    """Remove bars that are not full trading sessions with a settlement price.

    Yahoo sometimes returns a bar for a Sunday-evening open or a holiday half-session
    (2026-11-22, 2025-07-04, 2023-11-23). Counting those as trading days would shift the
    hold-h exits by one. 2025-01-09 (National Day of Mourning) is kept: NYSE closed, but
    NYMEX energy traded and settled."""
    nyse = pd.to_datetime(list(holidays.NYSE(years=range(s.index.min().year, s.index.max().year + 1)).keys()))
    closed = s.index.isin(nyse) & (s.index != pd.Timestamp("2025-01-09"))
    return s[(s.index.dayofweek < 5) & ~closed]


def load_prices_eia(commodity: str, refresh: bool = False) -> pd.Series:
    """EIA's NYMEX contract-1 daily settle. Ends 2024-04-05; used only as a cross-check."""
    c = COMMODITIES[commodity]
    df = fetch_eia_series(c.futures_series, refresh)
    s = df.set_index("date")["value"]
    # The API v2 version of these series includes some exchange holidays (e.g. 2019-12-25,
    # 2013-11-28) carrying a price, while EIA's spreadsheet omits them. A holiday row would
    # act as a fake trading day in the event alignment, so drop NYSE full-day holidays
    # (NYMEX energy is closed on essentially the same days).
    nyse = holidays.NYSE(years=range(s.index.min().year, s.index.max().year + 1))
    s = s[~s.index.isin(pd.to_datetime(list(nyse.keys())))]
    return s[s.index >= START_DATE].sort_index().rename(commodity)


def load_prices(commodity: str, source: str = "yfinance", refresh: bool = False) -> pd.Series:
    if source == "yfinance":
        return load_prices_yf(commodity, refresh)
    if source == "eia":
        return load_prices_eia(commodity, refresh)
    raise ValueError(source)


# ---------------------------------------------------------------------------
# Holidays and release-date table
# ---------------------------------------------------------------------------

def federal_closures(years) -> set[date]:
    """U.S. federal holidays (observed dates) plus known one-off closures. EIA is a
    federal agency, so these are the days that move its release schedule."""
    h = set(holidays.US(years=list(years), observed=True).keys())
    h |= {pd.Timestamp(d).date() for d in EXTRA_FEDERAL_CLOSURES}
    return h


def infer_release_date(week_ending: pd.Timestamp, commodity: str, closures: set[date]) -> tuple[pd.Timestamp, bool]:
    """Rule-based release date for the report covering the week ending `week_ending`.

    Returns (release_date, holiday_affected). holiday_affected=True means the rule had to
    guess a shift, so the date should be treated as INFERRED with low confidence.

    Normal schedule: crude is on Wednesday (week end + 5 days), gas on Thursday (+6 days).
    Holiday rules, chosen from EIA's published behaviour:
      crude: a closure on Mon-Wed of release week pushes the release one business day
             later (normally to Thursday). We check this rule against the real archive
             dates in tests/run_analysis.
      gas:   a closure ON the Thursday moves it to Wednesday (Thanksgiving pattern).
             A closure Mon-Wed moves it to Friday (Veterans/Columbus/New Year pattern).
    """
    c = COMMODITIES[commodity]
    std = week_ending + pd.Timedelta(days=5 if commodity == "crude" else 6)
    monday = std - pd.Timedelta(days=std.weekday())
    week_days = [(monday + pd.Timedelta(days=i)).date() for i in range(5)]
    hit_before = any(d in closures for d in week_days[: c.std_release_weekday])  # Mon..day-before
    hit_on = std.date() in closures
    if not (hit_before or hit_on):
        return std, False

    def next_open(d: pd.Timestamp) -> pd.Timestamp:
        d = d + pd.Timedelta(days=1)
        while d.weekday() >= 5 or d.date() in closures:
            d += pd.Timedelta(days=1)
        return d

    if commodity == "crude":
        # Learned from EIA's archive (see rule_vs_archive_accuracy):
        #  - Christmas or New Year's Day falling on a TUESDAY or WEDNESDAY usually pushes
        #    the WPSR to FRIDAY (2012, 2013, 2018, 2019, 2024 Christmas). This is not
        #    perfectly consistent (New Year 2025 came out Thursday), which is exactly
        #    why these weeks stay flagged as inferred.
        #  - Otherwise each closure on Mon-Wed delays it one business day
        #    (one closure -> Thursday, two closures, e.g. MLK + Inauguration -> Friday).
        days_closed = [d for d in week_days[:3] if d in closures]
        if any((d.month, d.day) in {(12, 25), (1, 1)} and d.weekday() in (1, 2) for d in days_closed):
            friday = monday + pd.Timedelta(days=4)
            return (friday if friday.date() not in closures else next_open(friday)), True
        d = std - pd.Timedelta(days=1)
        for _ in range(max(len(days_closed), 1)):
            d = next_open(d)
        d = d if d > std else next_open(std)
        return d, True
    # gas
    if hit_on:
        d = std - pd.Timedelta(days=1)
        while d.weekday() >= 5 or d.date() in closures:
            d -= pd.Timedelta(days=1)
        return d, True
    return next_open(std), True


def _week_ending_for_release(release: pd.Timestamp) -> pd.Timestamp:
    """Map a release date back to the Friday its data refer to.
    Wed -> Fri 5 days earlier, Thu -> 6, Fri -> 7, Tue -> 4, Mon -> 10."""
    off = (release.weekday() - 4) % 7
    if off < 4:
        off += 7
    return release - pd.Timedelta(days=off)


def fetch_wpsr_archive_dates(refresh: bool = False) -> pd.Series:
    """Actual WPSR release dates scraped from EIA's archive index (2011-08 onward).
    Each archived report lives in a folder named by its release date,
    e.g. /archive/2019/2019_01_09/."""
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    path = RAW_DIR / "wpsr_archive_index.html"
    if not path.exists() or refresh:
        r = requests.get(WPSR_ARCHIVE_URL, headers=USER_AGENT, timeout=60)
        r.raise_for_status()
        path.write_text(r.text)
    html = path.read_text()
    dates = sorted(set(re.findall(r"archive/\d{4}/(\d{4}_\d{2}_\d{2})", html)))
    return pd.Series(pd.to_datetime(dates, format="%Y_%m_%d"), name="release_date")


def first_archive_date_by_week(arch: pd.Series) -> pd.Series:
    """First archive date for each report week. The archive also lists two re-issues
    (2022-06-17, 2023-11-03); the market saw the numbers on the FIRST date."""
    s = pd.Series(pd.DatetimeIndex(arch), index=[_week_ending_for_release(d) for d in arch])
    return s.groupby(level=0).min().sort_index()


def build_release_table(commodity: str, week_endings: pd.DatetimeIndex, refresh: bool = False) -> pd.DataFrame:
    """One row per weekly report: week_ending, release_date, release_time, date_source, inferred.

    date_source:
      'eia_archive'    - real date from EIA's WPSR archive (crude, 2011-08+)
      'eia_schedule'   - real date from EIA's published WNGSR holiday schedule (gas, 2025+)
      'rule_standard'  - no holiday that week, so the standard Wed/Thu date applies.
                         For crude, run_analysis checks this rule against the archive.
      'eia_combined'   - two reports published on one day; excluded from events
      'rule_holiday'   - a holiday affected that week and the shift is our guess.
    inferred = True only for 'rule_holiday'. These are the low-confidence weeks."""
    closures = federal_closures(range(week_endings.min().year, week_endings.max().year + 2))
    rows = []
    for we in week_endings:
        d, hol = infer_release_date(we, commodity, closures)
        rows.append({"week_ending": we, "release_date": d, "release_time": "10:30",
                     "date_source": "rule_holiday" if hol else "rule_standard"})
    tab = pd.DataFrame(rows).set_index("week_ending")

    if commodity == "crude":
        arch = fetch_wpsr_archive_dates(refresh)
        first = first_archive_date_by_week(arch)
        hit = first.index.intersection(tab.index)
        tab.loc[hit, "release_date"] = first.loc[hit]
        tab.loc[hit, "date_source"] = "eia_archive"
        # Weeks inside the archive's span with no release of their own were withheld and came
        # out together with the following report (June 2022 systems failure, Nov 2023 systems
        # upgrade). One day's return then answers two reports, and the forecast's "last week's
        # change" was not public beforehand, so BOTH weeks are marked and left out of events.
        for we in tab.index[(tab.index > first.index.min()) & (tab.index < first.index.max())]:
            if we not in first.index:
                nxt = first[first.index > we]
                tab.loc[we, ["release_date", "date_source"]] = [nxt.iloc[0], "eia_combined"]
                tab.loc[nxt.index[0], "date_source"] = "eia_combined"
    else:
        # EIA withheld one gas report during its Nov 2023 systems upgrade and published two weeks
        # together on 16 Nov (eia.gov/pressroom/releases/press545.php).
        for we in tab.index.intersection(pd.to_datetime(["2023-11-03", "2023-11-10"])):
            tab.loc[we, ["release_date", "date_source"]] = [pd.Timestamp("2023-11-16"), "eia_combined"]
        for rd_s, t in GAS_SCHEDULE_CONFIRMED.items():
            rd = pd.Timestamp(rd_s)
            we = _week_ending_for_release(rd)
            if we in tab.index:
                tab.loc[we, ["release_date", "release_time", "date_source"]] = [rd, t, "eia_schedule"]
    tab["release_date"] = pd.to_datetime(tab["release_date"])
    tab["inferred"] = tab["date_source"].eq("rule_holiday")
    tab["combined"] = tab["date_source"].eq("eia_combined")
    return tab


def rule_vs_archive_accuracy(week_endings: pd.DatetimeIndex) -> pd.DataFrame:
    """Compare the rule-based crude dates with the true archive dates, split by whether
    the week was holiday-affected. This tells us how much to trust the rule elsewhere."""
    closures = federal_closures(range(2010, week_endings.max().year + 2))
    rows = []
    for we, rd in first_archive_date_by_week(fetch_wpsr_archive_dates()).items():
        if we not in week_endings:
            continue
        pred, hol = infer_release_date(we, "crude", closures)
        rows.append({"week_ending": we, "actual": rd, "predicted": pred, "holiday_week": hol, "match": pred == rd})
    return pd.DataFrame(rows)


def align_to_trading_days(release_dates: pd.Series, trading_days: pd.DatetimeIndex) -> pd.DataFrame:
    """Map each release date to the trading session in which the market first reacts.

    If the release day is a trading day, that is the event day. If not, the event day
    is the next trading day and the row is flagged. Returns event_day, prev_day and
    shifted (bool)."""
    td = trading_days.sort_values()
    pos = td.searchsorted(release_dates.values, side="left")
    valid = pos < len(td)
    event_day = pd.Series(pd.NaT, index=release_dates.index, dtype="datetime64[ns]")
    prev_day = event_day.copy()
    event_day[valid] = td[pos[valid]]
    has_prev = valid & (pos >= 1)
    prev_day[has_prev] = td[pos[has_prev] - 1]
    shifted = event_day.ne(release_dates) & valid
    return pd.DataFrame({"event_day": event_day, "prev_day": prev_day, "shifted": shifted, "event_pos": np.where(valid, pos, -1)})


# ---------------------------------------------------------------------------
# Roll calendar
# ---------------------------------------------------------------------------

def _business_days(years) -> pd.DatetimeIndex:
    """Approximate CME energy business days: weekdays that are not NYSE holidays.
    (NYMEX energy and NYSE share nearly all full-day closures, including Good Friday.)"""
    nyse = holidays.NYSE(years=list(years))
    bd = pd.bdate_range(f"{min(years)}-01-01", f"{max(years)}-12-31")
    return bd[~bd.isin(pd.to_datetime(list(nyse.keys())))]


def contract_expiries(commodity: str, start_year: int = 2009, end_year: int = 2027) -> pd.DatetimeIndex:
    """Last trading day of every monthly contract, from the CME rules.

    CL: trading ends 3 business days before the 25th calendar day of the month BEFORE
        delivery. If the 25th is not a business day, it ends 3 business days before the
        last business day preceding the 25th.
    NG: trading ends 3 business days before the first calendar day of the delivery month.
    """
    bd = _business_days(range(start_year - 1, end_year + 1))
    out = []
    for y in range(start_year, end_year + 1):
        for m in range(1, 13):
            first = pd.Timestamp(y, m, 1)
            if commodity == "crude":
                d25 = first - pd.DateOffset(months=1) + pd.Timedelta(days=24)
                anchor_pos = bd.searchsorted(d25, side="left")  # index of d25 or the next business day
                if anchor_pos < len(bd) and bd[anchor_pos] == d25:
                    exp = bd[anchor_pos - 3]
                else:  # 25th is a holiday or weekend: anchor on the business day before it
                    exp = bd[anchor_pos - 1 - 3]
            else:
                pos = bd.searchsorted(first, side="left")  # first business day >= 1st
                exp = bd[pos - 3]
            out.append(exp)
    return pd.DatetimeIndex(sorted(out))


def roll_risk_days(commodity: str, trading_days: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """Trading days on which the continuous series may switch contracts.

    We don't know exactly which day Yahoo switches, so we flag the expiry day and the
    next trading day. A return window (t0, t1] that contains either one may mix two
    contracts. This is conservative and costs about 2 of every ~21 trading days."""
    exps = contract_expiries(commodity, trading_days.min().year, trading_days.max().year + 1)
    td = trading_days.sort_values()
    flagged = set()
    for e in exps:
        p = td.searchsorted(e, side="left")
        for k in (p, p + 1):
            if 0 <= k < len(td):
                flagged.add(td[k])
    return pd.DatetimeIndex(sorted(flagged))
