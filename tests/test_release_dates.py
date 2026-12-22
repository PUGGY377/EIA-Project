"""Release-date rules, week mapping and trading-day alignment."""
import pandas as pd
import pytest

from src import data as D

CLOS = D.federal_closures(range(2010, 2028))


@pytest.mark.parametrize("week_ending,commodity,expected,hol", [
    ("2019-03-08", "crude", "2019-03-13", False),  # ordinary week -> Wednesday
    ("2019-03-08", "gas", "2019-03-14", False),    # ordinary week -> Thursday
    ("2019-08-30", "crude", "2019-09-05", True),   # Labor Day Monday -> Thursday
    ("2019-11-22", "gas", "2019-11-27", True),     # Thanksgiving Thursday -> Wednesday
    ("2025-11-07", "gas", "2025-11-14", True),     # Veterans Day Tuesday -> Friday (EIA schedule)
    ("2019-12-20", "crude", "2019-12-27", True),   # Christmas Wednesday -> Friday (EIA archive)
    ("2021-01-15", "crude", "2021-01-22", True),   # MLK + Inauguration -> Friday (EIA archive)
])
def test_rule(week_ending, commodity, expected, hol):
    d, h = D.infer_release_date(pd.Timestamp(week_ending), commodity, CLOS)
    assert d == pd.Timestamp(expected)
    assert h is hol


@pytest.mark.parametrize("release,week_ending", [
    ("2019-03-13", "2019-03-08"),  # Wed
    ("2019-09-05", "2019-08-30"),  # Thu
    ("2019-12-27", "2019-12-20"),  # Fri
    ("2025-12-29", "2025-12-19"),  # Mon (gas Christmas 2025)
])
def test_release_to_week_mapping(release, week_ending):
    assert D._week_ending_for_release(pd.Timestamp(release)) == pd.Timestamp(week_ending)


def test_gas_confirmed_schedule_overrides_rule():
    wk = pd.DatetimeIndex(pd.to_datetime(["2025-12-19", "2025-12-26", "2026-01-02"]))
    tab = D.build_release_table("gas", wk)
    assert tab.loc["2025-12-19", "release_date"] == pd.Timestamp("2025-12-29")
    assert tab.loc["2025-12-19", "date_source"] == "eia_schedule"
    assert not tab.loc["2025-12-19", "inferred"]
    assert tab.loc["2025-12-26", "release_time"] == "12:00"


def test_alignment_to_trading_days():
    td = pd.DatetimeIndex(pd.to_datetime(["2020-01-02", "2020-01-03", "2020-01-06", "2020-01-07"]))
    rel = pd.Series(pd.to_datetime(["2020-01-03", "2020-01-04"]), index=["a", "b"])  # b is Saturday
    al = D.align_to_trading_days(rel, td)
    assert al.loc["a", "event_day"] == pd.Timestamp("2020-01-03")
    assert al.loc["a", "prev_day"] == pd.Timestamp("2020-01-02")
    assert not al.loc["a", "shifted"]
    assert al.loc["b", "event_day"] == pd.Timestamp("2020-01-06")  # next session
    assert al.loc["b", "prev_day"] == pd.Timestamp("2020-01-03")
    assert al.loc["b", "shifted"]


def test_known_contract_expiries():
    cl = D.contract_expiries("crude", 2020, 2020)
    ng = D.contract_expiries("gas", 2025, 2025)
    assert pd.Timestamp("2020-04-21") in cl  # May-2020 WTI, the negative-price contract
    assert pd.Timestamp("2020-01-21") in cl  # Feb-2020 WTI (25th is Saturday, MLK on 20th)
    assert pd.Timestamp("2025-11-25") in ng  # Dec-2025 NG


@pytest.mark.skipif(not (D.RAW_DIR / "wpsr_archive_index.html").exists(), reason="archive not cached")
def test_rule_agrees_with_eia_archive():
    """The rule is only used where the archive is missing, so check it where we can."""
    inv = D.load_inventory("crude")
    acc = D.rule_vs_archive_accuracy(inv.index)
    assert acc.loc[~acc.holiday_week, "match"].mean() > 0.98
    assert acc.loc[acc.holiday_week, "match"].mean() > 0.90


@pytest.mark.skipif(not (D.RAW_DIR / "wpsr_archive_index.html").exists(), reason="archive not cached")
def test_reissues_and_withheld_reports():
    tab = D.build_release_table("crude", pd.date_range("2022-05-27", "2023-12-01", freq="W-FRI"))
    # a later re-issue must not replace the day the market first saw the number
    assert tab.loc["2022-06-10", "release_date"] == pd.Timestamp("2022-06-15")
    assert tab.loc["2023-10-27", "release_date"] == pd.Timestamp("2023-11-01")
    # withheld weeks carry the real (late) date and are marked, with the report they shared
    assert tab.loc["2022-06-17", "release_date"] == pd.Timestamp("2022-06-29")
    assert tab.loc["2023-11-03", "release_date"] == pd.Timestamp("2023-11-15")
    assert list(tab.index[tab.combined].strftime("%Y-%m-%d")) == ["2022-06-17", "2022-06-24", "2023-11-03", "2023-11-10"]


def test_non_sessions_are_dropped():
    days = pd.to_datetime(["2025-01-09", "2025-07-03", "2025-07-04", "2026-11-20", "2026-11-22"])
    kept = D.drop_non_sessions(pd.Series(1.0, index=days)).index
    assert list(kept) == list(pd.to_datetime(["2025-01-09", "2025-07-03", "2026-11-20"]))


def test_gas_double_release_november_2023():
    tab = D.build_release_table("gas", pd.date_range("2023-10-27", "2023-11-17", freq="W-FRI"))
    assert list(tab.index[tab.combined].strftime("%Y-%m-%d")) == ["2023-11-03", "2023-11-10"]
    assert (tab[tab.combined].release_date == pd.Timestamp("2023-11-16")).all()
