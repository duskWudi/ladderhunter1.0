"""Ladder: an intraday ladder-pattern trading scanner organized as a quant strategy.

Pipeline:
    data feed  ->  signals (alpha)  ->  market regime (features)
               ->  risk (sizing)    ->  alerts (console/email)

All stages are wired together by ``ladder.engine.StrategyEngine``.
"""

from __future__ import annotations

from .backtest import Backtester, BacktestResult, Trade
from .config import Settings
from .engine import StrategyEngine
from .models import Bar, DayBias, LadderSignal, MarketBias, MarketContext, Snapshot
from .research import SweepRow, WalkForwardResult, parameter_sweep, walk_forward

__all__ = [
    "Settings",
    "StrategyEngine",
    "Backtester",
    "BacktestResult",
    "Trade",
    "parameter_sweep",
    "walk_forward",
    "SweepRow",
    "WalkForwardResult",
    "Bar",
    "Snapshot",
    "DayBias",
    "MarketBias",
    "MarketContext",
    "LadderSignal",
]

__version__ = "2.0.0"
