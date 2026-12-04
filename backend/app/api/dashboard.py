"""
TrendEdge Backend - Dashboard API Routes

Provides endpoints for the main dashboard functionality.
All endpoints return typed responses for client type safety.
"""

import math
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from fastapi import APIRouter, HTTPException, Query

import asyncio

from app.schemas.momentum import (
    AssetType,
    DashboardResponse,
    MomentumScore,
    SignalType,
    TopOpportunity,
    BacktestRequest,
    BacktestResponse,
    TradeResult,
    DailySnapshotResult,
    MaxRiskScoreResult,
    MaxRiskPortfolioResponse,
    MaxRiskRegimeResult,
    InstitutionalMomentumResult,
    InstitutionalPortfolioResponse,
    MarketRegimeResult,
    SentimentMetricDetail,
    MarketSentimentResponse,
    MarketCapCategory,
    MarketCapMomentumResponse,
    SymbolLookupResponse,
    WatchlistItem,
    WatchlistResponse,
    SectorPerformance,
    SectorRotationResponse,
    PerformanceRowResult,
    PerformanceComparisonResponse,
    MoneyFlowResponse,
    MoneyFlowBatchResponse,
    MoneyFlowLeader,
    MoneyFlowLeadersResponse,
)
from app.services.momentum_service import get_momentum_service
from app.services.sentiment_service import get_sentiment_service
from app.services.advanced_momentum import get_momentum_algorithm, MomentumFactors
from app.services.stock_universe import get_quick_scan_universe, get_sector_etfs, SECTOR_SPDRS
from app.services.backtesting import get_backtesting_engine, BacktestConfig
from app.services.max_risk_momentum import get_max_risk_engine, MaxRiskFactors, RegimeData
from app.services.institutional_momentum import get_institutional_engine, InstitutionalFactors, MarketRegimeData
from app.services.market_sentiment import get_sentiment_engine, SentimentResult, SentimentMetric
from app.services.performance_comparison import get_performance_service, PerformanceRow
from app.services.market_cap_universe import get_market_cap_service, MarketCapTier, TIER_ORDER, TIER_LABELS

router = APIRouter(prefix="/dashboard", tags=["Dashboard"])


def _factors_to_momentum_score(factors: MomentumFactors) -> MomentumScore:
    """Convert MomentumFactors to MomentumScore schema."""
    signal_map = {"BUY": SignalType.BUY, "SELL": SignalType.SELL, "HOLD": SignalType.HOLD}
    
    return MomentumScore(
        symbol=factors.symbol,
        asset_type=AssetType.STOCK,
        score=round(factors.composite_score, 4),
        signal=signal_map.get(factors.signal, SignalType.HOLD),
        confidence=round(factors.ml_confidence, 4),
        price=round(factors.price, 2),
        price_change_pct=round(factors.price_change, 2),
        volume_ratio=round(factors.volume_ratio, 2),
        sentiment_score=None,  # Will be added when sentiment is integrated
        updated_at=factors.timestamp,
    )


def _create_opportunity_from_factors(rank: int, factors: MomentumFactors) -> TopOpportunity:
    """Create a TopOpportunity from MomentumFactors."""
    momentum = _factors_to_momentum_score(factors)
    
    # Generate detailed reason based on multiple factors
    reasons = []
    
    # Momentum strength
    if factors.composite_score > 0.4:
        reasons.append("Strong bullish momentum")
    elif factors.composite_score > 0.2:
        reasons.append("Bullish momentum")
    elif factors.composite_score < -0.4:
        reasons.append("Strong bearish momentum")
    elif factors.composite_score < -0.2:
        reasons.append("Bearish momentum")
    
    # Technical factors
    if factors.technicals.rsi_14 < 35:
        reasons.append("oversold RSI")
    elif factors.technicals.rsi_14 > 65:
        reasons.append("overbought RSI")
    
    if factors.technicals.macd_histogram > 0:
        reasons.append("MACD bullish")
    
    if factors.technicals.sma_20_distance > 2:
        reasons.append("above 20-day MA")
    elif factors.technicals.sma_20_distance < -2:
        reasons.append("below 20-day MA")
    
    # Volume
    if factors.volume_ratio > 2.0:
        reasons.append("very high volume")
    elif factors.volume_ratio > 1.5:
        reasons.append("high volume")
    
    # ML confidence
    if factors.ml_confidence > 0.7:
        reasons.append(f"high AI confidence ({factors.ml_confidence:.0%})")
    
    # ADX trend strength
    if factors.technicals.adx > 30:
        reasons.append("strong trend")
    
    reason = ", ".join(reasons) if reasons else "Neutral signals"
    
    # Risk assessment
    risk_factors = 0
    if factors.technicals.atr_percent > 4:
        risk_factors += 1  # High volatility
    if factors.technicals.rsi_14 > 70 or factors.technicals.rsi_14 < 30:
        risk_factors += 1  # Extreme RSI
    if factors.ml_confidence < 0.5:
        risk_factors += 1  # Low confidence
    if abs(factors.roc_5d) > 10:
        risk_factors += 1  # Large recent move
    
    if risk_factors <= 1 and factors.ml_confidence > 0.6:
        risk_level = "low"
    elif risk_factors <= 2:
        risk_level = "medium"
    else:
        risk_level = "high"
    
    # Calculate price targets
    target_price = None
    stop_loss = None
    
    if factors.signal == "BUY":
        # Target: Based on ATR and momentum strength
        target_pct = 3 + (factors.composite_score * 5) + (factors.technicals.adx / 20)
        target_price = round(factors.price * (1 + target_pct / 100), 2)
        
        # Stop loss: Based on ATR
        stop_pct = max(2, factors.technicals.atr_percent * 1.5)
        stop_loss = round(factors.price * (1 - stop_pct / 100), 2)
    elif factors.signal == "SELL":
        target_pct = 3 + (abs(factors.composite_score) * 5)
        target_price = round(factors.price * (1 - target_pct / 100), 2)
        stop_loss = round(factors.price * (1 + factors.technicals.atr_percent * 1.5 / 100), 2)
    
    return TopOpportunity(
        rank=rank,
        momentum=momentum,
        reason=reason.capitalize(),
        risk_level=risk_level,
        target_price=target_price,
        stop_loss=stop_loss,
    )


# Legacy function for backward compatibility
def _create_opportunity(rank: int, momentum: MomentumScore) -> TopOpportunity:
    """Create a TopOpportunity from a MomentumScore."""
    # Generate reason based on metrics
    reasons = []
    if momentum.score > 0.3:
        reasons.append("Strong bullish momentum")
    elif momentum.score > 0.1:
        reasons.append("Moderate bullish momentum")
    elif momentum.score < -0.3:
        reasons.append("Strong bearish momentum")
    elif momentum.score < -0.1:
        reasons.append("Moderate bearish momentum")

    if momentum.volume_ratio > 1.5:
        reasons.append("high volume surge")
    if momentum.sentiment_score and momentum.sentiment_score > 0.3:
        reasons.append("positive social sentiment")

    reason = ", ".join(reasons) if reasons else "Neutral momentum"

    # Determine risk level
    if abs(momentum.score) > 0.5 and momentum.confidence > 0.7:
        risk_level = "low"
    elif abs(momentum.score) > 0.3:
        risk_level = "medium"
    else:
        risk_level = "high"

    # Calculate targets (simplified)
    target_price = None
    stop_loss = None
    if momentum.signal.value == "buy":
        target_price = round(momentum.price * 1.05, 2)  # 5% target
        stop_loss = round(momentum.price * 0.97, 2)  # 3% stop
    elif momentum.signal.value == "sell":
        target_price = round(momentum.price * 0.95, 2)
        stop_loss = round(momentum.price * 1.03, 2)

    return TopOpportunity(
        rank=rank,
        momentum=momentum,
        reason=reason.capitalize(),
        risk_level=risk_level,
        target_price=target_price,
        stop_loss=stop_loss,
    )


def _data_source_for(engine, symbols) -> str:
    """'stale' only if a symbol actually returned fell back to mock data.

    Engines are shared singletons whose _mock_symbols accumulates across all
    requests (delisted tickers, typo lookups), so checking the whole set would
    flag unrelated responses as stale.
    """
    return "stale" if engine._mock_symbols & set(symbols) else "live"


@router.get("/", response_model=DashboardResponse)
async def get_dashboard(use_advanced: bool = Query(True, description="Use advanced AI algorithm")):
    """
    Get the main dashboard data with top opportunities.
    
    Returns top stocks, ETFs, and options ranked by momentum score.
    Uses advanced AI-based momentum algorithm for real market scanning.
    """
    sentiment_service = get_sentiment_service()
    
    if use_advanced:
        # Use advanced AI momentum algorithm
        algorithm = get_momentum_algorithm()
        
        # Scan stocks
        stock_symbols = get_quick_scan_universe()[:30]  # Top 30 for speed
        stock_factors = await algorithm.scan_universe(stock_symbols)
        
        # Filter for BUY signals and take top 5
        buy_stocks = [f for f in stock_factors if f.signal == "BUY"][:5]
        top_stocks = [
            _create_opportunity_from_factors(i + 1, factors)
            for i, factors in enumerate(buy_stocks)
        ]
        
        # Scan ETFs
        etf_symbols = get_sector_etfs()
        etf_factors = await algorithm.scan_universe(etf_symbols)
        buy_etfs = [f for f in etf_factors if f.signal == "BUY"][:5]
        top_etfs = [
            _create_opportunity_from_factors(i + 1, factors)
            for i, factors in enumerate(buy_etfs)
        ]
        
        # If no BUY signals, show top momentum (even HOLD)
        if not top_stocks and stock_factors:
            top_stocks = [
                _create_opportunity_from_factors(i + 1, factors)
                for i, factors in enumerate(stock_factors[:5])
            ]
        
        if not top_etfs and etf_factors:
            top_etfs = [
                _create_opportunity_from_factors(i + 1, factors)
                for i, factors in enumerate(etf_factors[:5])
            ]
    else:
        # Fallback to legacy service
        momentum_service = get_momentum_service()
        default_stocks = ["AAPL", "MSFT", "GOOGL", "AMZN", "NVDA", "META", "TSLA", "AMD", "NFLX", "CRM"]
        default_etfs = ["SPY", "QQQ", "IWM", "DIA", "VTI", "VOO", "ARKK", "XLF", "XLE", "XLK"]
        
        stock_scores = await momentum_service.get_top_opportunities(
            default_stocks, AssetType.STOCK, limit=5
        )
        top_stocks = [
            _create_opportunity(i + 1, score)
            for i, score in enumerate(stock_scores)
        ]
        
        etf_scores = await momentum_service.get_top_opportunities(
            default_etfs, AssetType.ETF, limit=5
        )
        top_etfs = [
            _create_opportunity(i + 1, score)
            for i, score in enumerate(etf_scores)
        ]

    # Market sentiment
    market_sentiment = await sentiment_service.get_market_sentiment()

    ds = "live"
    if use_advanced:
        ds = _data_source_for(algorithm, [o.momentum.symbol for o in top_stocks + top_etfs])

    return DashboardResponse(
        top_stocks=top_stocks,
        top_etfs=top_etfs,
        top_options=[],  # Options require separate data source
        market_sentiment=market_sentiment,
        data_source=ds,
    )


@router.get("/scan", response_model=List[TopOpportunity])
async def scan_market(
    limit: int = Query(10, ge=1, le=50, description="Number of results"),
    signal_filter: Optional[str] = Query(None, description="Filter by signal: BUY, SELL, or HOLD"),
):
    """
    Scan the market for top momentum opportunities using advanced AI algorithm.
    
    This endpoint analyzes 50+ stocks and returns the top opportunities
    ranked by the multi-factor momentum score.
    """
    algorithm = get_momentum_algorithm()
    symbols = get_quick_scan_universe()
    
    all_factors = await algorithm.scan_universe(symbols)
    
    # Apply signal filter if specified
    if signal_filter:
        signal_upper = signal_filter.upper()
        all_factors = [f for f in all_factors if f.signal == signal_upper]
    
    # Create opportunities
    opportunities = [
        _create_opportunity_from_factors(i + 1, factors)
        for i, factors in enumerate(all_factors[:limit])
    ]
    
    return opportunities


@router.get("/analyze/{symbol}")
async def analyze_symbol_advanced(symbol: str):
    """
    Get detailed AI momentum analysis for a single symbol.
    
    Returns comprehensive technical indicators, ML predictions,
    and momentum factors.
    """
    algorithm = get_momentum_algorithm()
    factors = await algorithm.analyze_symbol(symbol.upper())
    
    if factors is None:
        raise HTTPException(status_code=404, detail=f"Could not analyze symbol: {symbol}")
    
    return _advanced_analysis_dict(factors)


def _advanced_analysis_dict(factors: MomentumFactors) -> dict:
    """Detailed advanced-momentum breakdown for a single symbol."""
    return {
        "symbol": factors.symbol,
        "signal": factors.signal,
        "composite_score": round(factors.composite_score, 4),
        "price": round(factors.price, 2),
        "price_change": round(factors.price_change, 2),
        
        "momentum": {
            "roc_5d": round(factors.roc_5d, 2),
            "roc_10d": round(factors.roc_10d, 2),
            "roc_20d": round(factors.roc_20d, 2),
            "roc_60d": round(factors.roc_60d, 2),
            "trend_score": round(factors.trend_score, 4),
        },
        
        "volume": {
            "ratio": round(factors.volume_ratio, 2),
            "trend": round(factors.volume_trend, 2),
            "accumulation": round(factors.accumulation, 4),
        },
        
        "technicals": {
            "rsi_14": round(factors.technicals.rsi_14, 2),
            "rsi_7": round(factors.technicals.rsi_7, 2),
            "macd_signal": round(factors.technicals.macd_signal, 4),
            "macd_histogram": round(factors.technicals.macd_histogram, 4),
            "bb_position": round(factors.technicals.bb_position, 2),
            "adx": round(factors.technicals.adx, 2),
            "atr_percent": round(factors.technicals.atr_percent, 2),
            "sma_20_distance": round(factors.technicals.sma_20_distance, 2),
            "sma_50_distance": round(factors.technicals.sma_50_distance, 2),
            "sma_200_distance": round(factors.technicals.sma_200_distance, 2),
            "ema_crossover": round(factors.technicals.ema_crossover, 2),
            "obv_trend": round(factors.technicals.obv_trend, 4),
            "mfi": round(factors.technicals.mfi, 2),
            "stochastic_k": round(factors.technicals.stoch_k, 2),
            "stochastic_d": round(factors.technicals.stoch_d, 2),
        },
        
        "ai_prediction": {
            "score": round(factors.ml_prediction, 4),
            "confidence": round(factors.ml_confidence, 4),
        },
        
        "risk": {
            "volatility_score": round(factors.volatility_score, 4),
        },
        
        "timestamp": factors.timestamp.isoformat(),
    }


@router.get("/stocks", response_model=List[MomentumScore])
async def get_stock_momentum(
    symbols: str = Query(..., description="Comma-separated list of symbols"),
):
    """
    Get momentum scores for specific stocks.
    
    Args:
        symbols: Comma-separated ticker symbols (e.g., "AAPL,MSFT,GOOGL")
    """
    symbol_list = [s.strip().upper() for s in symbols.split(",")]
    if len(symbol_list) > 50:
        raise HTTPException(status_code=400, detail="Maximum 50 symbols allowed")

    momentum_service = get_momentum_service()
    return await momentum_service.get_top_opportunities(
        symbol_list, AssetType.STOCK, limit=50
    )


@router.get("/symbol/{symbol}", response_model=MomentumScore)
async def get_symbol_momentum(
    symbol: str,
    asset_type: AssetType = Query(AssetType.STOCK),
):
    """
    Get detailed momentum analysis for a single symbol.
    
    Args:
        symbol: Ticker symbol
        asset_type: Type of asset (stock, etf, option, future)
    """
    momentum_service = get_momentum_service()
    try:
        return await momentum_service.get_momentum_score(symbol.upper(), asset_type)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


# ============================================================================
# Backtesting Endpoints
# ============================================================================

@router.post("/backtest", response_model=BacktestResponse)
async def run_backtest(request: BacktestRequest):
    """
    Run a backtest of the momentum strategy.
    
    Simulates trading based on momentum signals over historical data.
    Returns comprehensive performance metrics, trade history, and equity curve.
    
    Example request:
    ```json
    {
        "symbols": ["AAPL", "MSFT", "GOOGL", "NVDA"],
        "start_date": "2023-01-01",
        "end_date": "2024-01-01",
        "initial_capital": 100000,
        "position_size_pct": 0.1,
        "max_positions": 5,
        "stop_loss_pct": 0.05,
        "take_profit_pct": 0.15
    }
    ```
    """
    try:
        # Parse dates
        start_date = datetime.strptime(request.start_date, "%Y-%m-%d")
        end_date = datetime.strptime(request.end_date, "%Y-%m-%d")
        
        if start_date >= end_date:
            raise HTTPException(status_code=400, detail="Start date must be before end date")
        
        if (end_date - start_date).days < 30:
            raise HTTPException(status_code=400, detail="Backtest period must be at least 30 days")
        
        if (end_date - start_date).days > 1825:  # 5 years
            raise HTTPException(status_code=400, detail="Backtest period cannot exceed 5 years")
        
        # Create config
        config = BacktestConfig(
            symbols=request.symbols,
            start_date=start_date,
            end_date=end_date,
            initial_capital=request.initial_capital,
            position_size_pct=request.position_size_pct,
            max_positions=request.max_positions,
            stop_loss_pct=request.stop_loss_pct,
            take_profit_pct=request.take_profit_pct,
            momentum_buy_threshold=request.momentum_buy_threshold,
            momentum_sell_threshold=request.momentum_sell_threshold,
            rebalance_frequency=request.rebalance_frequency,
        )
        
        # Run backtest
        engine = get_backtesting_engine()
        results = await engine.run_backtest(config)
        
        # Convert trades
        trade_results = [
            TradeResult(
                symbol=t.symbol,
                action=t.action.value,
                entry_date=t.entry_date,
                entry_price=round(t.entry_price, 2),
                exit_date=t.exit_date,
                exit_price=round(t.exit_price, 2) if t.exit_price else None,
                shares=round(t.shares, 4),
                pnl=round(t.pnl, 2),
                pnl_percent=round(t.pnl_percent, 2),
                holding_days=t.holding_days,
                exit_reason=t.exit_reason,
            )
            for t in results.trades
        ]
        
        # Convert daily snapshots
        snapshot_results = [
            DailySnapshotResult(
                date=s.date,
                portfolio_value=round(s.portfolio_value, 2),
                cash=round(s.cash, 2),
                positions_value=round(s.positions_value, 2),
                daily_return=round(s.daily_return, 6),
                cumulative_return=round(s.cumulative_return, 6),
                drawdown=round(s.drawdown, 6),
                num_positions=s.num_positions,
            )
            for s in results.daily_snapshots
        ]
        
        # Extract equity curve
        equity_curve = [round(s.portfolio_value, 2) for s in results.daily_snapshots]
        dates = [s.date.strftime("%Y-%m-%d") for s in results.daily_snapshots]
        
        return BacktestResponse(
            total_return=round(results.total_return * 100, 2),
            annualized_return=round(results.annualized_return * 100, 2),
            sharpe_ratio=round(results.sharpe_ratio, 2),
            sortino_ratio=round(results.sortino_ratio, 2),
            max_drawdown=round(results.max_drawdown * 100, 2),
            total_trades=results.total_trades,
            winning_trades=results.winning_trades,
            losing_trades=results.losing_trades,
            win_rate=round(results.win_rate * 100, 2),
            profit_factor=round(results.profit_factor, 2),
            avg_trade_return=round(results.avg_trade_return, 2),
            avg_holding_days=round(results.avg_holding_days, 1),
            benchmark_return=round(results.benchmark_return * 100, 2),
            alpha=round(results.alpha * 100, 2),
            start_date=results.start_date,
            end_date=results.end_date,
            trading_days=results.trading_days,
            trades=trade_results,
            daily_snapshots=snapshot_results,
            equity_curve=equity_curve,
            dates=dates,
        )
        
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Backtest failed: {str(e)}")


@router.get("/backtest/presets")
async def get_backtest_presets():
    """
    Get predefined backtest configurations.
    
    Returns common strategy presets for quick testing.
    """
    return {
        "presets": [
            {
                "name": "Conservative",
                "description": "Lower risk with smaller positions and tighter stops",
                "config": {
                    "position_size_pct": 0.05,
                    "max_positions": 15,
                    "stop_loss_pct": 0.03,
                    "take_profit_pct": 0.10,
                    "momentum_buy_threshold": 0.20,
                    "momentum_sell_threshold": -0.15,
                    "rebalance_frequency": 7,
                }
            },
            {
                "name": "Moderate",
                "description": "Balanced risk/reward settings",
                "config": {
                    "position_size_pct": 0.10,
                    "max_positions": 10,
                    "stop_loss_pct": 0.05,
                    "take_profit_pct": 0.15,
                    "momentum_buy_threshold": 0.15,
                    "momentum_sell_threshold": -0.10,
                    "rebalance_frequency": 5,
                }
            },
            {
                "name": "Aggressive",
                "description": "Higher risk with larger positions and wider stops",
                "config": {
                    "position_size_pct": 0.15,
                    "max_positions": 7,
                    "stop_loss_pct": 0.08,
                    "take_profit_pct": 0.25,
                    "momentum_buy_threshold": 0.10,
                    "momentum_sell_threshold": -0.08,
                    "rebalance_frequency": 3,
                }
            },
            {
                "name": "Swing Trading",
                "description": "Longer holding periods with trend following",
                "config": {
                    "position_size_pct": 0.10,
                    "max_positions": 8,
                    "stop_loss_pct": 0.07,
                    "take_profit_pct": 0.20,
                    "momentum_buy_threshold": 0.18,
                    "momentum_sell_threshold": -0.12,
                    "rebalance_frequency": 10,
                }
            },
        ],
        "suggested_symbols": {
            "tech": ["AAPL", "MSFT", "GOOGL", "AMZN", "NVDA", "META", "AMD", "TSLA", "NFLX", "CRM"],
            "diversified": ["AAPL", "JPM", "JNJ", "XOM", "PG", "UNH", "V", "HD", "MA", "PFE"],
            "high_momentum": ["NVDA", "AMD", "TSLA", "META", "NFLX", "COIN", "PLTR", "SNOW", "NET", "DDOG"],
            "etfs": ["SPY", "QQQ", "IWM", "DIA", "XLK", "XLF", "XLE", "XLV", "XLI", "XLY"],
        }
    }


# ============================================================================
# Max Risk Momentum Endpoints
# ============================================================================

def _factors_to_max_risk_result(factors: MaxRiskFactors) -> MaxRiskScoreResult:
    """Convert MaxRiskFactors dataclass to Pydantic schema."""
    return MaxRiskScoreResult(
        symbol=factors.symbol,
        rank=factors.rank,
        price=factors.price,
        r1w=factors.r1w,
        r1m=factors.r1m,
        return_3m=factors.return_3m,
        return_6m=factors.return_6m,
        return_12m=factors.return_12m,
        rs3m=factors.rs3m,
        rs6m=factors.rs6m,
        rs12m=factors.rs12m,
        vexp=factors.vexp,
        breakout_factor=factors.breakout_factor,
        is_20d_high=factors.is_20d_high,
        vol_accel=factors.vol_accel,
        sma_50=factors.sma_50,
        sma_200=factors.sma_200,
        price_to_200dma=factors.price_to_200dma,
        max_risk_score=factors.max_risk_score,
        turbo_score=factors.turbo_score,
        below_50dma=factors.below_50dma,
        stop_price=factors.stop_price,
        signal=factors.signal,
        timestamp=factors.timestamp,
    )


def _regime_data_to_result(regime: RegimeData) -> MaxRiskRegimeResult:
    """Convert RegimeData dataclass to Pydantic schema."""
    return MaxRiskRegimeResult(
        risk_on=regime.risk_on,
        qqq_close=regime.qqq_close,
        qqq_200sma=regime.qqq_200sma,
        qqq_distance_pct=regime.qqq_distance_pct,
        spy_close=regime.spy_close,
        spy_200sma=regime.spy_200sma,
        description=regime.description,
    )


@router.get("/max-risk-scan", response_model=List[MaxRiskScoreResult])
async def max_risk_scan(
    limit: int = Query(20, ge=1, le=100, description="Number of results"),
    use_turbo: bool = Query(False, description="Rank by TurboScore instead of MaxRiskScore"),
):
    """
    Scan the market using the Max Risk Momentum formula (v2).

    MaxRiskMomentum = 0.18*R1W + 0.18*R1M + 0.18*R3M + 0.18*R6M + 0.08*R12M
                    + 0.10*RS3M + 0.06*RS6M + 0.04*RS12M
                    + 0.06*VExp + 0.05*BO + 0.03*VolAccel

    Turbo: + 0.05*(R1M - R3M)
    """
    engine = get_max_risk_engine()
    symbols = get_quick_scan_universe()

    all_factors = await engine.scan_universe(symbols)

    if use_turbo:
        all_factors.sort(key=lambda f: f.turbo_score, reverse=True)
    else:
        all_factors.sort(key=lambda f: f.max_risk_score, reverse=True)

    for i, f in enumerate(all_factors):
        f.rank = i + 1

    return [_factors_to_max_risk_result(f) for f in all_factors[:limit]]


@router.get("/max-risk-portfolio", response_model=MaxRiskPortfolioResponse)
async def max_risk_portfolio(
    top_n: int = Query(10, ge=1, le=20, description="Number of top picks"),
    use_turbo: bool = Query(False, description="Use TurboScore for ranking"),
):
    """
    Get the Max Risk momentum portfolio with QQQ regime filter.

    Regime: RiskOn = QQQ_Close > QQQ_200SMA.
    If RiskOff, all signals become HOLD (cash mode).

    Selection:
    - Scan full universe, price > $5, avg daily $ vol > $50M
    - Rank by 11-factor MaxRiskScore (or Turbo)
    - Top N equal-weight picks
    - Exit: close < 50DMA, or -15% hard stop
    """
    engine = get_max_risk_engine()
    symbols = get_quick_scan_universe()

    regime = await engine.assess_regime()
    top_picks = await engine.get_top_picks(symbols, top_n=top_n, use_turbo=use_turbo)
    all_factors = await engine.scan_universe(symbols)

    if use_turbo:
        all_factors.sort(key=lambda f: f.turbo_score, reverse=True)

    for i, f in enumerate(all_factors):
        f.rank = i + 1

    # If risk-off, override all signals to HOLD
    if not regime.risk_on:
        for f in top_picks:
            f.signal = "HOLD"
        for f in all_factors:
            if f.below_50dma:
                f.signal = "SELL"
            else:
                f.signal = "HOLD"

    return MaxRiskPortfolioResponse(
        top_picks=[_factors_to_max_risk_result(f) for f in top_picks],
        full_ranking=[_factors_to_max_risk_result(f) for f in all_factors[:30]],
        regime=_regime_data_to_result(regime),
        use_turbo=use_turbo,
        total_scanned=len(all_factors),
        data_source=_data_source_for(engine, [f.symbol for f in top_picks + all_factors[:30]]),
    )


@router.get("/max-risk-analyze/{symbol}", response_model=MaxRiskScoreResult)
async def max_risk_analyze_symbol(symbol: str):
    """
    Get Max Risk Momentum analysis for a single symbol.
    """
    engine = get_max_risk_engine()
    factors = await engine.analyze_single(symbol.upper())

    if factors is None:
        raise HTTPException(status_code=404, detail=f"Could not analyze symbol: {symbol}")

    factors.rank = 1
    return _factors_to_max_risk_result(factors)


# ============================================================================
# Institutional Momentum Endpoints
# ============================================================================

def _factors_to_institutional_result(factors: InstitutionalFactors) -> InstitutionalMomentumResult:
    """Convert InstitutionalFactors dataclass to Pydantic schema."""
    return InstitutionalMomentumResult(
        symbol=factors.symbol,
        rank=factors.rank,
        # Quintiles are only assigned in a universe scan; unranked → middle bucket
        quintile=factors.quintile or 3,
        price=factors.price,
        r12_skip1=round(factors.r12_skip1, 2),
        r6_skip1=round(factors.r6_skip1, 2),
        r3_skip1=round(factors.r3_skip1, 2),
        r1=round(factors.r1, 2),
        volatility=round(factors.volatility, 2),
        risk_adj_return=round(factors.risk_adj_return, 2),
        vol_scaled_weight=round(factors.vol_scaled_weight, 4),
        raw_score=round(factors.raw_score, 4),
        vol_adjusted_score=round(factors.vol_adjusted_score, 4),
        avg_dollar_volume=round(factors.avg_dollar_volume, 0),
        passes_liquidity=factors.passes_liquidity,
        above_200dma=factors.above_200dma,
        distance_to_200dma=round(factors.distance_to_200dma, 2),
        signal=factors.signal,
        timestamp=factors.timestamp,
    )


def _regime_to_result(regime: MarketRegimeData) -> MarketRegimeResult:
    """Convert MarketRegimeData dataclass to Pydantic schema."""
    return MarketRegimeResult(
        regime=regime.regime.value,
        spy_above_200dma=regime.spy_above_200dma,
        spy_distance_200dma=round(regime.spy_distance_200dma, 2),
        market_volatility=round(regime.market_volatility, 2),
        breadth=round(regime.breadth, 2),
        description=regime.description,
    )


@router.get("/institutional-scan", response_model=List[InstitutionalMomentumResult])
async def institutional_scan(
    limit: int = Query(20, ge=1, le=100, description="Number of results"),
    vol_adjusted: bool = Query(True, description="Rank by vol-adjusted score"),
):
    """
    Scan the market using institutional momentum scoring.

    Score = 0.4·R(12-1) + 0.3·R(6-1) + 0.2·R(3-1) + 0.1·(R/σ × 10)

    Uses skip-month returns to avoid short-term reversal,
    with optional volatility scaling for equal-risk contribution.
    """
    engine = get_institutional_engine()
    symbols = get_quick_scan_universe()

    all_factors = await engine.scan_universe(symbols)

    if vol_adjusted:
        all_factors.sort(key=lambda f: f.vol_adjusted_score, reverse=True)
    else:
        all_factors.sort(key=lambda f: f.raw_score, reverse=True)

    for i, f in enumerate(all_factors):
        f.rank = i + 1

    return [_factors_to_institutional_result(f) for f in all_factors[:limit]]


@router.get("/institutional-portfolio", response_model=InstitutionalPortfolioResponse)
async def institutional_portfolio(
    top_n: int = Query(10, ge=1, le=30, description="Number of portfolio holdings"),
    vol_scaling: bool = Query(True, description="Use inverse-volatility weighting"),
):
    """
    Build an institutional momentum portfolio.

    Selection:
    - Scan full universe with skip-month momentum
    - Filter: avg daily $ volume ≥ $50M, above 200DMA
    - Rank by vol-adjusted score
    - Weight by inverse volatility (1/σ)
    - Market regime (BULL / BEAR / NEUTRAL) reported for context

    Returns top N holdings plus full ranking and market regime info.
    """
    engine = get_institutional_engine()
    symbols = get_quick_scan_universe()

    portfolio, regime, _ = await engine.get_portfolio(
        symbols, top_n=top_n, use_vol_scaling=vol_scaling
    )

    all_factors = await engine.scan_universe(symbols)
    all_factors.sort(key=lambda f: f.vol_adjusted_score, reverse=True)
    for i, f in enumerate(all_factors):
        f.rank = i + 1

    breadth = sum(1 for f in all_factors if f.above_200dma) / max(len(all_factors), 1) * 100

    return InstitutionalPortfolioResponse(
        portfolio=[_factors_to_institutional_result(f) for f in portfolio],
        full_ranking=[_factors_to_institutional_result(f) for f in all_factors[:30]],
        market_regime=_regime_to_result(regime),
        breadth=round(breadth, 1),
        vol_scaling_enabled=vol_scaling,
        total_scanned=len(all_factors),
        data_source=_data_source_for(engine, [f.symbol for f in portfolio + all_factors[:30]]),
    )


@router.get("/institutional-analyze/{symbol}", response_model=InstitutionalMomentumResult)
async def institutional_analyze_symbol(symbol: str):
    """
    Get institutional momentum analysis for a single symbol.
    """
    engine = get_institutional_engine()
    factors = await engine.analyze_single(symbol.upper())

    if factors is None:
        raise HTTPException(status_code=404, detail=f"Could not analyze symbol: {symbol}")

    factors.rank = 1
    return _factors_to_institutional_result(factors)


# ============================================================================
# Market Cap Momentum Endpoints
# ============================================================================

@router.get("/market-cap-momentum", response_model=MarketCapMomentumResponse)
async def market_cap_momentum(
    top_n: int = Query(5, ge=1, le=20, description="Top N opportunities per tier"),
):
    """
    Scan the market grouped by market cap tier.

    Uses the same advanced momentum algorithm across 5 tiers:
    Mega (>$476.85B), Large ($81.98B-$476.85B), Medium ($13.73B-$81.98B),
    Small ($3.50B-$13.73B), Micro (<$3.50B).

    Scans all 5 tiers concurrently for speed.
    """
    algorithm = get_momentum_algorithm()
    mc_service = get_market_cap_service()

    # 1. Collect all seed symbols across tiers (deduplicated)
    all_symbols_set: set = set()
    for tier in TIER_ORDER:
        all_symbols_set.update(mc_service.get_symbols_for_tier(tier))
    all_symbols = sorted(all_symbols_set)

    # 2. Scan entire universe once (instead of 5 separate scans)
    all_factors = await algorithm.scan_universe(all_symbols)

    # Filter out NaN scores (delisted/broken symbols)
    all_factors = [f for f in all_factors if not math.isnan(f.composite_score)]

    # 3. Classify each symbol by actual market cap and bucket into tiers
    tier_buckets: Dict[MarketCapTier, list] = {t: [] for t in TIER_ORDER}
    for f in all_factors:
        mc_val = mc_service._get_market_cap(f.symbol)
        if mc_val is None:
            continue
        tier = mc_service.classify_symbol(f.symbol)
        if tier is not None:
            tier_buckets[tier].append((f, mc_val))

    # 4. Build categories: sort by score descending, take top N
    returned_symbols: List[str] = []
    categories_list: List[MarketCapCategory] = []

    for tier in TIER_ORDER:
        bucket = tier_buckets[tier]
        bucket.sort(key=lambda x: x[0].composite_score, reverse=True)
        top_entries = bucket[:top_n]

        opportunities = []
        for i, (f, mc_val) in enumerate(top_entries):
            opp = _create_opportunity_from_factors(i + 1, f)
            opp.market_cap = mc_val
            opportunities.append(opp)

        returned_symbols.extend(f.symbol for f, _ in top_entries)
        categories_list.append(MarketCapCategory(
            tier=tier.value,
            label=TIER_LABELS[tier],
            opportunities=opportunities,
            total_scanned=len(bucket),
        ))

    ds = _data_source_for(algorithm, returned_symbols)

    return MarketCapMomentumResponse(
        categories=categories_list,
        data_source=ds,
    )


# ============================================================================
# Market Sentiment Endpoints
# ============================================================================

def _sentiment_metric_to_detail(m: SentimentMetric) -> SentimentMetricDetail:
    """Convert engine SentimentMetric to schema SentimentMetricDetail."""
    return SentimentMetricDetail(
        name=m.name,
        raw_value=round(m.raw_value, 4),
        z_score=round(m.z_score, 4),
        weight=round(m.weight, 4),
        weighted_z=round(m.weighted_z, 4),
        description=m.description,
        series=[round(v, 4) for v in m.series],
    )


def _sentiment_result_to_response(r: SentimentResult) -> MarketSentimentResponse:
    """Convert engine SentimentResult to schema MarketSentimentResponse."""
    return MarketSentimentResponse(
        final_score=round(r.final_score, 4),
        regime=r.regime,
        trend_direction=r.trend_direction,
        trend_slope=round(r.trend_slope, 6),
        composite_raw=round(r.composite_raw, 4),
        metrics=[_sentiment_metric_to_detail(m) for m in r.metrics],
        window_size=r.window_size,
        timestamp=r.timestamp,
        data_source=r.data_source,
    )


@router.get("/market-sentiment", response_model=MarketSentimentResponse)
async def market_sentiment(
    window: int = Query(20, ge=5, le=60, description="Rolling window W in trading days"),
):
    """
    Market Sentiment model — single rolling W-day window.

    Computes 9 metrics strictly within one W-day window:
    1. Implied vs Realized Volatility Spread
    2. 25-delta Put-Call Skew
    3. Put/Call Volume Ratio
    4. Net Option Delta Flow / Avg Volume
    5. % Stocks above W-period Moving Average
    6. Advance-Decline Ratio
    7. Price Acceleration (W/2 vs W)
    8. Volume-Weighted Momentum
    9. ATR Compression Ratio

    Each metric Z-scored within W → weighted aggregation → logistic → 0-1 score.
    Outputs: FinalScore, Regime, Trend direction.
    """
    engine = get_sentiment_engine(window=window)
    result = await engine.compute()
    return _sentiment_result_to_response(result)


# ============================================================================
# Advanced Trend Identification Endpoints (7-technique ensemble)
# ============================================================================

from app.services.unified_trend import get_unified_trend_service
from app.services.kalman_trend import get_kalman_service
from app.services.hmm_regime import get_hmm_regime_service
from app.services.transformer_trend import get_transformer_service
from app.services.sector_neutral import get_sector_neutral_service
from app.services.crash_protection import get_crash_protection_service
from app.services.order_flow import get_ofi_service
from app.services.money_flow import (
    get_money_flow_service,
    window_to_dict,
    rank_leaders,
    MoneyFlowResult,
    RANK_BY,
    WINDOWS as FLOW_WINDOWS,
)
from app.services.gnn_contagion import get_gnn_service
from app.services.stock_universe import get_quick_scan_universe as _quick_universe


@router.get("/trend/unified/{symbol}")
async def unified_trend_symbol(symbol: str):
    """
    Run all 7 trend-identification techniques for a single symbol.

    Returns a composite trend score combining:
    1. Kalman Filter adaptive trend + velocity
    2. HMM market regime gate
    3. PatchTST transformer temporal attention
    4. Sector-neutral z-score (universe context skipped for single-symbol)
    5. Momentum crash protection (volatility-scaled exposure)
    6. Order Flow Imbalance signal
    7. GNN contagion correction
    """
    service = get_unified_trend_service()
    result = await service.analyze_symbol(symbol.upper())
    return {
        "symbol": result.symbol,
        "final_score": result.final_score,
        "signal": result.signal,
        "confidence": result.confidence,
        "components": {
            "kalman_signal": result.kalman_signal,
            "kalman_trend": result.kalman_trend,
            "kalman_velocity": result.kalman_velocity,
            "trend_direction": result.trend_direction,
            "transformer_signal": result.transformer_signal,
            "sector_neutral_z": result.sector_neutral_z,
            "ofi_score": result.ofi_score,
            "gnn_propagated": result.gnn_propagated,
            "advanced_momentum": result.advanced_momentum,
        },
        "regime": {
            "name": result.regime,
            "multiplier": result.regime_multiplier,
        },
        "risk": {
            "vol_regime": result.vol_regime,
            "exposure_scalar": result.exposure_scalar,
            "drawdown_from_peak": result.drawdown_from_peak,
            "trend_exhausted": result.trend_exhausted,
        },
        "sector": {
            "name": result.sector,
            "sector_rank": result.sector_rank,
            "universe_rank": result.universe_rank,
        },
        "gnn_context": {
            "top_influencers": result.top_influencers,
        },
        "techniques_used": result.techniques_used,
        "price": result.price,
        "timestamp": result.timestamp.isoformat(),
    }


@router.get("/trend/unified")
async def unified_trend_universe(
    symbols: str = Query(
        None,
        description="Comma-separated symbols. Defaults to quick-scan universe (50 stocks).",
    ),
    limit: int = Query(20, ge=1, le=100, description="Max results to return"),
):
    """
    Run the full 7-technique ensemble pipeline across a universe of symbols.

    Returns ranked list with sector-neutral z-scores AND GNN contagion correction.
    """
    if symbols:
        symbol_list = [s.strip().upper() for s in symbols.split(",")][:100]
    else:
        symbol_list = _quick_universe()[:50]

    service = get_unified_trend_service()
    universe = await service.analyze_universe(symbol_list)

    regime = universe.regime
    scores = universe.scores[:limit]

    return {
        "regime": {
            "name": regime.regime.value,
            "confidence": regime.confidence,
            "days_in_regime": regime.days_in_regime,
            "multiplier": regime.regime_multiplier,
            "spy_return_1m": regime.spy_return_1m,
            "spy_volatility": regime.spy_volatility,
        },
        "top_buys":  universe.top_buys,
        "top_sells": universe.top_sells,
        "results": [
            {
                "rank": i + 1,
                "symbol": s.symbol,
                "signal": s.signal,
                "final_score": s.final_score,
                "confidence": s.confidence,
                "sector": s.sector,
                "sector_rank": s.sector_rank,
                "universe_rank": s.universe_rank,
                "components": {
                    "kalman": s.kalman_signal,
                    "transformer": s.transformer_signal,
                    "sector_z": s.sector_neutral_z,
                    "ofi": s.ofi_score,
                    "gnn": s.gnn_propagated,
                    "advanced": s.advanced_momentum,
                },
                "regime_multiplier": s.regime_multiplier,
                "exposure_scalar": s.exposure_scalar,
                "vol_regime": s.vol_regime,
                "trend_direction": s.trend_direction,
                "top_influencers": s.top_influencers,
                "price": s.price,
            }
            for i, s in enumerate(scores)
        ],
        "timestamp": universe.timestamp.isoformat(),
    }


@router.get("/trend/kalman/{symbol}")
async def kalman_trend(symbol: str):
    """
    Kalman Filter adaptive trend for a single symbol.

    Returns:
    - kalman_trend:    smoothed price level (noise-filtered)
    - kalman_velocity: rate-of-change of the latent trend (momentum proxy)
    - kalman_signal:   normalised velocity z-score → [-1, +1]
    - trend_strength:  |velocity| / price × 100 (% per day)
    """
    service = get_kalman_service()
    r = await service.analyze(symbol.upper())
    return {
        "symbol": r.symbol,
        "signal": r.signal,
        "kalman_trend": r.kalman_trend,
        "kalman_velocity": r.kalman_velocity,
        "kalman_signal": r.kalman_signal,
        "trend_strength": r.trend_strength,
        "price_vs_trend_pct": r.price_vs_trend_pct,
        "trend_direction": r.trend_direction,
        "acceleration": r.acceleration,
        "composite_signal": r.composite_signal,
        "price": r.price,
        "data_source": r.data_source,
        "timestamp": r.timestamp.isoformat(),
    }


@router.get("/trend/regime")
async def hmm_regime():
    """
    HMM-based market regime detection.

    Fits a 3-state Gaussian Hidden Markov Model on SPY returns to classify
    the current market as RISK_ON, NEUTRAL, or RISK_OFF.

    Returns probabilistic confidence and regime persistence metrics.
    """
    service = get_hmm_regime_service()
    r = await service.get_regime()
    return {
        "regime": r.regime.value,
        "regime_probs": {
            "RISK_OFF": round(r.regime_probs[0], 4),
            "NEUTRAL":  round(r.regime_probs[1], 4),
            "RISK_ON":  round(r.regime_probs[2], 4),
        },
        "confidence": r.confidence,
        "days_in_regime": r.days_in_regime,
        "transition_risk": r.transition_risk,
        "regime_multiplier": r.regime_multiplier,
        "spy_return_1m": r.spy_return_1m,
        "spy_volatility": r.spy_volatility,
        "timestamp": r.timestamp.isoformat(),
    }


@router.get("/trend/transformer/{symbol}")
async def transformer_trend(symbol: str):
    """
    PatchTST Transformer temporal attention score for a single symbol.

    Splits OHLCV history into 8-bar patches, applies self-attention across
    the patch sequence, and outputs a trend score with attention weights
    showing which historical patches the model focused on most.
    """
    service = get_transformer_service()
    r = await service.analyze(symbol.upper())
    return {
        "symbol": r.symbol,
        "signal": r.signal,
        "transformer_signal": r.transformer_signal,
        "confidence": r.confidence,
        "model_mode": r.model_mode,
        "n_patches": r.n_patches,
        "patch_len": r.patch_len,
        "attention_weights": r.attention_weights,
        "patch_contributions": r.patch_contributions,
        "peak_attention_patch": r.peak_attention_patch,
        "peak_attention_age_days": r.peak_attention_age_days,
        "price": r.price,
        "data_source": r.data_source,
        "timestamp": r.timestamp.isoformat(),
    }


@router.get("/trend/sector-neutral")
async def sector_neutral_momentum(
    symbols: str = Query(
        None,
        description="Comma-separated symbols. Defaults to quick-scan universe.",
    ),
    limit: int = Query(20, ge=1, le=100),
):
    """
    Cross-sectional momentum with sector-neutral z-scores.

    Computes skip-month multi-timeframe ROC, then z-scores each stock
    within its GICS sector AND cross-sectionally, eliminating sector bias.

    Alpha = 0.6 × sector_z + 0.4 × cross_z
    """
    if symbols:
        symbol_list = [s.strip().upper() for s in symbols.split(",")][:100]
    else:
        symbol_list = _quick_universe()[:50]

    service = get_sector_neutral_service()
    universe = await service.analyze_universe(symbol_list)

    return {
        "sector_stats": universe.sector_stats,
        "results": [
            {
                "rank": i + 1,
                "symbol": r.symbol,
                "sector": r.sector,
                "signal": r.signal,
                "blended_z": r.blended_z,
                "sector_z": r.sector_z,
                "cross_z": r.cross_z,
                "sector_rank": r.sector_rank,
                "sector_size": r.sector_size,
                "universe_rank": r.universe_rank,
                "returns": {
                    "roc_1m": r.roc_1m,
                    "roc_3m": r.roc_3m,
                    "roc_6m": r.roc_6m,
                    "roc_12m": r.roc_12m,
                },
                "raw_score": r.raw_score,
                "price": r.price,
            }
            for i, r in enumerate(universe.results[:limit])
        ],
        "timestamp": universe.timestamp.isoformat(),
    }


@router.get("/trend/crash-protection/{symbol}")
async def crash_protection(symbol: str):
    """
    Momentum crash protection assessment for a single symbol.

    Returns:
    - exposure_scalar:     position size multiplier [0.0 – 1.5]
    - vol_regime:          LOW / NORMAL / ELEVATED / DANGER
    - vol_ratio:           σ_10d / σ_60d  (>1.5 = ELEVATED, >2.2 = DANGER)
    - trend_exhausted:     True if >12% below recent peak
    - recommended_action:  FULL / REDUCED / MINIMAL / CASH
    """
    service = get_crash_protection_service()
    r = await service.protect(symbol.upper(), raw_signal=0.0)
    return {
        "symbol": r.symbol,
        "recommended_action": r.recommended_action.value,
        "exposure_scalar": r.exposure_scalar,
        "vol_regime": r.vol_regime.value,
        "vol_ratio": r.vol_ratio,
        "realised_vol_10d": r.realised_vol_10d,
        "realised_vol_60d": r.realised_vol_60d,
        "vol_scaled_signal": r.vol_scaled_signal,
        "trend_exhausted": r.trend_exhausted,
        "drawdown_from_peak": r.drawdown_from_peak,
        "days_since_peak": r.days_since_peak,
        "price": r.price,
        "data_source": r.data_source,
        "timestamp": r.timestamp.isoformat(),
    }


@router.get("/trend/ofi/{symbol}")
async def order_flow_imbalance(symbol: str):
    """
    Order Flow Imbalance (OFI) signal for a single symbol.

    Computes 3 complementary microstructure signals:
    1. Tick-rule net order flow (directional volume accumulation)
    2. Amihud liquidity-adjusted flow
    3. VWAP deviation (intraday price pressure)

    Combined via weighted average → ofi_score ∈ [-1, +1]
    """
    service = get_ofi_service()
    r = await service.analyze(symbol.upper())
    return {
        "symbol": r.symbol,
        "signal": r.signal,
        "ofi_score": r.ofi_score,
        "components": {
            "tick_ofi": r.tick_ofi,
            "liquidity_adj_ofi": r.liquidity_adj_ofi,
            "vwap_deviation": r.vwap_deviation,
        },
        "dynamics": {
            "ofi_momentum": r.ofi_momentum,
            "ofi_persistence": r.ofi_persistence,
        },
        "microstructure": {
            "dollar_volume_m": r.dollar_volume_m,
            "amihud_illiq": r.amihud_illiq,
            "spread_proxy": r.spread_proxy,
        },
        "price": r.price,
        "data_source": r.data_source,
        "timestamp": r.timestamp.isoformat(),
    }


@router.get("/trend/gnn-contagion")
async def gnn_contagion(
    symbols: str = Query(
        None,
        description="Comma-separated symbols. Defaults to top momentum basket.",
    ),
):
    """
    Graph Neural Network sector contagion propagation.

    Builds a stock correlation graph and propagates momentum signals through
    it using 2-layer GCN message passing.  A breakout in NVDA will create
    a dampened signal in correlated peers (AMD, SMCI, TSM, etc.).

    Returns propagated signals and the most influential neighbour nodes.
    """
    if symbols:
        symbol_list = [s.strip().upper() for s in symbols.split(",")][:60]
    else:
        symbol_list = _quick_universe()[:30]

    signals = {sym: 0.0 for sym in symbol_list}

    service = get_gnn_service()
    result = await service.propagate(signals)

    return {
        "graph_stats": {
            "n_nodes": len(result.nodes),
            "n_edges": result.n_edges,
            "avg_correlation": result.avg_correlation,
            "most_connected_symbol": result.most_connected_symbol,
        },
        "nodes": [
            {
                "symbol": n.symbol,
                "propagated_signal": n.propagated_signal,
                "original_signal": n.original_signal,
                "contagion_score": n.contagion_score,
                "degree": n.degree,
                "avg_neighbour_signal": n.avg_neighbour_signal,
                "top_influencers": n.top_influencers,
                "influence_weights": n.influence_weights,
                "signal": n.signal,
            }
            for n in result.nodes
        ],
        "timestamp": result.timestamp.isoformat(),
    }


# ============================================================================
# Symbol Lookup & Watchlist Endpoints
# ============================================================================

def _consensus(signals: List[Optional[str]]) -> Tuple[str, int, int]:
    """Majority vote across engine signals → (consensus, buy_votes, sell_votes)."""
    buys = sum(1 for s in signals if s == "BUY")
    sells = sum(1 for s in signals if s == "SELL")
    if buys >= 2:
        return "BULLISH", buys, sells
    if sells >= 2:
        return "BEARISH", buys, sells
    if buys or sells:
        return "MIXED", buys, sells
    return "NEUTRAL", buys, sells


async def _analyze_all_engines(symbol: str) -> Optional[SymbolLookupResponse]:
    """Run advanced, max-risk and institutional engines concurrently on one symbol."""
    algorithm = get_momentum_algorithm()
    max_risk = get_max_risk_engine()
    institutional = get_institutional_engine()

    adv, mr, inst = await asyncio.gather(
        algorithm.analyze_symbol(symbol),
        max_risk.analyze_single(symbol),
        institutional.analyze_single(symbol),
        return_exceptions=True,
    )
    adv = adv if isinstance(adv, MomentumFactors) and not math.isnan(adv.composite_score) else None
    mr = mr if isinstance(mr, MaxRiskFactors) else None
    inst = inst if isinstance(inst, InstitutionalFactors) else None

    if adv is None and mr is None and inst is None:
        return None

    if mr is not None:
        mr.rank = 1
    if inst is not None:
        inst.rank = 1

    consensus, buys, sells = _consensus([
        adv.signal if adv else None,
        mr.signal if mr else None,
        inst.signal if inst else None,
    ])

    # Engines fall back to synthetic data when yfinance has nothing for a symbol
    mocked = (
        symbol in algorithm._mock_symbols
        or symbol in max_risk._mock_symbols
        or symbol in institutional._mock_symbols
    )

    price = adv.price if adv else (mr.price if mr else inst.price)
    return SymbolLookupResponse(
        symbol=symbol,
        price=round(float(price), 2),
        price_change_pct=round(float(adv.price_change), 2) if adv else 0.0,
        advanced=_advanced_analysis_dict(adv) if adv else None,
        max_risk=_factors_to_max_risk_result(mr) if mr else None,
        institutional=_factors_to_institutional_result(inst) if inst else None,
        consensus=consensus,
        buy_votes=buys,
        sell_votes=sells,
        data_source="stale" if mocked else "live",
    )


@router.get("/lookup/{symbol}", response_model=SymbolLookupResponse)
async def lookup_symbol(symbol: str):
    """
    Analyze any ticker with all three engines at once.

    Runs Advanced AI Momentum, Max Risk Momentum and Institutional Momentum
    concurrently and returns a majority-vote consensus
    (BULLISH / BEARISH / MIXED / NEUTRAL).
    """
    result = await _analyze_all_engines(symbol.strip().upper())
    if result is None:
        raise HTTPException(status_code=404, detail=f"Could not analyze symbol: {symbol}")
    return result


@router.get("/watchlist", response_model=WatchlistResponse)
async def watchlist(
    symbols: str = Query(..., description="Comma-separated ticker symbols (max 25)"),
):
    """
    Compact multi-engine snapshot for a list of tickers.

    Each row carries the signal and score from every engine plus the consensus.
    """
    symbol_list = list(dict.fromkeys(s.strip().upper() for s in symbols.split(",") if s.strip()))
    if not symbol_list:
        raise HTTPException(status_code=400, detail="At least one symbol is required")
    if len(symbol_list) > 25:
        raise HTTPException(status_code=400, detail="Maximum 25 symbols allowed")

    results = await asyncio.gather(*(_analyze_all_engines(s) for s in symbol_list))

    items: List[WatchlistItem] = []
    not_found: List[str] = []
    for sym, r in zip(symbol_list, results):
        if r is None:
            not_found.append(sym)
            continue
        items.append(WatchlistItem(
            symbol=r.symbol,
            price=r.price,
            price_change_pct=r.price_change_pct,
            advanced_signal=r.advanced["signal"] if r.advanced else None,
            advanced_score=r.advanced["composite_score"] if r.advanced else None,
            max_risk_signal=r.max_risk.signal if r.max_risk else None,
            max_risk_score=r.max_risk.max_risk_score if r.max_risk else None,
            institutional_signal=r.institutional.signal if r.institutional else None,
            institutional_score=r.institutional.vol_adjusted_score if r.institutional else None,
            consensus=r.consensus,
            data_source=r.data_source,
        ))

    ds = "stale" if any(i.data_source == "stale" for i in items) else "live"
    return WatchlistResponse(items=items, not_found=not_found, data_source=ds)


# ============================================================================
# Money Flow Endpoints
# ============================================================================

def _money_flow_response(r: MoneyFlowResult) -> MoneyFlowResponse:
    return MoneyFlowResponse(
        symbol=r.symbol,
        price=r.price,
        day=window_to_dict(r.windows["day"]),
        week=window_to_dict(r.windows["week"]),
        month=window_to_dict(r.windows["month"]),
        mfi_14=r.mfi_14,
        cmf_20=r.cmf_20,
        series=r.series,
        session_in_progress=r.session_in_progress,
        data_source=r.data_source,
        timestamp=r.timestamp,
    )


@router.get("/money-flow", response_model=MoneyFlowBatchResponse)
async def money_flow_batch(
    symbols: str = Query(..., description="Comma-separated ticker symbols (max 25)"),
):
    """Estimated day / week / month money flow for several tickers at once."""
    symbol_list = list(dict.fromkeys(s.strip().upper() for s in symbols.split(",") if s.strip()))
    if not symbol_list:
        raise HTTPException(status_code=400, detail="At least one symbol is required")
    if len(symbol_list) > 25:
        raise HTTPException(status_code=400, detail="Maximum 25 symbols allowed")

    results = await get_money_flow_service().analyze_many(symbol_list)
    return MoneyFlowBatchResponse(
        items=[_money_flow_response(r) for r in results if r.data_source == "live"],
        not_found=[r.symbol for r in results if r.data_source != "live"],
    )


@router.get("/money-flow/leaders", response_model=MoneyFlowLeadersResponse)
async def money_flow_leaders(
    window: str = Query("week", description="day, week or month"),
    rank_by: str = Query("dollars", description="dollars (net $) or ratio (net / dollars traded)"),
    limit: int = Query(10, ge=1, le=25),
):
    """
    Top money inflows and outflows across the quick-scan stocks and the
    sector / thematic ETFs.  Ranking by dollars favours the most-traded
    names; ranking by ratio favours one-sided flow regardless of size.
    """
    if window not in FLOW_WINDOWS:
        raise HTTPException(status_code=400, detail=f"window must be one of {list(FLOW_WINDOWS)}")
    if rank_by not in RANK_BY:
        raise HTTPException(status_code=400, detail=f"rank_by must be one of {list(RANK_BY)}")
    if not 1 <= limit <= 25:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 25")

    etfs = get_sector_etfs()
    universe = list(dict.fromkeys(_quick_universe() + etfs))
    results = await get_money_flow_service().analyze_many(universe)
    inflows, outflows = rank_leaders(results, window, rank_by, limit)
    etf_set = set(etfs)

    def row(r: MoneyFlowResult) -> MoneyFlowLeader:
        w = window_to_dict(r.windows[window])
        return MoneyFlowLeader(
            symbol=r.symbol,
            asset_type="etf" if r.symbol in etf_set else "stock",
            price=r.price,
            net_flow=w["net_flow"],
            dollar_volume=w["dollar_volume"],
            flow_ratio=w["flow_ratio"],
            zscore=w["zscore"],
            label=w["label"],
        )

    live = [r for r in results if r.data_source == "live"]
    return MoneyFlowLeadersResponse(
        window=window,
        rank_by=rank_by,
        inflows=[row(r) for r in inflows],
        outflows=[row(r) for r in outflows],
        scanned=len(live),
        failed=[r.symbol for r in results if r.data_source != "live"],
        session_in_progress=any(r.session_in_progress for r in live),
        timestamp=datetime.utcnow(),
    )


@router.get("/money-flow/{symbol}", response_model=MoneyFlowResponse)
async def money_flow_symbol(symbol: str):
    """
    Estimated money flow into / out of a stock or ETF over the last day,
    week (5 sessions) and month (21 sessions).

    Each day's dollar volume is split into inflow and outflow by where the
    close sits in the day's range (Chaikin multiplier).  Also returns the
    Money Flow Index (14), Chaikin Money Flow (20) and 30 days of daily net
    flow.  Estimated from price and volume -- not real order data.
    """
    r = await get_money_flow_service().analyze(symbol)
    if r.data_source != "live":
        raise HTTPException(status_code=404, detail=f"No money flow data for symbol: {symbol}")
    return _money_flow_response(r)


# ============================================================================
# Sector Rotation Endpoints
# ============================================================================

def _factors_to_sector(factors: MaxRiskFactors, name: str) -> SectorPerformance:
    """Convert MaxRiskFactors for a sector ETF into a heatmap row."""
    return SectorPerformance(
        symbol=factors.symbol,
        name=name,
        rank=factors.rank,
        price=round(factors.price, 2),
        r1w=round(factors.r1w, 2),
        r1m=round(factors.r1m, 2),
        r3m=round(factors.return_3m, 2),
        r6m=round(factors.return_6m, 2),
        r12m=round(factors.return_12m, 2),
        rs3m=round(factors.rs3m, 2),
        rs6m=round(factors.rs6m, 2),
        distance_to_200dma=round((factors.price_to_200dma - 1) * 100, 2),
        momentum_score=round(factors.max_risk_score, 2),
        signal=factors.signal,
    )


@router.get("/sector-rotation", response_model=SectorRotationResponse)
async def sector_rotation():
    """
    Sector rotation heatmap across the 11 Select Sector SPDR ETFs.

    Returns 1W / 1M / 3M / 6M / 12M returns, relative strength vs SPY,
    distance to 200DMA and Max Risk momentum score, ranked strongest first.
    """
    engine = get_max_risk_engine()

    sector_factors, spy = await asyncio.gather(
        engine.scan_universe(list(SECTOR_SPDRS.keys())),
        engine.analyze_single("SPY"),
    )

    sectors = [_factors_to_sector(f, SECTOR_SPDRS[f.symbol]) for f in sector_factors]
    benchmark = None
    if spy is not None:
        spy.rank = 0
        benchmark = _factors_to_sector(spy, "S&P 500")

    ds = _data_source_for(engine, list(SECTOR_SPDRS) + ["SPY"])

    return SectorRotationResponse(
        sectors=sectors,
        benchmark=benchmark,
        leaders=[s.symbol for s in sectors[:3]],
        laggards=[s.symbol for s in sectors[-3:]][::-1] if len(sectors) >= 6 else [],
        data_source=ds,
    )


# ============================================================================
# Performance Comparison Endpoint
# ============================================================================

def _perf_row_to_result(row: PerformanceRow) -> PerformanceRowResult:
    """Round values and turn NaN (gaps in Yahoo history) into None."""
    def clean(v):
        if v is None or (isinstance(v, float) and math.isnan(v)):
            return None
        return round(v, 2)

    return PerformanceRowResult(
        symbol=row.symbol,
        price=round(row.price, 2),
        change=clean(row.change) or 0.0,
        perf_week=clean(row.perf_week),
        perf_month=clean(row.perf_month),
        perf_quarter=clean(row.perf_quarter),
        perf_half=clean(row.perf_half),
        perf_ytd=clean(row.perf_ytd),
        perf_year=clean(row.perf_year),
        perf_3y=clean(row.perf_3y),
        perf_5y=clean(row.perf_5y),
        volatility_week=clean(row.volatility_week),
        volatility_month=clean(row.volatility_month),
        avg_volume=clean(row.avg_volume),
        rel_volume=clean(row.rel_volume),
        volume=clean(row.volume),
    )


@router.get("/performance-comparison", response_model=PerformanceComparisonResponse)
async def performance_comparison(
    captured: str = Query("", description="Comma-separated tickers the momentum scan picked"),
    missed_n: int = Query(10, ge=1, le=25, description="How many missed movers to return"),
):
    """
    Real multi-timeframe performance for the scan's picks ("captured") and for
    the quick-scan universe's top 1-month movers that the scan did not pick
    ("missed"). Returns 1W / 1M / 3M / 6M / YTD / 1Y / 3Y / 5Y, volatility and volume.
    """
    captured_list = list(dict.fromkeys(s.strip().upper() for s in captured.split(",") if s.strip()))
    if len(captured_list) > 20:
        raise HTTPException(status_code=400, detail="Maximum 20 captured symbols allowed")

    universe = get_quick_scan_universe()
    rows = await get_performance_service().get_rows(captured_list + universe)

    captured_rows = [rows[s] for s in captured_list if s in rows]
    taken = set(captured_list)
    candidates = [rows[s] for s in universe if s in rows and s not in taken and rows[s].perf_month is not None]
    candidates.sort(key=lambda r: r.perf_month, reverse=True)

    return PerformanceComparisonResponse(
        captured=[_perf_row_to_result(r) for r in captured_rows],
        missed=[_perf_row_to_result(r) for r in candidates[:missed_n]],
        universe_size=len(universe),
    )
