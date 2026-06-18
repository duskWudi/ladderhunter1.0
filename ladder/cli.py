"""Command-line entry point."""

from __future__ import annotations

import argparse
import sys

from .config import Settings
from .constants import (
    DEFAULT_BASE_URL,
    DEFAULT_MARKET_CONTEXT_TICKERS,
    DEFAULT_NASDAQ_BIAS_TICKERS,
)
from .engine import StrategyEngine


def build_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Console intraday ladder-pattern trading scanner.")

    feed = ap.add_argument_group("data feed / universe")
    feed.add_argument("--tickers", default="", help="Comma-separated tickers to scan.")
    feed.add_argument("--tickers-file", default="tickers.txt", help="Optional comma/newline-separated ticker file.")
    feed.add_argument("--scan-date", default="auto", help="YYYY-MM-DD or auto.")
    feed.add_argument("--api-key", default="", help="Polygon API key. Prefer POLYGON_API_KEY.")
    feed.add_argument("--base-url", default=DEFAULT_BASE_URL)
    feed.add_argument("--refresh-seconds", type=int, default=5)
    feed.add_argument("--workers", type=int, default=24)
    feed.add_argument("--timeout", type=int, default=20)
    feed.add_argument("--adjusted", action="store_true")
    feed.add_argument("--once", action="store_true", help="Run a single scan then exit.")
    feed.add_argument("--start-time", default="04:00")
    feed.add_argument("--end-time", default="auto")

    alpha = ap.add_argument_group("signal (alpha) thresholds")
    alpha.add_argument("--min-window-minutes", type=int, default=3)
    alpha.add_argument("--max-window-minutes", type=int, default=30)
    alpha.add_argument("--min-price-change-pct", type=float, default=2.5)
    alpha.add_argument("--min-bar-volume", type=float, default=1000.0)
    alpha.add_argument("--min-monotonic-ratio", type=float, default=0.65)
    alpha.add_argument("--min-efficiency", type=float, default=0.45)
    alpha.add_argument("--min-r2", type=float, default=0.45)
    alpha.add_argument("--min-same-color-ratio", type=float, default=0.55)
    alpha.add_argument("--max-windows-per-ticker", type=int, default=5)
    alpha.add_argument("--max-rows", type=int, default=500)
    alpha.add_argument("--max-alert-rows", type=int, default=10)
    alpha.add_argument("--prime-alerts-on-start", action=argparse.BooleanOptionalAction, default=True)

    regime = ap.add_argument_group("market regime / bias")
    regime.add_argument("--market-context-tickers", default=DEFAULT_MARKET_CONTEXT_TICKERS)
    regime.add_argument("--nasdaq-bias-tickers", default=DEFAULT_NASDAQ_BIAS_TICKERS)
    regime.add_argument("--context-lookback-minutes", type=int, default=30)

    risk = ap.add_argument_group("risk / sizing")
    risk.add_argument("--account-capital", type=float, default=0.0, help="Optional paper position sizing capital.")

    alerts = ap.add_argument_group("alerts")
    alerts.add_argument("--verbose", action="store_true", help="Print a per-refresh status line.")
    alerts.add_argument("--email-alerts", action="store_true")
    alerts.add_argument("--email-to", default="")
    alerts.add_argument("--email-from", default="")
    alerts.add_argument("--smtp-host", default="")
    alerts.add_argument("--smtp-port", type=int, default=587)
    alerts.add_argument("--smtp-user", default="")
    alerts.add_argument("--smtp-password", default="")
    return ap


def enable_utf8_console() -> None:
    """Avoid UnicodeEncodeError when printing CJK/glyphs on legacy consoles (e.g. Windows GBK)."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass


def main(argv: list[str] | None = None) -> None:
    enable_utf8_console()
    settings = Settings.from_namespace(build_arg_parser().parse_args(argv))
    try:
        engine = StrategyEngine(settings)
    except Exception as exc:  # noqa: BLE001 - fail fast on startup
        print(f"[ERROR] {exc}", file=sys.stderr)
        sys.exit(2)
    engine.run()
