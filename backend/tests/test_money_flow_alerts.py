"""Tests for money flow in watchlist alerts."""

import sqlite3
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from app.services import signal_alerts
from app.services.money_flow import compute_money_flow
from app.services.signal_alerts import (
    AlertEvent,
    FlowContext,
    SignalAlertService,
    SignalAlertStore,
    Snapshot,
    flow_agreement,
    money,
    score_events,
)
from tests.conftest import make_ohlcv, choppy_series

T0 = datetime(2026, 11, 2, 15, 0, tzinfo=timezone.utc)


def flow(label="INFLOW", net=2.4e9, ratio=0.12, z=0.8, session="2026-11-02", session_z=0.5,
         session_net=1.0e9, session_ratio=0.05) -> FlowContext:
    return FlowContext(label, net, ratio, z, session, session_z, session_net, session_ratio)


def snap(symbol="NVDA", consensus="BULLISH", price=100.0, f=None) -> Snapshot:
    return Snapshot(symbol, consensus, price, 2, 0, False, f)


@pytest.fixture
def store():
    s = SignalAlertStore(":memory:")
    s.set_watchlist(["NVDA"])
    return s


# ── Helpers ──────────────────────────────────────────────────

@pytest.mark.parametrize("consensus, label, expected", [
    ("BULLISH", "INFLOW", "agrees"),
    ("BULLISH", "STRONG_INFLOW", "agrees"),
    ("BULLISH", "OUTFLOW", "contradicts"),
    ("BEARISH", "STRONG_OUTFLOW", "agrees"),
    ("BEARISH", "INFLOW", "contradicts"),
    ("BULLISH", "NEUTRAL", None),
    ("MIXED", "INFLOW", None),
    ("NEUTRAL", "OUTFLOW", None),
    ("BULLISH", None, None),
])
def test_flow_agreement(consensus, label, expected):
    assert flow_agreement(consensus, label) == expected


def test_money_format():
    assert money(2.4e9) == "+$2.40B"
    assert money(-340e6) == "-$340M"
    assert money(12.5e9) == "+$12.5B"
    assert money(0) == "$0"


# ── Consensus events carry flow context ─────────────────────

def test_consensus_event_records_flow_and_agreement(store):
    store.record(snap(consensus="MIXED", f=flow()), T0)
    e = store.record(snap(consensus="BULLISH", f=flow(label="INFLOW", net=2.4e9)), T0 + timedelta(hours=1))
    assert e.kind == "consensus" and e.flow_agreement == "agrees"
    assert e.flow_label == "INFLOW" and e.flow_net == 2.4e9
    assert e.message.endswith("· week flow +$2.40B inflow (agrees)")
    [stored] = store.recent_events()
    assert stored == e


def test_contradicting_flow(store):
    store.record(snap(consensus="MIXED"), T0)
    e = store.record(snap(consensus="BULLISH", f=flow(label="STRONG_OUTFLOW", net=-5e9)), T0)
    assert e.flow_agreement == "contradicts"
    assert "week flow -$5.00B strong outflow (contradicts)" in e.message


def test_consensus_event_without_flow_still_fires(store):
    store.record(snap(consensus="MIXED"), T0)
    e = store.record(snap(consensus="BEARISH"), T0)
    assert e is not None and e.flow_label is None and e.flow_agreement is None
    assert "week flow" not in e.message


# ── Unusual flow events ──────────────────────────────────────

def _check_flow(store, session, z, consensus="BULLISH", net=3e9):
    s = snap(consensus=consensus, f=flow(session=session, session_z=z, session_net=net, session_ratio=0.3))
    store.record(s, T0)
    return store.record_flow(s, T0)


def test_first_session_is_baseline_even_if_unusual(store):
    assert _check_flow(store, "2026-11-02", 3.0) is None


def test_fires_when_flow_becomes_unusual(store):
    assert _check_flow(store, "2026-11-02", 0.5) is None
    e = _check_flow(store, "2026-11-03", 2.4)
    assert e.kind == "flow" and e.previous == "NORMAL" and e.current == "UNUSUAL_INFLOW"
    assert e.flow_z == 2.4 and e.flow_agreement is None
    assert e.message.startswith("NVDA unusual money inflow: week net +$3.00B (+30% of volume, +2.4σ")
    assert "through 2026-11-03" in e.message


def test_same_session_evaluated_once(store):
    _check_flow(store, "2026-11-02", 0.0)
    assert _check_flow(store, "2026-11-03", 2.5) is not None
    # Later checks during the same session (every 30 min) don't repeat it
    assert _check_flow(store, "2026-11-03", 2.5) is None
    assert _check_flow(store, "2026-11-03", -3.0) is None


def test_stays_quiet_while_unusual_then_fires_again_after_reset(store):
    _check_flow(store, "2026-11-02", 0.0)
    assert _check_flow(store, "2026-11-03", 2.5) is not None
    assert _check_flow(store, "2026-11-04", 2.8) is None        # still unusual inflow
    assert _check_flow(store, "2026-11-05", 1.0) is None        # back to normal
    assert _check_flow(store, "2026-11-06", 2.1) is not None    # unusual again


def test_switching_side_fires(store):
    _check_flow(store, "2026-11-02", 0.0)
    _check_flow(store, "2026-11-03", 2.5)
    e = _check_flow(store, "2026-11-04", -2.2, net=-1e9)
    assert e.previous == "UNUSUAL_INFLOW" and e.current == "UNUSUAL_OUTFLOW"
    assert "unusual money outflow" in e.message


@pytest.mark.parametrize("f", [None, flow(session=None), flow(session_z=None)])
def test_missing_flow_is_ignored(store, f):
    s = snap(f=f)
    store.record(s, T0)
    assert store.record_flow(s, T0) is None


def test_removing_symbol_resets_flow_baseline(store):
    _check_flow(store, "2026-11-02", 0.0)
    store.set_watchlist([])
    store.set_watchlist(["NVDA"])
    # Re-added: the next session is a fresh baseline, not an alert
    assert _check_flow(store, "2026-11-03", 2.5) is None


# ── Scorecard ignores flow events, splits calls by flow ─────

_ids = iter(range(1, 10_000))


def _event(symbol, previous, current, price, hours, kind="consensus", agreement=None):
    return AlertEvent(next(_ids), symbol, previous, current, price, "", T0 + timedelta(hours=hours),
                      False, kind, None, None, None, None, agreement)


def test_flow_events_do_not_close_calls():
    events = [
        _event("NVDA", "MIXED", "BULLISH", 100, 0),
        _event("NVDA", "NORMAL", "UNUSUAL_OUTFLOW", 90, 1, kind="flow"),
    ]
    card = score_events(events, {"NVDA": 110})
    [s] = card.signals
    assert s.status == "OPEN" and s.exit_price == 110 and s.return_pct == 10.0


def test_scorecard_splits_by_flow_agreement():
    events = [
        _event("AAA", "MIXED", "BULLISH", 100, 0, agreement="agrees"),       # +10% hit
        _event("BBB", "MIXED", "BULLISH", 100, 0, agreement="agrees"),       # -5% miss
        _event("CCC", "MIXED", "BEARISH", 100, 0, agreement="contradicts"),  # price up: miss
        _event("DDD", "MIXED", "BULLISH", 100, 0),                           # no flow: hit
    ]
    card = score_events(events, {"AAA": 110, "BBB": 95, "CCC": 104, "DDD": 101})
    assert card.scored == 4
    assert card.by_flow["agrees"].scored == 2 and card.by_flow["agrees"].hits == 1
    assert card.by_flow["agrees"].hit_rate == 50.0 and card.by_flow["agrees"].avg_return_pct == 2.5
    assert card.by_flow["contradicts"].scored == 1 and card.by_flow["contradicts"].hit_rate == 0.0
    assert card.by_flow["no_flow"].scored == 1 and card.by_flow["no_flow"].hits == 1


def test_scorecard_split_empty():
    card = score_events([], {})
    assert all(v.scored == 0 and v.hit_rate is None for v in card.by_flow.values())


def test_recent_events_filters_by_kind(store):
    _check_flow(store, "2026-11-02", 0.0, consensus="MIXED")
    _check_flow(store, "2026-11-03", 2.5, consensus="BULLISH")
    assert [e.kind for e in store.recent_events()] == ["flow", "consensus"]
    assert [e.kind for e in store.recent_events(kind="consensus")] == ["consensus"]
    assert [e.kind for e in store.recent_events(kind="flow")] == ["flow"]


# ── Upgrading an existing database ───────────────────────────

OLD_SCHEMA = """
CREATE TABLE watchlist (symbol TEXT PRIMARY KEY, position INTEGER NOT NULL,
                        alerts_enabled INTEGER NOT NULL DEFAULT 1);
CREATE TABLE signal_state (symbol TEXT PRIMARY KEY, consensus TEXT NOT NULL,
                           price REAL NOT NULL, checked_at TEXT NOT NULL);
CREATE TABLE alert_events (id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT NOT NULL,
                           previous TEXT NOT NULL, current TEXT NOT NULL, price REAL NOT NULL,
                           message TEXT NOT NULL, created_at TEXT NOT NULL,
                           notified INTEGER NOT NULL DEFAULT 0);
"""


def test_old_database_is_upgraded_in_place(tmp_path):
    db = tmp_path / "old.db"
    conn = sqlite3.connect(db)
    conn.executescript(OLD_SCHEMA)
    conn.execute("INSERT INTO watchlist VALUES ('NVDA', 0, 0)")
    conn.execute("INSERT INTO signal_state VALUES ('NVDA', 'BULLISH', 100.0, ?)", (T0.isoformat(),))
    conn.execute(
        "INSERT INTO alert_events (symbol, previous, current, price, message, created_at, notified) "
        "VALUES ('NVDA', 'MIXED', 'BULLISH', 100.0, 'old alert', ?, 1)", (T0.isoformat(),)
    )
    conn.commit()
    conn.close()

    store = SignalAlertStore(str(db))
    # Existing data is kept, including the muted alert toggle
    assert store.get_watchlist() == [{"symbol": "NVDA", "alerts_enabled": False}]
    assert store.last_consensus("NVDA") == "BULLISH"
    [old] = store.recent_events()
    assert old.message == "old alert" and old.notified and old.kind == "consensus"
    assert old.flow_label is None and old.flow_agreement is None
    # Old alerts still score; new behaviour works on the upgraded database
    assert score_events([old], {"NVDA": 110}).scored == 1
    store.set_alerts_enabled("NVDA", True)
    assert _check_flow(store, "2026-11-02", 0.0) is None
    assert _check_flow(store, "2026-11-03", 2.5).kind == "flow"

    # Opening again is a no-op
    SignalAlertStore(str(db))


# ── Service check and webhook ────────────────────────────────

async def test_check_emits_consensus_and_flow_events_and_webhook(monkeypatch):
    posted = []

    class FakeResponse:
        def raise_for_status(self):
            pass

    class FakeClient:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def post(self, url, json):
            posted.append(json["text"])
            return FakeResponse()

    monkeypatch.setattr(signal_alerts.httpx, "AsyncClient", FakeClient)
    service = SignalAlertService(SignalAlertStore(":memory:"), "https://hooks.example/x")
    service.store.set_watchlist(["NVDA"])
    snaps = {"NVDA": snap(consensus="MIXED", f=flow(session="2026-11-02", session_z=0.1))}

    async def analyze(symbol):
        return snaps[symbol]

    assert await service.check(analyze) == []           # baselines
    snaps["NVDA"] = snap(consensus="BULLISH", f=flow(session="2026-11-03", session_z=2.6))
    events = await service.check(analyze)
    assert [e.kind for e in events] == ["consensus", "flow"]
    [text] = posted
    assert "• NVDA consensus MIXED → BULLISH" in text and "(agrees)" in text
    assert "💧 NVDA unusual money inflow" in text
    assert all(e.notified for e in service.store.recent_events())


# ── Completed-session flow from the money flow service ───────

def test_completed_week_excludes_unfinished_session():
    from zoneinfo import ZoneInfo

    df = make_ohlcv(choppy_series(250), volume_noise=0.3)   # last bar 2024-12-31
    during = compute_money_flow("X", df, now=datetime(2024, 12, 31, 11, 0, tzinfo=ZoneInfo("America/New_York")))
    after = compute_money_flow("X", df, now=datetime(2024, 12, 31, 17, 0, tzinfo=ZoneInfo("America/New_York")))
    assert during.session_in_progress and during.completed_session == "2024-12-30"
    assert not after.session_in_progress and after.completed_session == "2024-12-31"
    # After the close the completed week is the current week
    assert after.completed_week.net_flow == pytest.approx(after.windows["week"].net_flow)
    # During the session it is the week ending the previous day
    earlier = compute_money_flow("X", df.iloc[:-1])
    assert during.completed_week.net_flow == pytest.approx(earlier.windows["week"].net_flow)


# ── API adapter ──────────────────────────────────────────────

class TestAnalyzeSnapshot:
    @pytest.fixture(autouse=True)
    def _needs_fastapi(self):
        pytest.importorskip("fastapi")

    async def test_snapshot_includes_flow(self, market):
        from app.api.alerts import analyze_snapshot

        market.set_closes("NVDA", choppy_series(250), volume_noise=0.2)
        s = await analyze_snapshot("NVDA")
        assert s is not None and s.flow is not None
        assert s.flow.label in {"STRONG_INFLOW", "INFLOW", "NEUTRAL", "OUTFLOW", "STRONG_OUTFLOW"}
        assert s.flow.session == "2024-12-31" and s.flow.session_zscore is not None

    async def test_flow_failure_does_not_block_snapshot(self, market, monkeypatch):
        from app.api import alerts

        market.set_closes("NVDA", choppy_series(250))

        class Broken:
            async def analyze(self, symbol):
                raise RuntimeError("flow down")

        monkeypatch.setattr(alerts, "get_money_flow_service", lambda: Broken())
        s = await alerts.analyze_snapshot("NVDA")
        assert s is not None and s.flow is None

    async def test_scorecard_endpoint_reports_split(self, monkeypatch):
        from app.api import alerts

        store = SignalAlertStore(":memory:")
        store.set_watchlist(["NVDA"])
        store.record(snap(consensus="MIXED", price=100), T0)
        store.record(snap(consensus="BULLISH", price=100, f=flow()), T0 + timedelta(hours=1))

        class Svc:
            pass

        svc = Svc()
        svc.store = store
        monkeypatch.setattr(alerts, "get_signal_alert_service", lambda: svc)
        store.record(snap(consensus="BULLISH", price=110, f=flow()), T0 + timedelta(hours=2))

        resp = await alerts.alert_scorecard()
        assert resp.scored == 1
        assert resp.by_flow["agrees"].scored == 1 and resp.by_flow["agrees"].hit_rate == 100.0
        assert resp.signals[0].event.flow_agreement == "agrees"
