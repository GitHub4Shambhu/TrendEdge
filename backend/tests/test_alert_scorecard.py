"""Tests for the signal-alert scorecard (how past alerts performed)."""

from datetime import datetime, timedelta, timezone

import pytest

from app.services.signal_alerts import AlertEvent, SignalAlertStore, Snapshot, score_events

T0 = datetime(2026, 11, 2, 15, 0, tzinfo=timezone.utc)
_ids = iter(range(1, 10_000))


def _event(symbol, previous, current, price, hours=0) -> AlertEvent:
    return AlertEvent(next(_ids), symbol, previous, current, price, "", T0 + timedelta(hours=hours), False)


def test_open_bullish_call_priced_at_current():
    card = score_events([_event("NVDA", "MIXED", "BULLISH", 100)], {"NVDA": 110})
    [s] = card.signals
    assert (s.direction, s.status, s.exit_price, s.return_pct, s.correct) == ("LONG", "OPEN", 110, 10.0, True)
    assert card.hit_rate == 100.0 and card.avg_return_pct == 10.0


def test_bearish_call_that_falls_is_a_hit():
    [s] = score_events([_event("TSLA", "BULLISH", "BEARISH", 200)], {"TSLA": 180}).signals
    assert s.direction == "SHORT"
    assert s.return_pct == 10.0 and s.correct


def test_signal_closes_at_next_event_price():
    events = [
        _event("AAPL", "NEUTRAL", "BULLISH", 100, hours=0),
        _event("AAPL", "BULLISH", "MIXED", 95, hours=24),
    ]
    card = score_events(events, {"AAPL": 150})  # later rally must not count
    [s] = card.signals  # MIXED is not a call, only an exit
    assert s.status == "CLOSED" and s.exit_price == 95
    assert s.return_pct == -5.0 and not s.correct
    assert card.hits == 0 and card.hit_rate == 0.0


def test_flip_scores_both_legs_and_orders_newest_first():
    events = [
        _event("AMD", "MIXED", "BULLISH", 100, hours=0),
        _event("AMD", "BULLISH", "BEARISH", 120, hours=48),
    ]
    card = score_events(events, {"AMD": 108})
    assert [s.direction for s in card.signals] == ["SHORT", "LONG"]
    short, long_ = card.signals
    assert long_.status == "CLOSED" and long_.return_pct == 20.0
    assert short.status == "OPEN" and short.return_pct == 10.0
    assert card.scored == 2 and card.hits == 2 and card.avg_return_pct == 15.0


def test_other_symbols_do_not_close_a_signal():
    events = [
        _event("NVDA", "MIXED", "BULLISH", 100, hours=0),
        _event("MSFT", "MIXED", "BEARISH", 400, hours=1),
    ]
    card = score_events(events, {"NVDA": 90, "MSFT": 420})
    assert {s.event.symbol: s.status for s in card.signals} == {"NVDA": "OPEN", "MSFT": "OPEN"}
    assert card.hits == 0


def test_unpriced_open_signal_is_reported_not_scored():
    card = score_events([_event("XYZ", "MIXED", "BULLISH", 10)], {})
    assert card.signals == [] and card.unpriced == ["XYZ"]
    assert card.hit_rate is None and card.avg_return_pct is None


def test_empty_history():
    card = score_events([], {})
    assert (card.scored, card.hits, card.hit_rate) == (0, 0, None)


def test_store_latest_prices():
    store = SignalAlertStore(":memory:")
    store.set_watchlist(["NVDA"])
    store.record(Snapshot("NVDA", "BULLISH", 123.45, 2, 0, False), T0)
    assert store.latest_prices() == {"NVDA": 123.45}


async def test_scorecard_endpoint(monkeypatch):
    pytest.importorskip("fastapi")  # CI installs only the service-layer deps
    from app.api import alerts

    store = SignalAlertStore(":memory:")
    store.set_watchlist(["NVDA"])
    store.record(Snapshot("NVDA", "MIXED", 100, 1, 0, False), T0)
    store.record(Snapshot("NVDA", "BULLISH", 100, 2, 0, False), T0 + timedelta(hours=1))
    store.record(Snapshot("NVDA", "BULLISH", 105, 2, 0, False), T0 + timedelta(hours=2))

    class Svc:
        pass

    svc = Svc()
    svc.store = store
    monkeypatch.setattr(alerts, "get_signal_alert_service", lambda: svc)

    async def no_fetch(symbols):
        raise AssertionError("watchlist prices should come from the last check")

    monkeypatch.setattr(alerts, "_fetch_prices", no_fetch)

    resp = await alerts.alert_scorecard()
    assert resp.scored == 1 and resp.hit_rate == 100.0
    [s] = resp.signals
    assert s.event.symbol == "NVDA" and s.status == "OPEN" and s.return_pct == 5.0
