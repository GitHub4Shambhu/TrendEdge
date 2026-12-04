# TrendEdge

AI-powered momentum trading analysis platform for stocks, ETFs, options, and futures.

## Overview

TrendEdge provides real-time trading opportunities based on advanced momentum algorithms combined with social sentiment analysis. The platform offers:

- **Momentum Scoring** - AI-based momentum calculation combining price action, volume, and trend strength
- **Sentiment Analysis** - Social media sentiment using FinBERT financial language model
- **Multi-Asset Coverage** - Stocks, ETFs, options, and futures markets
- **Interactive Dashboard** - Real-time visualization of top opportunities

## Architecture

```
TrendEdge/
├── frontend/          # Next.js 14 + TypeScript dashboard
│   ├── src/
│   │   ├── app/       # App router pages
│   │   ├── components/# React components
│   │   └── lib/       # API client & utilities
│   └── package.json
│
├── backend/           # Python FastAPI + ML services
│   ├── app/
│   │   ├── api/       # REST API endpoints
│   │   ├── core/      # Configuration
│   │   ├── models/    # Database models
│   │   ├── schemas/   # Pydantic schemas
│   │   └── services/  # Business logic (momentum, sentiment)
│   ├── tests/         # Test suite
│   └── requirements.txt
│
└── .vscode/           # VS Code tasks
```

## Tech Stack

| Layer | Technology |
|-------|------------|
| Frontend | Next.js 14, TypeScript, Tailwind CSS |
| Backend | Python 3.11, FastAPI, Pydantic |
| ML/AI | scikit-learn, XGBoost, PyTorch, Transformers |
| Market Data | yfinance |
| Sentiment | FinBERT (ProsusAI/finbert) |

## Getting Started

### Prerequisites

- Node.js 18+
- Python 3.11+
- npm

### Installation

1. **Clone the repository**
   ```bash
   git clone <repository-url>
   cd TrendEdge
   ```

2. **Set up the backend**
   ```bash
   cd backend
   python -m venv ../.venv
   source ../.venv/bin/activate  # Windows: ..\.venv\Scripts\activate
   pip install -r requirements.txt
   cp .env.example .env  # Configure API keys
   ```

3. **Set up the frontend**
   ```bash
   cd frontend
   npm install
   ```

### Running the Application

**Option 1: Using VS Code Tasks**
- Open VS Code Command Palette (Cmd/Ctrl + Shift + P)
- Run "Tasks: Run Task"
- Select "Backend: Start API Server" and "Frontend: Start Dev Server"

**Option 2: Manual**
```bash
# Terminal 1 - Backend
cd backend
uvicorn app.main:app --reload --port 8000

# Terminal 2 - Frontend
cd frontend
npm run dev
```

Access the application:
- **Frontend**: http://localhost:3000
- **API Docs**: http://localhost:8000/docs
- **Health Check**: http://localhost:8000/health

## API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/v1/dashboard/` | GET | Main dashboard with top opportunities |
| `/api/v1/dashboard/stocks` | GET | Momentum scores for specific stocks |
| `/api/v1/dashboard/symbol/{symbol}` | GET | Detailed analysis for single symbol |
| `/api/v1/dashboard/money-flow/{symbol}` | GET | Estimated day / week / month money flow, MFI(14), CMF(20), 30-day daily net flow |
| `/api/v1/dashboard/money-flow?symbols=` | GET | Money flow for up to 25 symbols (used by the Watchlist) |
| `/api/v1/dashboard/money-flow/leaders` | GET | Top inflows / outflows across the scan universe (`window=day\|week\|month`, `rank_by=dollars\|ratio`, `limit` ≤ 25) |
| `/api/v1/alerts/watchlist` | GET / PUT | Saved watchlist (what the alert check scores) |
| `/api/v1/alerts/watchlist/{symbol}` | PATCH | Turn signal-change alerts on/off for one symbol |
| `/api/v1/alerts/events` | GET | Recent consensus changes, newest first |
| `/api/v1/alerts/check` | POST | Run the watchlist signal check now |
| `/api/v1/alerts/scorecard` | GET | Hit rate and direction-adjusted return of past BULLISH/BEARISH alerts |
| `/health` | GET | Health check |

## Momentum Algorithm

The momentum score (range: -1 to +1) combines:

1. **Technical Momentum (40%)** - Rate of Change (ROC) + RSI signals
2. **Volume Analysis (20%)** - Current volume vs 20-day average
3. **Trend Strength (20%)** - ADX-based directional movement
4. **Social Sentiment (20%)** - FinBERT-analyzed social media sentiment

Trading signals:
- **BUY**: Score > threshold & RSI < 70
- **SELL**: Score < -threshold or RSI > 80
- **HOLD**: Otherwise

## Configuration

Environment variables (backend `.env`):

```env
ENVIRONMENT=development
DEBUG=true
ALPHA_VANTAGE_API_KEY=your_key
POLYGON_API_KEY=your_key
CORS_ORIGINS=["http://localhost:3000"]
```

### Money flow

Estimated dollars flowing into or out of a stock or ETF over the last day,
week (5 sessions) and month (21 sessions). Each day's dollar volume
(typical price × volume) is split into inflow and outflow by where it closed
in its range (Chaikin multiplier: a close at the high is all inflow, at the
low all outflow). Each window reports inflow, outflow, net flow, flow ratio
(net ÷ dollars traded) and a z-score against the same-length windows of the
past year. Shown in the symbol deep-dive, as a Watchlist column, and in the
dashboard's Money Flow Leaders section: top inflows and outflows across the
quick-scan stocks and sector/thematic ETFs (73 tickers), ranked by net dollars
(favours the most-traded names) or by % of volume (favours one-sided flow).
It does not vote in the engine consensus.

This is an estimate from daily price and volume, not real order data. True
ETF creation/redemption flows aren't available from yfinance, and Yahoo's
5-minute volume is unreliable (single bars up to 100× normal), so neither
is used.

### Watchlist signal alerts

While the US market is open, the backend re-scores the saved watchlist every
`ALERT_CHECK_MINUTES` and records an alert whenever a ticker's multi-engine
consensus changes (e.g. BULLISH → BEARISH). The first check only records a
baseline, and results built on stale/mock data are ignored. Alerts show in the
Watchlist's "Recent signal changes" feed and, if a webhook is set, are posted
to Slack or Discord.

Money flow in alerts:

- Each consensus change records the week's estimated money flow and whether
  it **agrees** with the new signal (inflow behind BULLISH, outflow behind
  BEARISH) or **contradicts** it.
- A separate, informational **unusual money flow** alert fires when a
  ticker's week flow moves more than 2σ from its past-year normal. It is judged
  on completed sessions only, so it fires at most once per session.
- Unusual-flow alerts are not scored as calls. A backtest over 73 tickers
  found no standalone edge: hit rates of 45–55% and returns in line with
  market drift. Instead, the scorecard splits BULLISH/BEARISH calls by whether
  flow agreed, to show whether flow adds anything to the signal.
- Existing alert databases gain the new columns in place on first start;
  their data is kept.

```env
ALERT_CHECK_ENABLED=true
ALERT_CHECK_MINUTES=30
ALERT_WEBHOOK_URL=https://hooks.slack.com/services/...   # optional
ALERTS_DB_PATH=data/trendedge.db                          # SQLite, relative to backend/
```

## Development

### Running Tests

```bash
# Backend
cd backend
pytest tests/ -v

# Frontend
cd frontend
npm test
```

### Code Structure for AI Maintainability

- All functions have clear docstrings with Args/Returns
- Pydantic schemas define all data structures
- Configuration centralized in `core/config.py`
- Services are isolated and independently testable
- TypeScript interfaces mirror backend schemas

## License

MIT License

## Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Run tests
5. Submit a pull request
