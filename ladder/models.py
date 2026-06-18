"""Core data models for bars, snapshots, biases, and signals."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .utils import format_hhmm


@dataclass(slots=True)
class Bar:
    ts: dt.datetime
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass(slots=True)
class Snapshot:
    ticker: str
    latest_time: str
    latest_price: float
    lookback_change_pct: float
    session_change_pct: float
    efficiency: float


@dataclass(slots=True)
class DayBias:
    side: str = "neutral"
    label: str = "Neutral/中性"
    score: Optional[int] = None
    reason: str = "loading"


@dataclass(slots=True)
class MarketBias:
    side: str = "neutral"
    label_cn: str = "Neutral/中性"
    score: int = 50
    drivers: str = "loading"
    components: List[Dict[str, Any]] = field(default_factory=list)


@dataclass(slots=True)
class MarketContext:
    regime: str = "loading"
    market_session_pct: float = 0.0
    summary: str = "no proxy data"
    nasdaq_bias: MarketBias = field(default_factory=MarketBias)


@dataclass(slots=True)
class LadderSignal:
    ticker: str
    start_ts: dt.datetime
    end_ts: dt.datetime
    direction: str
    price_change_pct: float
    start_price: float
    end_price: float
    window_minutes: int
    monotonic_ratio: float
    efficiency: float
    r2: float
    same_color_ratio: float
    window_volume: int
    move_zscore: float = 0.0  # move size in units of expected window volatility
    atr: float = 0.0  # average true range at the signal bar (price units)
    position_qty: int = 0
    day_bias: DayBias = field(default_factory=DayBias)

    @property
    def time_window(self) -> str:
        return f"{format_hhmm(self.start_ts)}-{format_hhmm(self.end_ts)}"

    @property
    def key(self) -> str:
        return (
            f"{self.ticker}|{self.end_ts.date().isoformat()}|{self.time_window}"
            f"|{self.direction}|{self.price_change_pct:.4f}"
        )

    @property
    def action(self) -> str:
        if self.direction == "up":
            return "Short rally/做空回撤"
        if self.direction == "down":
            return "Long dip/做多反弹"
        return "Watch/观察"

    def alert_text(self, include_time: bool = True) -> str:
        move_word = (
            "up/涨幅" if self.direction == "up"
            else "down/跌幅" if self.direction == "down"
            else "move/波动"
        )
        qty_text = f", qty/数量 {self.position_qty}" if self.position_qty > 0 else ""
        text = f"{self.action} {self.ticker}{qty_text}, {move_word} {abs(self.price_change_pct):.3f}%"
        if include_time:
            text += f", time/时间 {self.time_window}"
        return text

    def console_line(self) -> str:
        arrow = "▲" if self.direction == "up" else "▼" if self.direction == "down" else "•"
        bias = self.day_bias
        bias_text = f"{bias.label}{f' {bias.score}' if bias.score is not None else ''}"
        return (
            f"{arrow} {self.action} {self.ticker:<6} "
            f"{self.price_change_pct:+.2f}%  {self.time_window} ({self.window_minutes}m)  "
            f"${self.start_price:g}->${self.end_price:g}  "
            f"qty {self.position_qty}  | stock/个股 {bias_text}  "
            f"| R² {self.r2:.2f} E {self.efficiency:.2f} M {self.monotonic_ratio:.2f}"
        )
