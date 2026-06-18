"""Research tools: parameter sweep + walk-forward (out-of-sample) validation.

These exist to fight the single biggest danger in this kind of work -- overfitting
a tiny sample. Two helpers:

* ``parameter_sweep`` runs the backtest across a grid and lets you inspect the
  *distribution* of results (is the edge robust, or only at one lucky setting?).
* ``walk_forward`` repeatedly optimizes on past data and measures the chosen
  parameters on the *next, unseen* slice -- the honest estimate of live behavior.

Grid keys may be either ``Settings`` fields (e.g. ``min_move_zscore``) or
``Backtester`` arguments (``hold_minutes``, ``mode``, ``fee_bps``, ``stop_atr``,
``target_atr``, ``slippage_bps``, ``borrow_rate_annual_pct``).
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import itertools
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Sequence, Tuple

from .backtest import Backtester, BacktestResult
from .config import Settings
from .models import Bar

_SETTINGS_FIELDS = set(Settings.__dataclass_fields__)  # type: ignore[attr-defined]
_BACKTESTER_KEYS = {
    "hold_minutes",
    "mode",
    "fee_bps",
    "stop_atr",
    "target_atr",
    "slippage_bps",
    "borrow_rate_annual_pct",
}

Objective = Callable[[BacktestResult], float]


def default_objective(result: BacktestResult) -> float:
    """Rank by total return, but require a minimum sample to avoid 1-trade flukes."""
    return result.total_return_pct if result.n_trades >= 5 else float("-inf")


@dataclass(slots=True)
class SweepRow:
    params: Dict[str, Any]
    result: BacktestResult

    def label(self) -> str:
        return ", ".join(f"{k}={v}" for k, v in self.params.items())


@dataclass(slots=True)
class FoldRecord:
    index: int
    train_days: int
    test_start: dt.date
    test_end: dt.date
    best_params: Dict[str, Any]
    oos: BacktestResult


@dataclass(slots=True)
class WalkForwardResult:
    folds: List[FoldRecord] = field(default_factory=list)
    oos: BacktestResult = field(default_factory=BacktestResult)

    def summary(self) -> str:
        lines = ["WALK-FORWARD (out-of-sample, aggregated):", self.oos.summary(), "", "per fold (OOS):"]
        for fold in self.folds:
            lines.append(
                f"  fold {fold.index}: {fold.test_start}..{fold.test_end}  "
                f"train_days={fold.train_days}  trades={fold.oos.n_trades}  "
                f"win={fold.oos.win_rate * 100:.0f}%  total={fold.oos.total_return_pct:+.2f}%  "
                f"[{', '.join(f'{k}={v}' for k, v in fold.best_params.items())}]"
            )
        return "\n".join(lines)


def _split_combo(base_settings: Settings, combo: Dict[str, Any]) -> Tuple[Settings, Dict[str, Any]]:
    settings_overrides = {k: v for k, v in combo.items() if k in _SETTINGS_FIELDS}
    bt_kwargs = {k: v for k, v in combo.items() if k in _BACKTESTER_KEYS}
    unknown = set(combo) - _SETTINGS_FIELDS - _BACKTESTER_KEYS
    if unknown:
        raise KeyError(f"unknown grid keys: {sorted(unknown)}")
    return dataclasses.replace(base_settings, **settings_overrides), bt_kwargs


def _make_backtester(base_settings: Settings, combo: Dict[str, Any], base_bt_kwargs: Dict[str, Any]) -> Backtester:
    settings, bt_kwargs = _split_combo(base_settings, combo)
    merged = {**base_bt_kwargs, **bt_kwargs}
    return Backtester(settings, **merged)


def parameter_sweep(
    bars_by_ticker: Dict[str, Sequence[Bar]],
    base_settings: Settings,
    grid: Dict[str, List[Any]],
    base_bt_kwargs: Dict[str, Any] | None = None,
) -> List[SweepRow]:
    base_bt_kwargs = base_bt_kwargs or {}
    keys = list(grid)
    rows: List[SweepRow] = []
    for values in itertools.product(*(grid[k] for k in keys)):
        combo = dict(zip(keys, values))
        backtester = _make_backtester(base_settings, combo, base_bt_kwargs)
        rows.append(SweepRow(combo, backtester.run(bars_by_ticker)))
    return rows


def _trading_days(bars_by_ticker: Dict[str, Sequence[Bar]]) -> List[dt.date]:
    days = {bar.ts.date() for bars in bars_by_ticker.values() for bar in bars}
    return sorted(days)


def _filter_days(bars_by_ticker: Dict[str, Sequence[Bar]], days: set) -> Dict[str, List[Bar]]:
    return {t: [b for b in bars if b.ts.date() in days] for t, bars in bars_by_ticker.items()}


def _chunk(seq: List[Any], n: int) -> List[List[Any]]:
    n = max(1, min(n, len(seq)))
    size, extra = divmod(len(seq), n)
    chunks, start = [], 0
    for i in range(n):
        end = start + size + (1 if i < extra else 0)
        chunks.append(seq[start:end])
        start = end
    return [c for c in chunks if c]


def walk_forward(
    bars_by_ticker: Dict[str, Sequence[Bar]],
    base_settings: Settings,
    grid: Dict[str, List[Any]],
    folds: int = 4,
    objective: Objective = default_objective,
    base_bt_kwargs: Dict[str, Any] | None = None,
) -> WalkForwardResult:
    """Anchored walk-forward: train on all days so far, test on the next chunk."""
    base_bt_kwargs = base_bt_kwargs or {}
    day_chunks = _chunk(_trading_days(bars_by_ticker), folds)
    records: List[FoldRecord] = []
    oos_trades = []

    for i in range(len(day_chunks) - 1):
        train_days = set().union(*day_chunks[: i + 1])
        test_days = set(day_chunks[i + 1])
        train_data = _filter_days(bars_by_ticker, train_days)
        test_data = _filter_days(bars_by_ticker, test_days)

        sweep = parameter_sweep(train_data, base_settings, grid, base_bt_kwargs)
        best = max(sweep, key=lambda row: objective(row.result))

        backtester = _make_backtester(base_settings, best.params, base_bt_kwargs)
        oos = backtester.run(test_data)
        oos_trades.extend(oos.trades)
        test_sorted = sorted(test_days)
        records.append(
            FoldRecord(
                index=i + 1,
                train_days=len(train_days),
                test_start=test_sorted[0],
                test_end=test_sorted[-1],
                best_params=best.params,
                oos=oos,
            )
        )

    oos_trades.sort(key=lambda trade: trade.entry_ts)
    aggregate = BacktestResult(oos_trades, base_bt_kwargs.get("hold_minutes", 0), base_bt_kwargs.get("mode", "fade"), 0.0)
    return WalkForwardResult(folds=records, oos=aggregate)
