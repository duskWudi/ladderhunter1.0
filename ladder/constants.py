"""Shared constants for the ladder scanner."""

from __future__ import annotations

from zoneinfo import ZoneInfo

NY_ZONE = ZoneInfo("America/New_York")
DEFAULT_BASE_URL = "https://api.polygon.io"
DEFAULT_MARKET_CONTEXT_TICKERS = "SPY,QQQ"
DEFAULT_NASDAQ_BIAS_TICKERS = (
    "QQQ,SPY,NVDA,AAPL,MSFT,AMZN,META,GOOGL,GOOG,AVGO,TSLA,AMD,SOXL,LRCX,MRVL,MU,WDC,STX"
)
DEFAULT_MEGA_CAP_TICKERS = "NVDA,AAPL,MSFT,AMZN,META,GOOGL,GOOG,AVGO,TSLA"
DEFAULT_SEMI_TICKERS = "NVDA,AVGO,AMD,SOXL,LRCX,MRVL,MU,WDC,STX"
USER_AGENT = "shareable-ladder-scanner/2.0"
