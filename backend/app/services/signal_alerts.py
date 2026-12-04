"""
TrendEdge Backend - Watchlist Persistence & Signal-Change Alerts

Keeps the watchlist on the server (SQLite, stdlib only) so a background job
can re-score it on a schedule.  Each check compares every symbol's
multi-engine consensus with the last one stored; a change becomes an alert
event and is optionally posted to a Slack/Discord-compatible webhook.

Rules:
* The first observation of a symbol only records a baseline — no event.
* Results built from mocked (stale) data are ignored entirely, so a yfinance
  outage can never fake a signal flip.

Money flow:
* Each consensus change also records the week's estimated money flow and
  whether it agrees with the new signal (inflow for BULLISH, outflow for
  BEARISH) or contradicts it.
* A separate, informational ``flow`` alert fires when a symbol's week flow
  becomes unusual (|z| >= 2 against its past year), judged on completed
  sessions only so it fires at most once per session.  Flow alerts are not
  scored as calls: a backtest over 73 tickers showed no standalone edge.
"""

from __future__ import annotations

import sqlite3
import threading
from dataclasses import dataclass, field
from datetime import datetime, time, timezone
from pathlib import Path
from typing import Awaitable, Callable, Dict, List, Optional
from zoneinfo import ZoneInfo

import httpx

WATCHLIST_MAX = 25
_ET = ZoneInfo("America/New_York")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS watchlist (
    symbol         TEXT PRIMARY KEY,
    position       INTEGER NOT NULL,
    alerts_enabled INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS signal_state (
    symbol     TEXT PRIMARY KEY,
    consensus  TEXT NOT NULL,
    price      REAL NOT NULL,
    checked_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS alert_events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol     TEXT NOT NULL,
    previous   TEXT NOT NULL,
    current    TEXT NOT NULL,
    price      REAL NOT NULL,
    message    TEXT NOT NULL,
    created_at TEXT NOT NULL,
    notified   INTEGER NOT NULL DEFAULT 0
);
"""

# Columns added after the first release; created in place on older databases
_ADDED_COLUMNS = {
    "alert_events": [
        ("kind", "TEXT NOT NULL DEFAULT 'consensus'"),
        ("flow_label", "TEXT"),
        ("flow_net", "REAL"),
        ("flow_ratio", "REAL"),
        ("flow_z", "REAL"),
        ("flow_agreement", "TEXT"),
    ],
    "signal_state": [
        ("flow_session", "TEXT"),       # last completed session evaluated for flow
        ("flow_unusual", "INTEGER"),    # -1 unusual outflow, 0 normal, +1 unusual inflow
    ],
}

UNUSUAL_Z = 2.0


@dataclass
class FlowContext:
    """Week money flow for one symbol, as the alert check needs it."""
    label: str                         # current week label (may include today so far)
    net_flow: float
    flow_ratio: float
    zscore: Optional[float]
    session: Optional[str] = None      # last completed session, YYYY-MM-DD
    session_zscore: Optional[float] = None   # week z-score through that session
    session_net_flow: float = 0.0
    session_flow_ratio: float = 0.0


@dataclass
class Snapshot:
    """What the alert check needs from one multi-engine analysis."""
    symbol: str
    consensus: str
    price: float
    buy_votes: int
    sell_votes: int
    stale: bool
    flow: Optional[FlowContext] = None


@dataclass
class AlertEvent:
    id: int
    symbol: str
    previous: str
    current: str
    price: float
    message: str
    created_at: datetime
    notified: bool
    kind: str = "consensus"            # consensus / flow
    flow_label: Optional[str] = None
    flow_net: Optional[float] = None
    flow_ratio: Optional[float] = None
    flow_z: Optional[float] = None
    flow_agreement: Optional[str] = None   # agrees / contradicts / None


@dataclass
class ScoredSignal:
    """How one directional alert has played out since it fired."""
    event: AlertEvent
    direction: str          # LONG for BULLISH, SHORT for BEARISH
    exit_price: float
    status: str             # OPEN (still the latest signal) or CLOSED (superseded)
    return_pct: float       # direction-adjusted: positive means the call was right
    correct: bool


@dataclass
class ScoreSummary:
    scored: int
    hits: int
    hit_rate: Optional[float]
    avg_return_pct: Optional[float]


@dataclass
class Scorecard:
    signals: List[ScoredSignal]
    scored: int
    hits: int
    hit_rate: Optional[float]
    avg_return_pct: Optional[float]
    unpriced: List[str]
    # Calls split by whether money flow agreed when they fired:
    # "agrees", "contradicts" and "no_flow" (neutral flow or not recorded)
    by_flow: Dict[str, ScoreSummary] = field(default_factory=dict)


_DIRECTION = {"BULLISH": ("LONG", 1), "BEARISH": ("SHORT", -1)}


def _summary(signals: List["ScoredSignal"]) -> ScoreSummary:
    n = len(signals)
    hits = sum(s.correct for s in signals)
    return ScoreSummary(
        scored=n,
        hits=hits,
        hit_rate=round(hits / n * 100, 1) if n else None,
        avg_return_pct=round(sum(s.return_pct for s in signals) / n, 2) if n else None,
    )


def flow_side(label: Optional[str]) -> int:
    """+1 for an inflow label, -1 for outflow, 0 for neutral / unknown."""
    if not label:
        return 0
    if label.endswith("INFLOW"):
        return 1
    if label.endswith("OUTFLOW"):
        return -1
    return 0


def flow_agreement(consensus: str, label: Optional[str]) -> Optional[str]:
    """Does the week's money flow back a directional consensus?"""
    if consensus not in _DIRECTION:
        return None
    side = flow_side(label)
    if side == 0:
        return None
    return "agrees" if side == _DIRECTION[consensus][1] else "contradicts"


def money(value: float) -> str:
    """Compact signed dollars: +$1.24B, -$340M."""
    abs_v = abs(value)
    for div, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs_v >= div:
            scaled = abs_v / div
            digits = 0 if scaled >= 100 else 1 if scaled >= 10 else 2
            return f"{'+' if value > 0 else '-'}${scaled:.{digits}f}{suffix}"
    return f"{'+' if value > 0 else '-' if value < 0 else ''}${abs_v:.0f}"


def _label_words(label: str) -> str:
    return label.replace("_", " ").lower()


def score_events(events: List[AlertEvent], current_prices: Dict[str, float]) -> Scorecard:
    """
    Score each BULLISH/BEARISH alert.

    A signal stays active until the next event for the same symbol; its exit
    price is that event's price (CLOSED), or the current price if nothing has
    superseded it yet (OPEN).  MIXED/NEUTRAL events are not calls, so they are
    only used as exits.  Money flow events are informational and ignored
    entirely: they must not close a call.
    """
    ordered = sorted((e for e in events if e.kind == "consensus"), key=lambda e: (e.created_at, e.id))
    next_price: Dict[int, float] = {}
    last_by_symbol: Dict[str, AlertEvent] = {}
    for e in ordered:
        prev = last_by_symbol.get(e.symbol)
        if prev is not None:
            next_price[prev.id] = e.price
        last_by_symbol[e.symbol] = e

    signals: List[ScoredSignal] = []
    unpriced: List[str] = []
    for e in ordered:
        if e.current not in _DIRECTION or e.price <= 0:
            continue
        direction, sign = _DIRECTION[e.current]
        if e.id in next_price:
            exit_price, status = next_price[e.id], "CLOSED"
        elif current_prices.get(e.symbol, 0) > 0:
            exit_price, status = current_prices[e.symbol], "OPEN"
        else:
            if e.symbol not in unpriced:
                unpriced.append(e.symbol)
            continue
        ret = sign * (exit_price / e.price - 1) * 100
        signals.append(ScoredSignal(e, direction, exit_price, status, round(ret, 2), ret > 0))

    signals.reverse()  # newest first, like the event feed
    total = _summary(signals)
    by_flow = {
        key: _summary([s for s in signals if (s.event.flow_agreement or "no_flow") == key])
        for key in ("agrees", "contradicts", "no_flow")
    }
    return Scorecard(
        signals=signals,
        scored=total.scored,
        hits=total.hits,
        hit_rate=total.hit_rate,
        avg_return_pct=total.avg_return_pct,
        unpriced=unpriced,
        by_flow=by_flow,
    )


Analyzer = Callable[[str], Awaitable[Optional[Snapshot]]]


def is_market_open(now: Optional[datetime] = None) -> bool:
    """Regular US session, Mon–Fri 09:30–16:00 ET (exchange holidays not excluded)."""
    now = (now or datetime.now(_ET)).astimezone(_ET)
    return now.weekday() < 5 and time(9, 30) <= now.time() <= time(16, 0)


class SignalAlertStore:
    """SQLite-backed watchlist, last-seen signals and alert history."""

    def __init__(self, db_path: str):
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._migrate()

    def _migrate(self) -> None:
        """Add columns introduced after a database was created (keeps its data)."""
        with self._conn:
            for table, columns in _ADDED_COLUMNS.items():
                have = {r["name"] for r in self._conn.execute(f"PRAGMA table_info({table})")}
                for name, decl in columns:
                    if name not in have:
                        self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")

    # ── Watchlist ────────────────────────────────────────────

    def get_watchlist(self) -> List[Dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT symbol, alerts_enabled FROM watchlist ORDER BY position"
            ).fetchall()
        return [{"symbol": r["symbol"], "alerts_enabled": bool(r["alerts_enabled"])} for r in rows]

    def set_watchlist(self, symbols: List[str]) -> List[Dict]:
        """Replace the list, keeping each surviving symbol's alert toggle."""
        clean = list(dict.fromkeys(s.strip().upper() for s in symbols if s.strip()))
        if len(clean) > WATCHLIST_MAX:
            raise ValueError(f"Maximum {WATCHLIST_MAX} symbols allowed")
        with self._lock, self._conn:
            enabled = {
                r["symbol"]: r["alerts_enabled"]
                for r in self._conn.execute("SELECT symbol, alerts_enabled FROM watchlist")
            }
            self._conn.execute("DELETE FROM watchlist")
            self._conn.executemany(
                "INSERT INTO watchlist (symbol, position, alerts_enabled) VALUES (?, ?, ?)",
                [(s, i, enabled.get(s, 1)) for i, s in enumerate(clean)],
            )
            # Forget baselines of removed symbols so re-adding one starts fresh
            self._conn.execute(
                "DELETE FROM signal_state WHERE symbol NOT IN (SELECT symbol FROM watchlist)"
            )
        return self.get_watchlist()

    def set_alerts_enabled(self, symbol: str, enabled: bool) -> bool:
        """Toggle alerts for one symbol; False if it is not on the watchlist."""
        with self._lock, self._conn:
            cur = self._conn.execute(
                "UPDATE watchlist SET alerts_enabled = ? WHERE symbol = ?",
                (int(enabled), symbol.strip().upper()),
            )
        return cur.rowcount > 0

    # ── Signal state & events ────────────────────────────────

    def last_consensus(self, symbol: str) -> Optional[str]:
        with self._lock:
            row = self._conn.execute(
                "SELECT consensus FROM signal_state WHERE symbol = ?", (symbol,)
            ).fetchone()
        return row["consensus"] if row else None

    def record(self, snap: Snapshot, now: datetime) -> Optional[AlertEvent]:
        """Store the latest consensus; return an event if it changed."""
        previous = self.last_consensus(snap.symbol)
        flow = snap.flow
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO signal_state (symbol, consensus, price, checked_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(symbol) DO UPDATE SET consensus = excluded.consensus, "
                "price = excluded.price, checked_at = excluded.checked_at",
                (snap.symbol, snap.consensus, snap.price, now.isoformat()),
            )
            if previous is None or previous == snap.consensus:
                return None
            message = (
                f"{snap.symbol} consensus {previous} → {snap.consensus} at ${snap.price:,.2f} "
                f"({snap.buy_votes} BUY / {snap.sell_votes} SELL)"
            )
            agreement = flow_agreement(snap.consensus, flow.label) if flow else None
            if flow:
                message += f" · week flow {money(flow.net_flow)} {_label_words(flow.label)}"
                if agreement:
                    message += f" ({agreement})"
            values = (
                snap.symbol, previous, snap.consensus, snap.price, message, now.isoformat(), "consensus",
                flow.label if flow else None,
                flow.net_flow if flow else None,
                flow.flow_ratio if flow else None,
                flow.zscore if flow else None,
                agreement,
            )
            cur = self._conn.execute(
                "INSERT INTO alert_events (symbol, previous, current, price, message, created_at, kind, "
                "flow_label, flow_net, flow_ratio, flow_z, flow_agreement) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                values,
            )
        return AlertEvent(cur.lastrowid, snap.symbol, previous, snap.consensus, snap.price,
                          message, now, False, *values[6:])

    def record_flow(self, snap: Snapshot, now: datetime) -> Optional[AlertEvent]:
        """
        Track whether the week's flow through the last completed session is
        unusual; return an event when it becomes unusual (or switches side).

        Evaluated once per completed session.  The first session seen for a
        symbol only records a baseline.  Call after ``record`` so the
        symbol's state row exists.
        """
        flow = snap.flow
        if flow is None or flow.session is None or flow.session_zscore is None:
            return None
        z = flow.session_zscore
        state = (1 if z > 0 else -1) if abs(z) >= UNUSUAL_Z else 0
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT flow_session, flow_unusual FROM signal_state WHERE symbol = ?", (snap.symbol,)
            ).fetchone()
            if row is None or row["flow_session"] == flow.session:
                return None
            self._conn.execute(
                "UPDATE signal_state SET flow_session = ?, flow_unusual = ? WHERE symbol = ?",
                (flow.session, state, snap.symbol),
            )
            previous_state = row["flow_unusual"]
            if row["flow_session"] is None or state == 0 or state == previous_state:
                return None
            word = "inflow" if state > 0 else "outflow"
            current = f"UNUSUAL_{word.upper()}"
            previous = {1: "UNUSUAL_INFLOW", -1: "UNUSUAL_OUTFLOW"}.get(previous_state, "NORMAL")
            message = (
                f"{snap.symbol} unusual money {word}: week net {money(flow.session_net_flow)} "
                f"({flow.session_flow_ratio * 100:+.0f}% of volume, {z:+.1f}σ vs past year) "
                f"through {flow.session} · ${snap.price:,.2f}"
            )
            values = (
                snap.symbol, previous, current, snap.price, message, now.isoformat(), "flow",
                current, flow.session_net_flow, flow.session_flow_ratio, z, None,
            )
            cur = self._conn.execute(
                "INSERT INTO alert_events (symbol, previous, current, price, message, created_at, kind, "
                "flow_label, flow_net, flow_ratio, flow_z, flow_agreement) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                values,
            )
        return AlertEvent(cur.lastrowid, snap.symbol, previous, current, snap.price,
                          message, now, False, *values[6:])

    def mark_notified(self, event_ids: List[int]) -> None:
        if not event_ids:
            return
        with self._lock, self._conn:
            self._conn.executemany(
                "UPDATE alert_events SET notified = 1 WHERE id = ?", [(i,) for i in event_ids]
            )

    def latest_prices(self) -> Dict[str, float]:
        """Price seen by the most recent check for each watchlist symbol."""
        with self._lock:
            rows = self._conn.execute("SELECT symbol, price FROM signal_state").fetchall()
        return {r["symbol"]: r["price"] for r in rows}

    def recent_events(self, limit: int = 20, kind: Optional[str] = None) -> List[AlertEvent]:
        """Newest first; ``kind`` limits to consensus or flow events."""
        with self._lock:
            if kind is None:
                rows = self._conn.execute(
                    "SELECT * FROM alert_events ORDER BY id DESC LIMIT ?", (limit,)
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM alert_events WHERE kind = ? ORDER BY id DESC LIMIT ?", (kind, limit)
                ).fetchall()
        return [
            AlertEvent(r["id"], r["symbol"], r["previous"], r["current"], r["price"],
                       r["message"], datetime.fromisoformat(r["created_at"]), bool(r["notified"]),
                       r["kind"], r["flow_label"], r["flow_net"], r["flow_ratio"], r["flow_z"],
                       r["flow_agreement"])
            for r in rows
        ]


class SignalAlertService:
    """Runs the watchlist check and delivers new events."""

    def __init__(self, store: SignalAlertStore, webhook_url: str = ""):
        self.store = store
        self.webhook_url = webhook_url
        self.last_run: Optional[datetime] = None
        self._running = threading.Lock()

    async def check(self, analyze: Analyzer) -> List[AlertEvent]:
        """Score every alert-enabled symbol and return the new events."""
        if not self._running.acquire(blocking=False):
            return []  # a check is already in flight
        try:
            symbols = [w["symbol"] for w in self.store.get_watchlist() if w["alerts_enabled"]]
            events: List[AlertEvent] = []
            for symbol in symbols:
                try:
                    snap = await analyze(symbol)
                except Exception as exc:  # one bad ticker must not stop the run
                    print(f"⚠️ alert check failed for {symbol}: {exc}")
                    continue
                if snap is None or snap.stale:
                    continue
                now = datetime.now(timezone.utc)
                event = self.store.record(snap, now)
                if event:
                    events.append(event)
                flow_event = self.store.record_flow(snap, now)
                if flow_event:
                    events.append(flow_event)
            self.last_run = datetime.now(timezone.utc)
            if events:
                await self._notify(events)
            return events
        finally:
            self._running.release()

    async def _notify(self, events: List[AlertEvent]) -> None:
        if not self.webhook_url:
            return
        text = "📈 TrendEdge signal changes\n" + "\n".join(
            f"{'💧' if e.kind == 'flow' else '•'} {e.message}" for e in events
        )
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                # "text" is read by Slack, "content" by Discord
                resp = await client.post(self.webhook_url, json={"text": text, "content": text})
                resp.raise_for_status()
        except httpx.HTTPError as exc:
            print(f"⚠️ alert webhook failed: {exc}")
            return
        self.store.mark_notified([e.id for e in events])


_service: Optional[SignalAlertService] = None


def get_signal_alert_service() -> SignalAlertService:
    global _service
    if _service is None:
        from app.core.config import get_settings

        settings = get_settings()
        _service = SignalAlertService(SignalAlertStore(settings.alerts_db_path),
                                      settings.alert_webhook_url)
    return _service
