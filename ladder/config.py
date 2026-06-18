"""Strategy configuration (universe, signal thresholds, risk, alerts)."""

from __future__ import annotations

import argparse
import os
from dataclasses import dataclass
from pathlib import Path
from typing import List

from .constants import (
    DEFAULT_BASE_URL,
    DEFAULT_MARKET_CONTEXT_TICKERS,
    DEFAULT_NASDAQ_BIAS_TICKERS,
)
from .utils import dedupe_keep_order, parse_tickers


@dataclass(slots=True)
class Settings:
    """All tunable parameters for one strategy run, built from CLI arguments."""

    # --- universe / data feed ---
    tickers: str = ""
    tickers_file: str = "tickers.txt"
    scan_date: str = "auto"
    api_key: str = ""
    base_url: str = DEFAULT_BASE_URL
    refresh_seconds: int = 5
    workers: int = 24
    timeout: int = 20
    adjusted: bool = False
    once: bool = False
    start_time: str = "04:00"
    end_time: str = "auto"

    # --- signal (alpha) thresholds ---
    min_window_minutes: int = 3
    max_window_minutes: int = 30
    min_price_change_pct: float = 2.5
    min_bar_volume: float = 1000.0
    min_monotonic_ratio: float = 0.65
    min_efficiency: float = 0.45
    min_r2: float = 0.45
    min_same_color_ratio: float = 0.55
    max_windows_per_ticker: int = 5
    max_rows: int = 500
    max_alert_rows: int = 10
    prime_alerts_on_start: bool = True

    # --- over-extension filter (volatility-normalized, point-in-time) ---
    min_move_zscore: float = 0.0  # 0 disables; require |move| >= z * expected window vol
    vol_lookback_minutes: int = 30  # trailing window used to estimate volatility
    atr_window: int = 14  # bars used for ATR (exits / sizing)

    # --- market regime / bias features ---
    market_context_tickers: str = DEFAULT_MARKET_CONTEXT_TICKERS
    nasdaq_bias_tickers: str = DEFAULT_NASDAQ_BIAS_TICKERS
    context_lookback_minutes: int = 30

    # --- regime gate (avoid fading a strong prevailing trend) ---
    use_regime_filter: bool = True
    regime_block_score: float = 72.0  # block the fade when day bias is this extreme with-trend

    # --- risk / position sizing ---
    account_capital: float = 0.0
    risk_per_trade_pct: float = 0.0  # 0 -> fixed notional; >0 -> size to ATR-stop risk

    # --- alerts ---
    verbose: bool = False
    email_alerts: bool = False
    email_to: str = ""
    email_from: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""

    @classmethod
    def from_namespace(cls, ns: argparse.Namespace) -> "Settings":
        known = set(cls.__dataclass_fields__)  # type: ignore[attr-defined]
        return cls(**{key: value for key, value in vars(ns).items() if key in known})

    def resolve_api_key(self) -> str:
        key = (self.api_key or os.environ.get("POLYGON_API_KEY") or "").strip()
        if not key:
            raise RuntimeError("Missing API key. Use --api-key or set POLYGON_API_KEY.")
        return key

    def monitor_tickers(self) -> List[str]:
        """The watchlist that actually generates tradable signals."""
        tickers = parse_tickers(self.tickers)
        path = Path(self.tickers_file or "")
        if path.exists():
            text = path.read_text(encoding="utf-8").replace("\n", ",")
            tickers.extend(parse_tickers(text))
        tickers = dedupe_keep_order(tickers)
        if not tickers:
            raise RuntimeError("No tickers provided. Use --tickers or --tickers-file.")
        return tickers

    def fetch_tickers(self) -> List[str]:
        """Watchlist plus the proxies needed for market-regime features."""
        return dedupe_keep_order(
            self.monitor_tickers()
            + parse_tickers(self.market_context_tickers)
            + parse_tickers(self.nasdaq_bias_tickers)
        )
