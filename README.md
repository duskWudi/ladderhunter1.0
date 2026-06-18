# LadderHunter

> Intraday **ladder-pattern** scanner & backtester for US equities — a small, fast, fully-typed quant research stack.
>
> 一个面向美股的日内"梯形/单边连续"形态扫描 + 回测框架。

[![Python](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Code style](https://img.shields.io/badge/style-typed%20%7C%20dataclasses-informational.svg)](#)
[![Status](https://img.shields.io/badge/status-research-orange.svg)](#disclaimer)

![LadderHunter live console demo](docs/demo.png)

> Output is **bilingual (English / 中文)** — see the live console above.

LadderHunter detects clean, near-monotonic intraday price runs ("ladders") — the kind of
over-extended moves that often **mean-revert** — and turns them into ranked, actionable signals.
It ships as a proper package with a live console scanner, an event-driven backtester with
realistic costs, and out-of-sample research tooling (parameter sweeps + walk-forward).

It contains **no API keys, accounts, emails, or personal paths** — safe to share.

---

## Why "ladder"?

A *ladder* is a run of consecutive bars marching in one direction with little retracement —
price climbing (or dropping) one rung at a time. The strategy scores how "clean" a run is and,
by default, **fades** the over-extension (mean reversion); it can also be flipped to **trend**
(momentum continuation).

The cleanliness of a run is quantified by several point-in-time, O(1) features (computed with
prefix sums so the whole day scans in a single pass):

| Feature | Meaning |
| --- | --- |
| **Monotonic ratio** | Fraction of steps moving with the trend |
| **Efficiency** | Net move ÷ path length (1.0 = a perfectly straight line) |
| **R²** | How well a straight line fits the window (linearity) |
| **Same-color ratio** | Fraction of same-direction candles |
| **Move z-score** | Move size normalized by *local* volatility (over-extension filter) |
| **ATR** | Used for exits and volatility-aware position sizing |

A **market-regime gate** then suppresses fades that fight a strong prevailing trend, using a
weighted Nasdaq/leaders bias and a per-ticker day bias.

---

## Architecture

A clean separation of concerns, the way a real strategy is organized:

```
ladder/
├── config.py            run configuration (universe, thresholds, risk, alerts)
├── constants.py         shared constants
├── utils.py             dependency-free helpers
├── models.py            data models (Bar, Snapshot, *Bias, LadderSignal)
├── engine.py            orchestrator: feed → alpha → regime → risk → alerts
├── cli.py               argument parsing + live entry point
├── risk.py              position sizing (fixed notional or ATR-risk targeting)
├── backtest.py          event-driven backtester (ATR exits, costs, R-multiples)
├── research.py          parameter sweep + walk-forward validation
├── data/                market data layer
│   ├── feed.py          Polygon minute-bar feed (live + paged history)
│   ├── store.py         rolling in-memory bar store
│   └── yahoo.py         free Yahoo Finance feed (no API key)
├── signals/             signal generation
│   ├── ladder.py        ladder alpha (clean-trend detector, O(1) windows)
│   ├── regime.py        market regime + weighted Nasdaq / per-ticker bias
│   └── gate.py          regime gate (don't fade a strong trend)
└── alerts/              alert sinks
    ├── console.py
    └── email.py

shareable_live_ladder_dashboard.py   # thin launcher → ladder.cli.main()
run_backtest.py                      # single-sample backtest on free Yahoo data
run_research.py                      # parameter sweep / walk-forward
tests/                               # unit tests
```

---

## Quickstart

Requires **Python 3.10+**. The core scanner uses only the standard library; the data feeds
need `requests` (and `tzdata` on Windows).

```bash
pip install -r requirements.txt
```

### 1. Live console scanner (Polygon)

```bash
# Provide a Polygon key via --api-key or the POLYGON_API_KEY env var
py shareable_live_ladder_dashboard.py --api-key YOUR_POLYGON_KEY --tickers AAPL,NVDA,MSFT
```

Optional paper position sizing (prints share counts, no orders are placed):

```bash
py shareable_live_ladder_dashboard.py --tickers AAPL,NVDA --account-capital 50000
```

### 2. Backtest on free Yahoo data (no API key)

Yahoo serves ~7 days of 1-minute bars with no key — enough to sanity-check the signal:

```bash
py run_backtest.py --tickers AAPL,NVDA,TSLA,AMD --hold-minutes 10 --mode fade \
    --stop-atr 1.5 --target-atr 2.0 --slippage-bps 2 --per-ticker
```

### 3. Robustness research (sweep + walk-forward)

```bash
# Parameter robustness on free Yahoo data — look for a plateau, not a single spike
py run_research.py --action sweep --source yahoo --tickers AAPL,NVDA,TSLA

# Out-of-sample walk-forward on a long Polygon history
py run_research.py --action walkforward --source polygon \
    --start 2024-01-01 --end 2024-06-30 --tickers AAPL,NVDA --folds 5
```

---

## What you get out of a signal

Each signal is a complete, reviewable trade idea:

- **What** — ticker and side (fade short / trend long, etc.)
- **When** — the window timestamps that triggered it
- **How strong** — the cleanliness metrics + move z-score and regime context
- **How much** — optional share size from `--account-capital`, either fixed notional or
  sized so the ATR stop risks a fixed `% of equity` per trade (`risk_per_trade_pct`)

You stay in control: nothing is ever ordered — these are alerts you review.

---

## Backtester realism

The backtester is intentionally honest, so results aren't fantasy:

- **Per-day segmentation** — signals/trades never span the overnight gap.
- **Realistic costs** — per-leg fees, slippage (`--slippage-bps`), and prorated short
  **borrow cost** (`--borrow-rate-annual-pct`).
- **Exit model** — ATR stop-loss / take-profit, time stop, and intrabar fills.
- **Metrics** — win rate, average return, profit factor, max drawdown, average **R-multiple**,
  and an exit-reason breakdown.

### Walk-forward validation

`research.py` optimizes parameters on each in-sample fold and evaluates on the **next, unseen**
out-of-sample fold — the closest thing to honesty you can get from historical data, and a
guard against curve-fitting.

---

## Tests

```bash
py -m unittest discover -s tests -v
```

Covers the cost model, the over-extension/z-score filter, the regime gate, ATR exits &
R-multiples, the no-overnight-window invariant, and the sweep / walk-forward machinery.

---

## License

Released under the [MIT License](LICENSE).

---

## Disclaimer

This is **research and educational software, not investment advice**. Backtests are not
predictive of future results; intraday strategies are especially sensitive to costs,
liquidity, and microstructure that a bar-level simulation cannot fully capture. Use at your
own risk.
