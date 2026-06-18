#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Backtest the ladder strategy on free Yahoo Finance minute data.

Yahoo serves ~7 days of 1-minute bars for US equities with no API key, which is
enough to sanity-check the signal. Example:

    py run_backtest.py --tickers AAPL,NVDA,TSLA,AMD --hold-minutes 10 --mode fade

This is research software, not investment advice.
"""

from __future__ import annotations

import argparse
import sys

from ladder.backtest import Backtester
from ladder.cli import enable_utf8_console
from ladder.config import Settings
from ladder.data import YahooFeed
from ladder.utils import parse_tickers


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Backtest the ladder strategy on free Yahoo minute data.")
    ap.add_argument("--tickers", default="AAPL,NVDA,MSFT,TSLA,AMD", help="Comma-separated tickers.")
    ap.add_argument("--lookback", default="5d", help="Yahoo range (e.g. 1d, 5d, 7d).")
    ap.add_argument("--interval", default="1m", help="Bar interval (1m, 2m, 5m).")
    ap.add_argument("--no-prepost", action="store_true", help="Exclude pre/post-market bars.")
    ap.add_argument("--hold-minutes", type=int, default=15, help="Time stop: max bars held.")
    ap.add_argument("--mode", choices=("fade", "trend"), default="fade")
    ap.add_argument("--fee-bps", type=float, default=1.0, help="Per-leg cost in basis points.")
    ap.add_argument("--per-ticker", action="store_true", help="Also print a per-ticker breakdown.")

    # Exit / cost model.
    ap.add_argument("--stop-atr", type=float, default=0.0, help="Stop distance in ATRs (0 = none).")
    ap.add_argument("--target-atr", type=float, default=0.0, help="Target distance in ATRs (0 = none).")
    ap.add_argument("--slippage-bps", type=float, default=0.0, help="Per-leg slippage in basis points.")
    ap.add_argument("--borrow-rate-annual-pct", type=float, default=0.0, help="Annual short borrow rate.")

    # Signal (alpha) thresholds -- mirror the live scanner defaults.
    ap.add_argument("--min-window-minutes", type=int, default=3)
    ap.add_argument("--max-window-minutes", type=int, default=30)
    ap.add_argument("--min-price-change-pct", type=float, default=2.5)
    ap.add_argument("--min-bar-volume", type=float, default=1000.0)
    ap.add_argument("--min-monotonic-ratio", type=float, default=0.65)
    ap.add_argument("--min-efficiency", type=float, default=0.45)
    ap.add_argument("--min-r2", type=float, default=0.45)
    ap.add_argument("--min-same-color-ratio", type=float, default=0.55)
    ap.add_argument("--max-windows-per-ticker", type=int, default=5)
    ap.add_argument("--min-move-zscore", type=float, default=0.0, help="Over-extension filter (0 = off).")
    ap.add_argument("--vol-lookback-minutes", type=int, default=30)
    ap.add_argument("--atr-window", type=int, default=14)
    return ap


def main(argv: list[str] | None = None) -> None:
    enable_utf8_console()
    args = build_parser().parse_args(argv)
    tickers = parse_tickers(args.tickers)
    if not tickers:
        print("[ERROR] no tickers provided", file=sys.stderr)
        sys.exit(2)

    settings = Settings(
        min_window_minutes=args.min_window_minutes,
        max_window_minutes=args.max_window_minutes,
        min_price_change_pct=args.min_price_change_pct,
        min_bar_volume=args.min_bar_volume,
        min_monotonic_ratio=args.min_monotonic_ratio,
        min_efficiency=args.min_efficiency,
        min_r2=args.min_r2,
        min_same_color_ratio=args.min_same_color_ratio,
        max_windows_per_ticker=args.max_windows_per_ticker,
        min_move_zscore=args.min_move_zscore,
        vol_lookback_minutes=args.vol_lookback_minutes,
        atr_window=args.atr_window,
    )

    print(f"Downloading {args.interval} bars ({args.lookback}) for {len(tickers)} tickers from Yahoo...")
    feed = YahooFeed()
    bars_by_ticker = feed.fetch_many(
        tickers, interval=args.interval, lookback=args.lookback, prepost=not args.no_prepost
    )
    loaded = {t: b for t, b in bars_by_ticker.items() if b}
    if not loaded:
        print("[ERROR] no data returned (network blocked or tickers invalid).", file=sys.stderr)
        sys.exit(1)
    for ticker, bars in loaded.items():
        print(f"  {ticker:<6} {len(bars):>5} bars  {bars[0].ts:%Y-%m-%d %H:%M} -> {bars[-1].ts:%Y-%m-%d %H:%M}")

    backtester = Backtester(
        settings,
        hold_minutes=args.hold_minutes,
        mode=args.mode,
        fee_bps=args.fee_bps,
        stop_atr=args.stop_atr,
        target_atr=args.target_atr,
        slippage_bps=args.slippage_bps,
        borrow_rate_annual_pct=args.borrow_rate_annual_pct,
    )
    result = backtester.run(loaded)

    print("\n" + "=" * 60)
    print("LADDER STRATEGY BACKTEST")
    print("=" * 60)
    print(result.summary())

    if args.per_ticker and result.trades:
        print("\nper-ticker:")
        for ticker, sub in sorted(result.by_ticker().items()):
            print(
                f"  {ticker:<6} trades={sub.n_trades:>3}  win={sub.win_rate * 100:>5.1f}%  "
                f"avg={sub.avg_return_pct:+.3f}%  total={sub.total_return_pct:+.2f}%"
            )


if __name__ == "__main__":
    main()
