"""
TrendEdge Backend - Money Flow (day / week / month)

Estimates how many dollars flowed into or out of a stock or ETF over the last
trading day, week (5 sessions) and month (21 sessions), from OHLCV bars.

Method
------
Each daily bar's dollar volume (typical price × volume) is split into inflow
and outflow by where the bar closed within its range — the Chaikin money-flow
multiplier:

    mfm     = ((close - low) - (high - close)) / (high - low)     ∈ [-1, +1]
    inflow  = dollar_volume × (1 + mfm) / 2
    outflow = dollar_volume × (1 - mfm) / 2
    net     = inflow - outflow = mfm × dollar_volume

A close at the high counts the whole day as inflow, a close at the low as
outflow.  A window's figures are sums over its sessions.

Because raw dollars are not comparable between tickers, every window also has
  - flow_ratio: net / total dollar volume  ∈ [-1, +1]
  - zscore:     this window's flow_ratio against the same-length windows of
                the past year (how unusual it is for *this* ticker)

Only daily bars are used.  During market hours the last daily bar is the
session so far; ``session_in_progress`` says so.  (Yahoo's 5-minute bars were
considered for the current day but their volume has large spikes -- sums of
up to 8x the day's real volume -- so they are not used.)

This is an estimate from price and volume, not real buy/sell order data.
Also reports two standard indicators: Money Flow Index (14) and Chaikin
Money Flow (20).
"""

from __future__ import annotations

import asyncio
import math
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import yfinance as yf

from app.services.signal_alerts import _ET, is_market_open


# Trading sessions per window
WINDOWS: Dict[str, int] = {"day": 1, "week": 5, "month": 21}

# (inflow, strong inflow) thresholds on |flow_ratio| per window.  Ratios of
# longer windows are sums of many days that partly cancel, so their typical
# size shrinks roughly with 1/sqrt(days) and the thresholds do too.
LABEL_THRESHOLDS: Dict[str, Tuple[float, float]] = {
    "day": (0.15, 0.50),
    "week": (0.07, 0.22),
    "month": (0.035, 0.11),
}

SERIES_DAYS = 30          # daily net-flow bars returned for the chart
MIN_BARS = 30             # need at least this much daily history
MIN_ZSCORE_SAMPLES = 20   # past windows required before a z-score is given


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class FlowWindow:
    """Money flow over one window (day, week or month)."""
    window: str
    days: int
    inflow: float = 0.0          # $
    outflow: float = 0.0         # $
    net_flow: float = 0.0        # $
    dollar_volume: float = 0.0   # $
    flow_ratio: float = 0.0      # net / dollar volume, ∈ [-1, +1]
    zscore: Optional[float] = None
    label: str = "NEUTRAL"       # STRONG_INFLOW / INFLOW / NEUTRAL / OUTFLOW / STRONG_OUTFLOW
    start_date: Optional[str] = None
    end_date: Optional[str] = None


@dataclass
class MoneyFlowResult:
    symbol: str
    price: float = 0.0
    windows: Dict[str, FlowWindow] = field(default_factory=dict)
    mfi_14: Optional[float] = None
    cmf_20: Optional[float] = None
    series: List[dict] = field(default_factory=list)   # [{date, net_flow, flow_ratio, dollar_volume}]
    session_in_progress: bool = False   # last bar is today's unfinished session
    # Week window over completed sessions only (excludes an unfinished day);
    # used by alerts so the result can't flicker during the session
    completed_week: Optional[FlowWindow] = None
    completed_session: Optional[str] = None
    data_source: str = "live"     # live / error
    timestamp: datetime = field(default_factory=datetime.utcnow)


# ---------------------------------------------------------------------------
# Pure computations
# ---------------------------------------------------------------------------

def _clean(hist: pd.DataFrame) -> pd.DataFrame:
    """Keep usable rows: finite prices, non-negative volume, high ≥ low."""
    df = hist[["Open", "High", "Low", "Close", "Volume"]].astype(float)
    df = df.replace([np.inf, -np.inf], np.nan).dropna(subset=["High", "Low", "Close"])
    df["Volume"] = df["Volume"].fillna(0.0).clip(lower=0.0)
    return df[df["High"] >= df["Low"]]


def money_flow_multiplier(high: np.ndarray, low: np.ndarray, close: np.ndarray) -> np.ndarray:
    """Chaikin multiplier per bar; 0 when the bar has no range."""
    rng = high - low
    with np.errstate(divide="ignore", invalid="ignore"):
        mfm = np.where(rng > 0, ((close - low) - (high - close)) / rng, 0.0)
    return np.clip(np.nan_to_num(mfm), -1.0, 1.0)


def daily_flows(hist: pd.DataFrame) -> pd.DataFrame:
    """Per-day inflow, outflow, net flow and dollar volume."""
    df = _clean(hist)
    high, low, close, vol = (df[c].values for c in ("High", "Low", "Close", "Volume"))
    typical = (high + low + close) / 3.0
    dollar_volume = typical * vol
    mfm = money_flow_multiplier(high, low, close)
    return pd.DataFrame(
        {
            "inflow": dollar_volume * (1 + mfm) / 2,
            "outflow": dollar_volume * (1 - mfm) / 2,
            "net_flow": dollar_volume * mfm,
            "dollar_volume": dollar_volume,
        },
        index=df.index,
    )


def _ratio(net: np.ndarray, total: np.ndarray) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(total > 0, net / total, 0.0)


def flow_label(window: str, flow_ratio: float) -> str:
    inflow, strong = LABEL_THRESHOLDS[window]
    if flow_ratio >= strong:
        return "STRONG_INFLOW"
    if flow_ratio >= inflow:
        return "INFLOW"
    if flow_ratio <= -strong:
        return "STRONG_OUTFLOW"
    if flow_ratio <= -inflow:
        return "OUTFLOW"
    return "NEUTRAL"


def _date(ts) -> str:
    return pd.Timestamp(ts).strftime("%Y-%m-%d")


def window_flow(flows: pd.DataFrame, window: str) -> FlowWindow:
    """Sum the last N sessions and compare their flow ratio with the past year."""
    days = WINDOWS[window]
    out = FlowWindow(window=window, days=days)
    if len(flows) < days:
        return out

    rolled = flows[["inflow", "outflow", "net_flow", "dollar_volume"]].rolling(days).sum().dropna()
    last = rolled.iloc[-1]
    out.inflow = float(last["inflow"])
    out.outflow = float(last["outflow"])
    out.net_flow = float(last["net_flow"])
    out.dollar_volume = float(last["dollar_volume"])
    out.flow_ratio = float(_ratio(np.array([out.net_flow]), np.array([out.dollar_volume]))[0])
    out.label = flow_label(window, out.flow_ratio)
    out.start_date = _date(flows.index[-days])
    out.end_date = _date(flows.index[-1])

    # Past windows that don't overlap the current one
    ratios = _ratio(rolled["net_flow"].values, rolled["dollar_volume"].values)
    history = ratios[: max(len(ratios) - days, 0)]
    if len(history) >= MIN_ZSCORE_SAMPLES:
        sd = float(np.std(history))
        if sd > 1e-9:
            out.zscore = float((out.flow_ratio - float(np.mean(history))) / sd)
    return out


def money_flow_index(hist: pd.DataFrame, period: int = 14) -> Optional[float]:
    """Money Flow Index: a volume-weighted RSI on typical price (0–100)."""
    df = _clean(hist)
    if len(df) < period + 1:
        return None
    typical = ((df["High"] + df["Low"] + df["Close"]) / 3.0).values
    raw = typical * df["Volume"].values
    change = np.diff(typical)[-period:]
    flow = raw[1:][-period:]
    pos = float(flow[change > 0].sum())
    neg = float(flow[change < 0].sum())
    if pos == 0 and neg == 0:
        return 50.0
    if neg == 0:
        return 100.0
    return 100.0 - 100.0 / (1.0 + pos / neg)


def chaikin_money_flow(hist: pd.DataFrame, period: int = 20) -> Optional[float]:
    """Chaikin Money Flow: volume-weighted mean of the multiplier (−1 to +1)."""
    df = _clean(hist).tail(period)
    if len(df) < period:
        return None
    vol = df["Volume"].values
    if vol.sum() <= 0:
        return 0.0
    mfm = money_flow_multiplier(df["High"].values, df["Low"].values, df["Close"].values)
    return float((mfm * vol).sum() / vol.sum())


def session_in_progress(last_bar, now: Optional[datetime] = None) -> bool:
    """True while the market is open and the last bar is today's session."""
    now = (now or datetime.now(_ET)).astimezone(_ET)
    return is_market_open(now) and pd.Timestamp(last_bar).date() == now.date()


def compute_money_flow(symbol: str, daily: pd.DataFrame,
                       now: Optional[datetime] = None) -> MoneyFlowResult:
    result = MoneyFlowResult(symbol=symbol)
    if daily is None or daily.empty:
        result.data_source = "error"
        return result

    flows = daily_flows(daily)
    if len(flows) < MIN_BARS:
        result.data_source = "error"
        return result

    result.price = round(float(_clean(daily)["Close"].iloc[-1]), 2)
    result.session_in_progress = session_in_progress(flows.index[-1], now)
    completed = flows.iloc[:-1] if result.session_in_progress else flows
    if len(completed) >= MIN_BARS:
        result.completed_week = window_flow(completed, "week")
        result.completed_session = _date(completed.index[-1])
    result.windows = {w: window_flow(flows, w) for w in WINDOWS}
    mfi = money_flow_index(daily)
    cmf = chaikin_money_flow(daily)
    result.mfi_14 = round(mfi, 1) if mfi is not None else None
    result.cmf_20 = round(cmf, 4) if cmf is not None else None

    tail = flows.tail(SERIES_DAYS)
    ratios = _ratio(tail["net_flow"].values, tail["dollar_volume"].values)
    result.series = [
        {
            "date": _date(ts),
            "net_flow": round(float(row["net_flow"]), 0),
            "dollar_volume": round(float(row["dollar_volume"]), 0),
            "flow_ratio": round(float(r), 4),
        }
        for (ts, row), r in zip(tail.iterrows(), ratios)
    ]
    return result


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------

class MoneyFlowService:
    """Fetches bars from yfinance and computes money flow, with a short cache."""

    def __init__(self, cache_ttl_minutes: float = 10):
        self._cache: Dict[str, Tuple[MoneyFlowResult, datetime]] = {}
        self._cache_ttl_minutes = cache_ttl_minutes
        self._executor = ThreadPoolExecutor(max_workers=8)

    async def analyze(self, symbol: str) -> MoneyFlowResult:
        symbol = symbol.strip().upper()
        cached = self._cache.get(symbol)
        if cached and (datetime.utcnow() - cached[1]).total_seconds() < self._cache_ttl_minutes * 60:
            return cached[0]
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(self._executor, self._compute, symbol)
        if result.data_source == "live":
            self._cache[symbol] = (result, datetime.utcnow())
        return result

    async def analyze_many(self, symbols: List[str]) -> List[MoneyFlowResult]:
        results = await asyncio.gather(*(self.analyze(s) for s in symbols), return_exceptions=True)
        return [
            r if isinstance(r, MoneyFlowResult) else MoneyFlowResult(symbol=s.strip().upper(), data_source="error")
            for s, r in zip(symbols, results)
        ]

    def _fetch_daily(self, symbol: str) -> pd.DataFrame:
        return yf.Ticker(symbol).history(period="1y", interval="1d")

    def _compute(self, symbol: str) -> MoneyFlowResult:
        try:
            daily = self._fetch_daily(symbol)
        except Exception:
            return MoneyFlowResult(symbol=symbol, data_source="error")
        if daily is None or daily.empty:
            return MoneyFlowResult(symbol=symbol, data_source="error")
        try:
            return compute_money_flow(symbol, daily)
        except Exception:
            return MoneyFlowResult(symbol=symbol, data_source="error")


_money_flow_service: Optional[MoneyFlowService] = None


def get_money_flow_service() -> MoneyFlowService:
    global _money_flow_service
    if _money_flow_service is None:
        _money_flow_service = MoneyFlowService()
    return _money_flow_service


def _finite(v: Optional[float], digits: int) -> Optional[float]:
    if v is None or not math.isfinite(v):
        return None
    return round(v, digits)


def window_to_dict(w: FlowWindow) -> dict:
    return {
        "window": w.window,
        "days": w.days,
        "inflow": round(w.inflow, 0),
        "outflow": round(w.outflow, 0),
        "net_flow": round(w.net_flow, 0),
        "dollar_volume": round(w.dollar_volume, 0),
        "flow_ratio": round(w.flow_ratio, 4),
        "zscore": _finite(w.zscore, 2),
        "label": w.label,
        "start_date": w.start_date,
        "end_date": w.end_date,
    }


# ---------------------------------------------------------------------------
# Leaders across a universe
# ---------------------------------------------------------------------------

RANK_BY = ("dollars", "ratio")


def rank_leaders(results: List[MoneyFlowResult], window: str, rank_by: str = "dollars",
                 limit: int = 10) -> Tuple[List[MoneyFlowResult], List[MoneyFlowResult]]:
    """
    Top inflows and top outflows for one window.

    ``dollars`` ranks by net flow in $ (favours the most-traded names);
    ``ratio`` ranks by net flow as a share of dollars traded (favours
    one-sided flow regardless of size).  Only live results count; a name
    appears as an inflow only with positive net flow, and vice versa.
    """
    if window not in WINDOWS:
        raise ValueError(f"window must be one of {list(WINDOWS)}")
    if rank_by not in RANK_BY:
        raise ValueError(f"rank_by must be one of {list(RANK_BY)}")

    def key(r: MoneyFlowResult) -> float:
        w = r.windows[window]
        return w.net_flow if rank_by == "dollars" else w.flow_ratio

    live = [r for r in results if r.data_source == "live" and window in r.windows]
    inflows = sorted((r for r in live if r.windows[window].net_flow > 0), key=key, reverse=True)
    outflows = sorted((r for r in live if r.windows[window].net_flow < 0), key=key)
    return inflows[:limit], outflows[:limit]
