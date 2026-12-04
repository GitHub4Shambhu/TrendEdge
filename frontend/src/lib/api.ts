/**
 * TrendEdge Frontend - API Client
 *
 * Centralized API client for backend communication.
 * All API calls go through this module for consistency.
 */

// Use environment variable for API URL, with fallback for local development
const API_BASE_URL = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000") + "/api/v1";

export interface MomentumScore {
  symbol: string;
  asset_type: "stock" | "etf" | "option" | "future";
  score: number;
  signal: "buy" | "sell" | "hold";
  confidence: number;
  price: number;
  price_change_pct: number;
  volume_ratio: number;
  sentiment_score: number | null;
  updated_at: string;
}

export interface TopOpportunity {
  rank: number;
  momentum: MomentumScore;
  reason: string;
  risk_level: "low" | "medium" | "high";
  target_price: number | null;
  stop_loss: number | null;
  market_cap?: number | null;
}

export interface DashboardData {
  top_stocks: TopOpportunity[];
  top_etfs: TopOpportunity[];
  top_options: TopOpportunity[];
  market_sentiment: number;
  last_updated: string;
  data_source?: string;
}

// ── Max Risk Momentum Types ─────────────────────────────────────

export interface MaxRiskScoreResult {
  symbol: string;
  rank: number;
  price: number;
  r1w: number;
  r1m: number;
  return_3m: number;
  return_6m: number;
  return_12m: number;
  rs3m: number;
  rs6m: number;
  rs12m: number;
  vexp: number;
  breakout_factor: number;
  is_20d_high: boolean;
  vol_accel: number;
  sma_50: number;
  sma_200: number;
  price_to_200dma: number;
  max_risk_score: number;
  turbo_score: number;
  below_50dma: boolean;
  stop_price: number;
  signal: string;
  timestamp: string;
}

export interface MaxRiskRegimeResult {
  risk_on: boolean;
  qqq_close: number;
  qqq_200sma: number;
  qqq_distance_pct: number;
  spy_close: number;
  spy_200sma: number;
  description: string;
}

export interface MaxRiskPortfolioResponse {
  top_picks: MaxRiskScoreResult[];
  full_ranking: MaxRiskScoreResult[];
  regime: MaxRiskRegimeResult;
  use_turbo: boolean;
  scanned_at: string;
  total_scanned: number;
  data_source?: string;
}

// ── Institutional Momentum Types ────────────────────────────────

export interface MarketRegimeResult {
  regime: "BULL" | "BEAR" | "NEUTRAL";
  spy_above_200dma: boolean;
  spy_distance_200dma: number;
  market_volatility: number;
  breadth: number;
  description: string;
}

export interface InstitutionalMomentumResult {
  symbol: string;
  rank: number;
  quintile: number;
  price: number;
  r12_skip1: number;
  r6_skip1: number;
  r3_skip1: number;
  r1: number;
  volatility: number;
  risk_adj_return: number;
  vol_scaled_weight: number;
  raw_score: number;
  vol_adjusted_score: number;
  avg_dollar_volume: number;
  passes_liquidity: boolean;
  above_200dma: boolean;
  distance_to_200dma: number;
  signal: string;
  timestamp: string;
}

export interface InstitutionalPortfolioResponse {
  portfolio: InstitutionalMomentumResult[];
  full_ranking: InstitutionalMomentumResult[];
  market_regime: MarketRegimeResult;
  breadth: number;
  vol_scaling_enabled: boolean;
  total_scanned: number;
  data_source?: string;
}

// ── Market Cap Momentum Types ───────────────────────────────────

export interface MarketCapCategory {
  tier: string;
  label: string;
  opportunities: TopOpportunity[];
  total_scanned: number;
}

export interface MarketCapMomentumResponse {
  categories: MarketCapCategory[];
  scanned_at: string;
  data_source?: string;
}

// ── Market Sentiment Types ──────────────────────────────────────

export interface SentimentMetricDetail {
  name: string;
  raw_value: number;
  z_score: number;
  weight: number;
  weighted_z: number;
  description: string;
  series: number[];
}

export interface MarketSentimentResponse {
  final_score: number;
  regime: string;
  trend_direction: string;
  trend_slope: number;
  composite_raw: number;
  metrics: SentimentMetricDetail[];
  window_size: number;
  timestamp: string;
  data_source?: string;
}

// ── Symbol Lookup & Watchlist Types ─────────────────────────────

export type EngineSignal = "BUY" | "SELL" | "HOLD";
export type Consensus = "BULLISH" | "BEARISH" | "MIXED" | "NEUTRAL";

export interface AdvancedAnalysis {
  symbol: string;
  signal: EngineSignal;
  composite_score: number;
  price: number;
  price_change: number;
  momentum: {
    roc_5d: number;
    roc_10d: number;
    roc_20d: number;
    roc_60d: number;
    trend_score: number;
  };
  volume: { ratio: number; trend: number; accumulation: number };
  technicals: {
    rsi_14: number;
    rsi_7: number;
    macd_signal: number;
    macd_histogram: number;
    bb_position: number;
    adx: number;
    atr_percent: number;
    sma_20_distance: number;
    sma_50_distance: number;
    sma_200_distance: number;
    ema_crossover: number;
    obv_trend: number;
    mfi: number;
    stochastic_k: number;
    stochastic_d: number;
  };
  ai_prediction: { score: number; confidence: number };
  risk: { volatility_score: number };
  timestamp: string;
}

export interface SymbolLookupResponse {
  symbol: string;
  price: number;
  price_change_pct: number;
  advanced: AdvancedAnalysis | null;
  max_risk: MaxRiskScoreResult | null;
  institutional: InstitutionalMomentumResult | null;
  consensus: Consensus;
  buy_votes: number;
  sell_votes: number;
  timestamp: string;
  data_source?: string;
}

export interface WatchlistItem {
  symbol: string;
  price: number;
  price_change_pct: number;
  advanced_signal: EngineSignal | null;
  advanced_score: number | null;
  max_risk_signal: EngineSignal | null;
  max_risk_score: number | null;
  institutional_signal: EngineSignal | null;
  institutional_score: number | null;
  consensus: Consensus;
  data_source: string;
}

export interface WatchlistResponse {
  items: WatchlistItem[];
  not_found: string[];
  scanned_at: string;
  data_source?: string;
}

// ── Watchlist Alert Types ───────────────────────────────────────

export interface SavedWatchlistEntry {
  symbol: string;
  alerts_enabled: boolean;
}

export interface SavedWatchlistResponse {
  symbols: SavedWatchlistEntry[];
}

export type UnusualFlow = "NORMAL" | "UNUSUAL_INFLOW" | "UNUSUAL_OUTFLOW";

interface AlertEventBase {
  id: number;
  symbol: string;
  price: number;
  message: string;
  created_at: string;
  notified: boolean;
  flow_net: number | null;
  flow_ratio: number | null;
  flow_z: number | null;
}

/** Multi-engine consensus change, with the week's money flow when it fired */
export interface ConsensusAlertEvent extends AlertEventBase {
  kind: "consensus";
  previous: Consensus;
  current: Consensus;
  flow_label: FlowLabel | null;
  flow_agreement: "agrees" | "contradicts" | null;
}

/** Informational: week money flow became unusual (|z| >= 2) for the ticker */
export interface FlowAlertEvent extends AlertEventBase {
  kind: "flow";
  previous: UnusualFlow;
  current: UnusualFlow;
  flow_label: UnusualFlow;
  flow_agreement: null;
}

export type AlertEvent = ConsensusAlertEvent | FlowAlertEvent;

export interface AlertEventsResponse {
  events: AlertEvent[];
  last_check: string | null;
  market_open: boolean;
  webhook_configured: boolean;
}

export interface ScoreSummary {
  scored: number;
  hits: number;
  hit_rate: number | null;
  avg_return_pct: number | null;
}

export interface ScoredSignal {
  event: ConsensusAlertEvent;
  direction: "LONG" | "SHORT";
  exit_price: number;
  status: "OPEN" | "CLOSED";
  return_pct: number;
  correct: boolean;
}

export interface AlertScorecardResponse {
  signals: ScoredSignal[];
  scored: number;
  hits: number;
  hit_rate: number | null;
  avg_return_pct: number | null;
  unpriced: string[];
  /** Calls split by whether money flow agreed when they fired */
  by_flow: Partial<Record<"agrees" | "contradicts" | "no_flow", ScoreSummary>>;
  generated_at: string;
}

// ── Sector Rotation Types ───────────────────────────────────────

export interface SectorPerformance {
  symbol: string;
  name: string;
  rank: number;
  price: number;
  r1w: number;
  r1m: number;
  r3m: number;
  r6m: number;
  r12m: number;
  rs3m: number;
  rs6m: number;
  distance_to_200dma: number;
  momentum_score: number;
  signal: EngineSignal;
}

export interface SectorRotationResponse {
  sectors: SectorPerformance[];
  benchmark: SectorPerformance | null;
  leaders: string[];
  laggards: string[];
  scanned_at: string;
  data_source?: string;
}

// ── Performance Comparison Types ────────────────────────────────

export interface PerformanceRow {
  symbol: string;
  price: number;
  change: number;
  perf_week: number | null;
  perf_month: number | null;
  perf_quarter: number | null;
  perf_half: number | null;
  perf_ytd: number | null;
  perf_year: number | null;
  perf_3y: number | null;
  perf_5y: number | null;
  volatility_week: number | null;
  volatility_month: number | null;
  avg_volume: number | null;
  rel_volume: number | null;
  volume: number | null;
}

export interface PerformanceComparisonResponse {
  captured: PerformanceRow[];
  missed: PerformanceRow[];
  universe_size: number;
  scanned_at: string;
  data_source?: string;
}

// ── Money Flow Types ───────────────────────────────────────────

export type FlowWindowName = "day" | "week" | "month";
export type FlowLabel = "STRONG_INFLOW" | "INFLOW" | "NEUTRAL" | "OUTFLOW" | "STRONG_OUTFLOW";

export interface MoneyFlowWindow {
  window: FlowWindowName;
  days: number;
  inflow: number;
  outflow: number;
  net_flow: number;
  dollar_volume: number;
  /** Net flow / total dollar volume, -1 to +1 */
  flow_ratio: number;
  /** Flow ratio vs the same window over the past year */
  zscore: number | null;
  label: FlowLabel;
  start_date: string | null;
  end_date: string | null;
}

export interface MoneyFlowBar {
  date: string;
  net_flow: number;
  dollar_volume: number;
  flow_ratio: number;
}

export interface MoneyFlowResponse {
  symbol: string;
  price: number;
  day: MoneyFlowWindow;
  week: MoneyFlowWindow;
  month: MoneyFlowWindow;
  mfi_14: number | null;
  cmf_20: number | null;
  series: MoneyFlowBar[];
  session_in_progress: boolean;
  data_source: string;
  timestamp: string;
}

export interface MoneyFlowBatchResponse {
  items: MoneyFlowResponse[];
  not_found: string[];
}

export type FlowRankBy = "dollars" | "ratio";

export interface MoneyFlowLeader {
  symbol: string;
  asset_type: "stock" | "etf";
  price: number;
  net_flow: number;
  dollar_volume: number;
  flow_ratio: number;
  zscore: number | null;
  label: FlowLabel;
}

export interface MoneyFlowLeadersResponse {
  window: FlowWindowName;
  rank_by: FlowRankBy;
  inflows: MoneyFlowLeader[];
  outflows: MoneyFlowLeader[];
  scanned: number;
  failed: string[];
  session_in_progress: boolean;
  timestamp: string;
}

class APIClient {
  private baseUrl: string;

  constructor(baseUrl: string = API_BASE_URL) {
    this.baseUrl = baseUrl;
  }

  private async fetch<T>(endpoint: string, options?: RequestInit): Promise<T> {
    const response = await fetch(`${this.baseUrl}${endpoint}`, {
      ...options,
      headers: {
        "Content-Type": "application/json",
        ...options?.headers,
      },
    });

    if (!response.ok) {
      throw new Error(`API Error: ${response.status} ${response.statusText}`);
    }

    return response.json();
  }

  /**
   * Get main dashboard data with top opportunities
   */
  async getDashboard(): Promise<DashboardData> {
    return this.fetch<DashboardData>("/dashboard/");
  }

  /**
   * Get momentum scores for specific symbols
   */
  async getStockMomentum(symbols: string[]): Promise<MomentumScore[]> {
    const symbolsParam = symbols.join(",");
    return this.fetch<MomentumScore[]>(`/dashboard/stocks?symbols=${symbolsParam}`);
  }

  /**
   * Get detailed momentum for a single symbol
   */
  async getSymbolMomentum(
    symbol: string,
    assetType: string = "stock"
  ): Promise<MomentumScore> {
    return this.fetch<MomentumScore>(
      `/dashboard/symbol/${symbol}?asset_type=${assetType}`
    );
  }

  /**
   * Health check
   */
  async healthCheck(): Promise<{ status: string; version: string }> {
    const response = await fetch(`${this.baseUrl.replace("/api/v1", "")}/health`);
    return response.json();
  }

  // ── Max Risk Momentum Methods ───────────────────────────────

  /**
   * Get Max Risk portfolio (top picks + full ranking)
   */
  async getMaxRiskPortfolio(
    topN: number = 5,
    useTurbo: boolean = false
  ): Promise<MaxRiskPortfolioResponse> {
    return this.fetch<MaxRiskPortfolioResponse>(
      `/dashboard/max-risk-portfolio?top_n=${topN}&use_turbo=${useTurbo}`
    );
  }

  /**
   * Get Max Risk scan (ranked list)
   */
  async getMaxRiskScan(
    limit: number = 20,
    useTurbo: boolean = false
  ): Promise<MaxRiskScoreResult[]> {
    return this.fetch<MaxRiskScoreResult[]>(
      `/dashboard/max-risk-scan?limit=${limit}&use_turbo=${useTurbo}`
    );
  }

  /**
   * Get Max Risk analysis for a single symbol
   */
  async getMaxRiskAnalysis(symbol: string): Promise<MaxRiskScoreResult> {
    return this.fetch<MaxRiskScoreResult>(
      `/dashboard/max-risk-analyze/${symbol}`
    );
  }

  // ── Institutional Momentum Methods ──────────────────────────

  /**
   * Get institutional momentum portfolio (holdings + ranking + regime)
   */
  async getInstitutionalPortfolio(
    topN: number = 10,
    volScaling: boolean = true
  ): Promise<InstitutionalPortfolioResponse> {
    return this.fetch<InstitutionalPortfolioResponse>(
      `/dashboard/institutional-portfolio?top_n=${topN}&vol_scaling=${volScaling}`
    );
  }

  /**
   * Get institutional momentum scan (ranked list)
   */
  async getInstitutionalScan(
    limit: number = 20,
    volAdjusted: boolean = true
  ): Promise<InstitutionalMomentumResult[]> {
    return this.fetch<InstitutionalMomentumResult[]>(
      `/dashboard/institutional-scan?limit=${limit}&vol_adjusted=${volAdjusted}`
    );
  }

  /**
   * Get institutional momentum analysis for a single symbol
   */
  async getInstitutionalAnalysis(
    symbol: string
  ): Promise<InstitutionalMomentumResult> {
    return this.fetch<InstitutionalMomentumResult>(
      `/dashboard/institutional-analyze/${symbol}`
    );
  }

  // ── Market Cap Momentum Methods ────────────────────────────

  /**
   * Get momentum opportunities grouped by market cap tier
   */
  async getMarketCapMomentum(
    topN: number = 5
  ): Promise<MarketCapMomentumResponse> {
    return this.fetch<MarketCapMomentumResponse>(
      `/dashboard/market-cap-momentum?top_n=${topN}`
    );
  }

  // ── Market Sentiment Methods ──────────────────────────────

  /**
   * Get market sentiment model output (single W-window)
   */
  async getMarketSentiment(
    window: number = 20
  ): Promise<MarketSentimentResponse> {
    return this.fetch<MarketSentimentResponse>(
      `/dashboard/market-sentiment?window=${window}`
    );
  }

  // ── Symbol Lookup & Watchlist Methods ─────────────────────

  /**
   * Analyze any ticker with all three engines at once
   */
  async lookupSymbol(symbol: string): Promise<SymbolLookupResponse> {
    return this.fetch<SymbolLookupResponse>(
      `/dashboard/lookup/${encodeURIComponent(symbol)}`
    );
  }

  /**
   * Multi-engine snapshot for a list of tickers (max 25)
   */
  async getWatchlist(symbols: string[]): Promise<WatchlistResponse> {
    return this.fetch<WatchlistResponse>(
      `/dashboard/watchlist?symbols=${encodeURIComponent(symbols.join(","))}`
    );
  }

  // ── Money Flow Methods ────────────────────────────────────

  /**
   * Estimated day / week / month money flow for one ticker
   */
  async getMoneyFlow(symbol: string): Promise<MoneyFlowResponse> {
    return this.fetch<MoneyFlowResponse>(
      `/dashboard/money-flow/${encodeURIComponent(symbol)}`
    );
  }

  /**
   * Estimated money flow for a list of tickers (max 25)
   */
  async getMoneyFlowBatch(symbols: string[]): Promise<MoneyFlowBatchResponse> {
    return this.fetch<MoneyFlowBatchResponse>(
      `/dashboard/money-flow?symbols=${encodeURIComponent(symbols.join(","))}`
    );
  }

  /**
   * Top money inflows and outflows across the scan universe
   */
  async getMoneyFlowLeaders(
    window: FlowWindowName = "week",
    rankBy: FlowRankBy = "dollars",
    limit: number = 10
  ): Promise<MoneyFlowLeadersResponse> {
    return this.fetch<MoneyFlowLeadersResponse>(
      `/dashboard/money-flow/leaders?window=${window}&rank_by=${rankBy}&limit=${limit}`
    );
  }

  // ── Watchlist Alert Methods ───────────────────────────────

  /**
   * Server-side watchlist (what the scheduled alert check scores)
   */
  async getSavedWatchlist(): Promise<SavedWatchlistResponse> {
    return this.fetch<SavedWatchlistResponse>("/alerts/watchlist");
  }

  async saveWatchlist(symbols: string[]): Promise<SavedWatchlistResponse> {
    return this.fetch<SavedWatchlistResponse>("/alerts/watchlist", {
      method: "PUT",
      body: JSON.stringify({ symbols }),
    });
  }

  async setAlertsEnabled(symbol: string, enabled: boolean): Promise<SavedWatchlistResponse> {
    return this.fetch<SavedWatchlistResponse>(`/alerts/watchlist/${encodeURIComponent(symbol)}`, {
      method: "PATCH",
      body: JSON.stringify({ alerts_enabled: enabled }),
    });
  }

  /**
   * Recent consensus changes, newest first
   */
  async getAlertEvents(limit: number = 20): Promise<AlertEventsResponse> {
    return this.fetch<AlertEventsResponse>(`/alerts/events?limit=${limit}`);
  }

  /**
   * Run the watchlist signal check now
   */
  async checkAlertsNow(limit: number = 20): Promise<AlertEventsResponse> {
    return this.fetch<AlertEventsResponse>(`/alerts/check?limit=${limit}`, { method: "POST" });
  }

  /**
   * Track record of past BULLISH/BEARISH alerts
   */
  async getAlertScorecard(): Promise<AlertScorecardResponse> {
    return this.fetch<AlertScorecardResponse>("/alerts/scorecard");
  }

  // ── Sector Rotation Methods ───────────────────────────────

  /**
   * Multi-horizon performance of the 11 sector SPDR ETFs
   */
  async getSectorRotation(): Promise<SectorRotationResponse> {
    return this.fetch<SectorRotationResponse>("/dashboard/sector-rotation");
  }

  // ── Performance Comparison Methods ────────────────────────

  /**
   * Real multi-timeframe performance: scan picks vs top 1-month movers it missed
   */
  async getPerformanceComparison(captured: string[]): Promise<PerformanceComparisonResponse> {
    return this.fetch<PerformanceComparisonResponse>(
      `/dashboard/performance-comparison?captured=${encodeURIComponent(captured.join(","))}`
    );
  }
}

// Export singleton instance
export const apiClient = new APIClient();

export default apiClient;
