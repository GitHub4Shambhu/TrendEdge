"""Tests for day / week / month money flow."""

import numpy as np
import pandas as pd
import pytest

from app.services import money_flow as mf
from app.services.money_flow import (
    LABEL_THRESHOLDS,
    MoneyFlowService,
    chaikin_money_flow,
    compute_money_flow,
    daily_flows,
    flow_label,
    get_money_flow_service,
    money_flow_index,
    money_flow_multiplier,
    session_in_progress,
    window_flow,
)
from datetime import datetime
from zoneinfo import ZoneInfo

from tests.conftest import choppy_series, make_ohlcv

ET = ZoneInfo("America/New_York")


def bars(closes, highs, lows, volumes, end="2024-12-31"):
    n = len(closes)
    idx = pd.date_range(end=end, periods=n, freq="B")
    return pd.DataFrame(
        {"Open": closes, "High": highs, "Low": lows, "Close": closes, "Volume": volumes},
        index=idx,
    )


def flat_bars(n, close_at="high", volume=1_000.0):
    """n bars of range 9–11 that close at the high, low or middle."""
    close = {"high": 11.0, "low": 9.0, "mid": 10.0}[close_at]
    return bars([close] * n, [11.0] * n, [9.0] * n, [volume] * n)


# ---------------------------------------------------------------------------
# Multiplier and daily split
# ---------------------------------------------------------------------------

class TestMultiplier:
    def test_close_at_high_low_mid(self):
        h = np.array([11.0, 11.0, 11.0])
        l = np.array([9.0, 9.0, 9.0])
        c = np.array([11.0, 9.0, 10.0])
        np.testing.assert_allclose(money_flow_multiplier(h, l, c), [1.0, -1.0, 0.0])

    def test_zero_range_bar_is_neutral(self):
        out = money_flow_multiplier(np.array([10.0]), np.array([10.0]), np.array([10.0]))
        assert out[0] == 0.0 and np.isfinite(out).all()


class TestDailyFlows:
    def test_close_at_high_is_all_inflow(self):
        f = daily_flows(flat_bars(3, "high"))
        typical = (11 + 9 + 11) / 3
        np.testing.assert_allclose(f["inflow"], typical * 1_000)
        np.testing.assert_allclose(f["outflow"], 0.0)
        np.testing.assert_allclose(f["net_flow"], f["dollar_volume"])

    def test_close_at_low_is_all_outflow(self):
        f = daily_flows(flat_bars(3, "low"))
        np.testing.assert_allclose(f["inflow"], 0.0)
        np.testing.assert_allclose(f["net_flow"], -f["dollar_volume"])

    def test_inflow_plus_outflow_equals_dollar_volume(self):
        f = daily_flows(make_ohlcv(choppy_series(120), volume_noise=0.3))
        np.testing.assert_allclose(f["inflow"] + f["outflow"], f["dollar_volume"])
        np.testing.assert_allclose(f["inflow"] - f["outflow"], f["net_flow"])
        assert (f["inflow"] >= 0).all() and (f["outflow"] >= 0).all()

    def test_bad_rows_dropped_and_volume_cleaned(self):
        df = flat_bars(5, "high")
        df.iloc[1, df.columns.get_loc("Close")] = np.nan
        df.iloc[2, df.columns.get_loc("Volume")] = np.nan
        df.iloc[3, df.columns.get_loc("High")] = 8.0   # high below low
        f = daily_flows(df)
        assert len(f) == 3
        assert f["dollar_volume"].iloc[1] == 0.0
        assert np.isfinite(f.values).all()


# ---------------------------------------------------------------------------
# Windows
# ---------------------------------------------------------------------------

class TestWindows:
    def test_week_and_month_sum_their_days(self):
        f = daily_flows(make_ohlcv(choppy_series(120), volume_noise=0.3))
        for name, days in (("day", 1), ("week", 5), ("month", 21)):
            w = window_flow(f, name)
            assert w.days == days
            assert w.net_flow == pytest.approx(f["net_flow"].tail(days).sum())
            assert w.dollar_volume == pytest.approx(f["dollar_volume"].tail(days).sum())
            assert w.inflow - w.outflow == pytest.approx(w.net_flow)
            assert w.end_date == "2024-12-31"
            assert w.start_date == f.index[-days].strftime("%Y-%m-%d")

    def test_flow_ratio_bounds_and_label(self):
        w = window_flow(daily_flows(flat_bars(60, "high")), "week")
        assert w.flow_ratio == pytest.approx(1.0)
        assert w.label == "STRONG_INFLOW"
        w = window_flow(daily_flows(flat_bars(60, "low")), "month")
        assert w.flow_ratio == pytest.approx(-1.0)
        assert w.label == "STRONG_OUTFLOW"

    def test_too_little_history_returns_empty_window(self):
        w = window_flow(daily_flows(flat_bars(3, "high")), "week")
        assert w.net_flow == 0.0 and w.label == "NEUTRAL" and w.zscore is None

    def test_zscore_flags_unusual_inflow(self):
        # A year of closes mid-range, then a final week closing at the high
        n = 250
        closes = [10.0] * (n - 5) + [11.0] * 5
        df = bars(closes, [11.0] * n, [9.0] * n, [1_000.0] * n)
        # add small noise so history has a non-zero spread
        rng = np.random.default_rng(0)
        df.iloc[: n - 5, df.columns.get_loc("Close")] = 10.0 + rng.normal(0, 0.2, n - 5)
        w = window_flow(daily_flows(df), "week")
        assert w.zscore is not None and w.zscore > 3

    def test_zscore_none_when_history_is_constant(self):
        w = window_flow(daily_flows(flat_bars(100, "mid")), "day")
        assert w.zscore is None

    def test_zscore_needs_enough_history(self):
        w = window_flow(daily_flows(make_ohlcv(choppy_series(35))), "month")
        assert w.zscore is None


class TestLabels:
    @pytest.mark.parametrize("window", ["day", "week", "month"])
    def test_thresholds(self, window):
        inflow, strong = LABEL_THRESHOLDS[window]
        assert flow_label(window, strong) == "STRONG_INFLOW"
        assert flow_label(window, inflow) == "INFLOW"
        assert flow_label(window, inflow * 0.5) == "NEUTRAL"
        assert flow_label(window, -inflow) == "OUTFLOW"
        assert flow_label(window, -strong) == "STRONG_OUTFLOW"

    def test_longer_windows_have_lower_thresholds(self):
        assert LABEL_THRESHOLDS["day"] > LABEL_THRESHOLDS["week"] > LABEL_THRESHOLDS["month"]


# ---------------------------------------------------------------------------
# Indicators
# ---------------------------------------------------------------------------

class TestIndicators:
    def test_mfi_matches_hand_calculation(self):
        # 15 bars: typical price alternately rises and falls
        closes = [10, 11, 10.5, 11.5, 11, 12, 11.5, 12.5, 12, 13, 12.5, 13.5, 13, 14, 13.5]
        vols = [100 + 10 * i for i in range(15)]
        df = bars(closes, closes, closes, vols)   # H = L = C, so typical = close
        tp = np.array(closes, float)
        raw = tp * np.array(vols, float)
        pos = sum(raw[i] for i in range(1, 15) if tp[i] > tp[i - 1])
        neg = sum(raw[i] for i in range(1, 15) if tp[i] < tp[i - 1])
        assert money_flow_index(df) == pytest.approx(100 - 100 / (1 + pos / neg))

    def test_mfi_edge_cases(self):
        rising = bars(list(range(10, 25)), list(range(10, 25)), list(range(10, 25)), [100] * 15)
        assert money_flow_index(rising) == 100.0
        flat = bars([10.0] * 15, [10.0] * 15, [10.0] * 15, [100] * 15)
        assert money_flow_index(flat) == 50.0
        assert money_flow_index(flat.head(10)) is None

    def test_cmf(self):
        assert chaikin_money_flow(flat_bars(25, "high")) == pytest.approx(1.0)
        assert chaikin_money_flow(flat_bars(25, "low")) == pytest.approx(-1.0)
        assert chaikin_money_flow(flat_bars(25, "high", volume=0.0)) == 0.0
        assert chaikin_money_flow(flat_bars(10, "high")) is None
        cmf = chaikin_money_flow(make_ohlcv(choppy_series(60), volume_noise=0.3))
        assert -1.0 <= cmf <= 1.0


# ---------------------------------------------------------------------------
# Session in progress
# ---------------------------------------------------------------------------

class TestSessionInProgress:
    LAST_BAR = pd.Timestamp("2024-12-31")   # a Tuesday

    @pytest.mark.parametrize(
        "now, expected",
        [
            (datetime(2024, 12, 31, 11, 0, tzinfo=ET), True),    # open, same day
            (datetime(2024, 12, 31, 17, 0, tzinfo=ET), False),   # after close
            (datetime(2024, 12, 31, 8, 0, tzinfo=ET), False),    # before open
            (datetime(2025, 1, 2, 11, 0, tzinfo=ET), False),     # open, but bar is older
        ],
    )
    def test_flag(self, now, expected):
        assert session_in_progress(self.LAST_BAR, now) is expected

    def test_tz_aware_bar_and_utc_now(self):
        bar = pd.Timestamp("2024-12-31 00:00", tz="America/New_York")
        now = datetime(2024, 12, 31, 16, 0, tzinfo=ZoneInfo("UTC"))   # 11:00 ET
        assert session_in_progress(bar, now)


# ---------------------------------------------------------------------------
# Full computation and service
# ---------------------------------------------------------------------------

class TestComputeMoneyFlow:
    def test_full_result(self):
        df = make_ohlcv(choppy_series(250), volume_noise=0.3)
        r = compute_money_flow("TEST", df)
        assert r.data_source == "live"
        assert set(r.windows) == {"day", "week", "month"}
        assert r.price == pytest.approx(round(df["Close"].iloc[-1], 2))
        assert len(r.series) == 30
        assert r.series[-1]["date"] == "2024-12-31"
        assert r.series[-1]["net_flow"] == pytest.approx(r.windows["day"].net_flow, abs=1)
        assert 0 <= r.mfi_14 <= 100 and -1 <= r.cmf_20 <= 1
        assert all(r.windows[w].zscore is not None for w in r.windows)
        assert not r.session_in_progress   # last synthetic bar is 2024-12-31

    def test_session_flag_passed_through(self):
        df = make_ohlcv(choppy_series(250))
        r = compute_money_flow("TEST", df, now=datetime(2024, 12, 31, 12, 0, tzinfo=ET))
        assert r.session_in_progress

    def test_short_or_empty_history_is_error(self):
        assert compute_money_flow("X", make_ohlcv(choppy_series(10))).data_source == "error"
        assert compute_money_flow("X", pd.DataFrame()).data_source == "error"


class TestService:
    async def test_analyze_uses_market_data(self, market):
        market.set_closes("AAPL", choppy_series(250), volume_noise=0.2)
        r = await get_money_flow_service().analyze(" aapl ")
        assert r.symbol == "AAPL" and r.data_source == "live"

    async def test_unknown_symbol_is_error_and_not_cached(self, market):
        svc = MoneyFlowService()
        r = await svc.analyze("NOPE")
        assert r.data_source == "error"
        assert "NOPE" not in svc._cache

    async def test_cache_hit(self, market, monkeypatch):
        market.set_closes("SPY", choppy_series(250))
        svc = MoneyFlowService()
        first = await svc.analyze("SPY")
        calls = []
        monkeypatch.setattr(svc, "_compute", lambda s: calls.append(s))
        assert await svc.analyze("SPY") is first
        assert calls == []

    async def test_fetch_exception_is_error(self, monkeypatch):
        svc = MoneyFlowService()

        def boom(symbol):
            raise RuntimeError("network down")

        monkeypatch.setattr(svc, "_fetch_daily", boom)
        assert (await svc.analyze("AAPL")).data_source == "error"


# ---------------------------------------------------------------------------
# API routes
# ---------------------------------------------------------------------------

class TestRoutes:
    @pytest.fixture(autouse=True)
    def _needs_fastapi(self):
        pytest.importorskip("fastapi")  # CI installs only the service-layer deps

    async def test_symbol_route(self, market):
        from app.api.dashboard import money_flow_symbol

        market.set_closes("NVDA", choppy_series(250), volume_noise=0.2)
        resp = await money_flow_symbol("nvda")
        assert resp.symbol == "NVDA"
        assert resp.day.days == 1 and resp.week.days == 5 and resp.month.days == 21
        assert len(resp.series) == 30
        assert resp.data_source == "live"

    async def test_symbol_route_404(self, market):
        from fastapi import HTTPException

        from app.api.dashboard import money_flow_symbol

        with pytest.raises(HTTPException) as exc:
            await money_flow_symbol("ZZZZ")
        assert exc.value.status_code == 404

    async def test_batch_route(self, market):
        from app.api.dashboard import money_flow_batch

        market.set_closes("AAPL", choppy_series(250))
        market.set_closes("SPY", choppy_series(250, seed=5))
        resp = await money_flow_batch("AAPL, spy,ZZZZ,AAPL")
        assert [i.symbol for i in resp.items] == ["AAPL", "SPY"]
        assert resp.not_found == ["ZZZZ"]

    async def test_batch_route_validation(self):
        from fastapi import HTTPException

        from app.api.dashboard import money_flow_batch

        with pytest.raises(HTTPException):
            await money_flow_batch(" , ")
        with pytest.raises(HTTPException):
            await money_flow_batch(",".join(f"S{i}" for i in range(26)))
