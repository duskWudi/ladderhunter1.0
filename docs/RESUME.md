# LadderHunter — Resume Summary

Copy-paste blurbs for a CV / portfolio. See the [project README](../README.md).

---

## Projects entry (full)

**LadderHunter — Intraday Equity Signal & Backtesting Engine**  ·  *Python*  ·  [github.com/duskWudi/ladderhunter1.0](https://github.com/duskWudi/ladderhunter1.0)

- Designed and built a modular, fully-typed Python quant research stack that detects intraday "ladder" (clean near-monotonic trend) patterns in US equities and emits ranked, actionable mean-reversion / momentum signals.
- Engineered an O(1) windowed feature pipeline using prefix sums (monotonic ratio, path efficiency, R², volatility-normalized move z-score, ATR), enabling a full trading day to be scanned in a single pass.
- Implemented an event-driven backtester with a realistic cost model (per-leg fees, slippage, prorated short-borrow), ATR-based stop/target/time exits, intrabar fills, R-multiple accounting, and per-day segmentation to eliminate look-ahead across overnight gaps.
- Added walk-forward (out-of-sample) validation and parameter-sweep robustness analysis to guard against overfitting, plus a market-regime gate driven by a weighted Nasdaq/sector-leader bias.
- Architected clean separation of concerns (data feed → alpha → regime → risk sizing → alerts → orchestrator) across Polygon and free Yahoo Finance feeds; covered by 20 unit tests with a bilingual (EN/中文) console.

**Tech:** Python 3.10+, dataclasses, `typing.Protocol`, `concurrent.futures`, `requests`, `zoneinfo`, `unittest`

---

## One-line version

> **LadderHunter** *(Python)* — Built a fully-typed intraday equity signal engine with an O(1) prefix-sum feature pipeline, an event-driven backtester with realistic costs and ATR exits, and walk-forward validation; clean 6-stage architecture, 20 unit tests. [github.com/duskWudi/ladderhunter1.0](https://github.com/duskWudi/ladderhunter1.0)
