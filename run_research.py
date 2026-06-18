#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Robustness research: parameter sweep + walk-forward on free or Polygon data.

Examples:
    # Parameter robustness on free Yahoo data (last ~5 days of 1m):
    py run_research.py --action sweep --source yahoo --tickers AAPL,NVDA,TSLA

    # Walk-forward (out-of-sample) on a long Polygon history:
    py run_research.py --action walkforward --source polygon \
        --start 2024-01-01 --end 2024-06-30 --tickers AAPL,NVDA --folds 5

This is research software, not investment advice.
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from typing import Dict, List, Sequence

from ladder.cli import enable_utf8_console
from ladder.config import Settings
from ladder.data import PolygonFeed, YahooFeed
from ladder.models import Bar
from ladder.research import default_objective, parameter_sweep, walk_forward
from ladder.utils import parse_tickers


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Parameter sweep / walk-forward for the ladder strategy.")
    ap.add_argument("--action", choices=("sweep", "walkforward"), default="sweep")
    ap.add_argument("--source", choices=("yahoo", "polygon"), default="yahoo")
    ap.add_argument("--tickers", default="AAPL,NVDA,MSFT,TSLA,AMD")
    ap.add_argument("--mode", default="fade", choices=("fade", "trend"))
    ap.add_argument("--folds", type=int, default=4, help="Walk-forward folds.")
    ap.add_argument("--top", type=int, default=12, help="Sweep rows to print.")

    # Cost model (kept fixed across the grid; sweep the alpha, not the costs).
    ap.add_argument("--fee-bps", type=float, default=1.0)
    ap.add_argument("--slippage-bps", type=float, default=2.0)
    ap.add_argument("--borrow-rate-annual-pct", type=float, default=3.0)

    # Grids (comma-separated). These define the search space.
    ap.add_argument("--hold-grid", default="10,20,30")
    ap.add_argument("--zscore-grid", default="0,1.5,2.5")
    ap.add_argument("--stop-grid", default="0,1.0,1.5")
    ap.add_argument("--target-grid", default="0,1.5,2.5")
    ap.add_argument("--min-price-change-grid", default="1.5,2.5")

    # Yahoo options.
    ap.add_argument("--lookback", default="5d")
    ap.add_argument("--interval", default="1m")
    ap.add_argument("--no-prepost", action="store_true")

    # Polygon options.
    ap.add_argument("--api-key", default="", help="Polygon key (or POLYGON_API_KEY).")
    ap.add_argument("--start", default="", help="Polygon history start YYYY-MM-DD.")
    ap.add_argument("--end", default="", help="Polygon history end YYYY-MM-DD.")
    ap.add_argument("--throttle-s", type=float, default=13.0, help="Polygon free-tier pacing.")
    return ap


def _floats(text: str) -> List[float]:
    return [float(x) for x in text.split(",") if x.strip() != ""]


def _ints(text: str) -> List[int]:
    return [int(float(x)) for x in text.split(",") if x.strip() != ""]


def load_data(args: argparse.Namespace, tickers: List[str]) -> Dict[str, Sequence[Bar]]:
    if args.source == "yahoo":
        feed = YahooFeed()
        data = feed.fetch_many(tickers, interval=args.interval, lookback=args.lookback, prepost=not args.no_prepost)
    else:
        settings = Settings(api_key=args.api_key)
        feed = PolygonFeed(settings, settings.resolve_api_key())
        if not args.start or not args.end:
            raise SystemExit("[ERROR] --start and --end are required for --source polygon")
        start = dt.date.fromisoformat(args.start)
        end = dt.date.fromisoformat(args.end)
        data = {}
        for ticker in tickers:
            print(f"  fetching {ticker} {start}..{end} from Polygon (throttled {args.throttle_s}s)...")
            data[ticker] = feed.fetch_history(ticker, start, end, throttle_s=args.throttle_s)
    return {t: b for t, b in data.items() if b}


def main(argv: list[str] | None = None) -> None:
    enable_utf8_console()
    args = build_parser().parse_args(argv)
    tickers = parse_tickers(args.tickers)
    if not tickers:
        print("[ERROR] no tickers", file=sys.stderr)
        sys.exit(2)

    print(f"Loading {args.source} data for {len(tickers)} tickers...")
    data = load_data(args, tickers)
    if not data:
        print("[ERROR] no data returned.", file=sys.stderr)
        sys.exit(1)
    for ticker, bars in data.items():
        print(f"  {ticker:<6} {len(bars):>6} bars  {bars[0].ts:%Y-%m-%d} -> {bars[-1].ts:%Y-%m-%d}")

    base_settings = Settings()
    grid = {
        "hold_minutes": _ints(args.hold_grid),
        "min_move_zscore": _floats(args.zscore_grid),
        "stop_atr": _floats(args.stop_grid),
        "target_atr": _floats(args.target_grid),
        "min_price_change_pct": _floats(args.min_price_change_grid),
    }
    base_bt_kwargs = {
        "mode": args.mode,
        "fee_bps": args.fee_bps,
        "slippage_bps": args.slippage_bps,
        "borrow_rate_annual_pct": args.borrow_rate_annual_pct,
    }
    combos = 1
    for values in grid.values():
        combos *= max(1, len(values))
    print(f"\nGrid: {combos} combinations | costs: fee={args.fee_bps} slip={args.slippage_bps}bps "
          f"borrow={args.borrow_rate_annual_pct}%/yr\n")

    if args.action == "sweep":
        rows = parameter_sweep(data, base_settings, grid, base_bt_kwargs)
        rows.sort(key=lambda r: default_objective(r.result), reverse=True)
        print("=" * 78)
        print("PARAMETER SWEEP (sorted by total return; look for a robust plateau, not a spike)")
        print("=" * 78)
        print(f"{'total%':>8} {'avg%':>7} {'win%':>6} {'PF':>6} {'n':>4}  params")
        for row in rows[: args.top]:
            res = row.result
            pf = "inf" if res.profit_factor == float("inf") else f"{res.profit_factor:.2f}"
            print(f"{res.total_return_pct:>8.2f} {res.avg_return_pct:>7.3f} {res.win_rate * 100:>6.1f} "
                  f"{pf:>6} {res.n_trades:>4}  {row.label()}")
        finite = [r for r in rows if r.result.n_trades >= 5]
        if finite:
            avg = sum(r.result.avg_return_pct for r in finite) / len(finite)
            pos = sum(1 for r in finite if r.result.avg_return_pct > 0)
            print(f"\nrobustness: {pos}/{len(finite)} settings have positive expectancy; "
                  f"mean expectancy across grid = {avg:+.3f}%/trade")
    else:
        result = walk_forward(data, base_settings, grid, folds=args.folds, base_bt_kwargs=base_bt_kwargs)
        print("=" * 78)
        print(result.summary())


if __name__ == "__main__":
    main()
