"""Event-driven backtest for the ladder strategy.

Replays detected ladder signals against historical minute bars and simulates a
simple entry/exit:

    * entry  -> close of the signal's final bar (the bar that confirms the ladder)
    * exit   -> close ``hold_minutes`` bars later
    * side   -> "fade"  : up-ladder => short, down-ladder => long  (default; matches
                 the action text 做空回撤 / 做多反弹)
                "trend" : up-ladder => long,  down-ladder => short

Round-trip transaction cost (``fee_bps``, applied on both legs) is deducted from
each trade. This is a research approximation, not a live execution model.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Dict, List, Sequence

from .config import Settings
from .models import Bar, LadderSignal
from .signals import LadderDetector


@dataclass(slots=True)
class Trade:
    ticker: str
    direction: str  # signal direction: "up" / "down"
    side: str  # position actually taken: "long" / "short"
    entry_ts: dt.datetime
    entry_price: float
    exit_ts: dt.datetime
    exit_price: float
    hold_minutes: int  # bars actually held until exit
    return_pct: float  # net of fees
    exit_reason: str  # "stop" / "target" / "time"
    r_multiple: float  # return measured in units of risk (0 if no stop)
    signal: LadderSignal

    @property
    def is_win(self) -> bool:
        return self.return_pct > 0.0


@dataclass(slots=True)
class BacktestResult:
    trades: List[Trade] = field(default_factory=list)
    hold_minutes: int = 0
    mode: str = "fade"
    fee_bps: float = 0.0

    @property
    def n_trades(self) -> int:
        return len(self.trades)

    @property
    def returns(self) -> List[float]:
        return [trade.return_pct for trade in self.trades]

    @property
    def wins(self) -> List[float]:
        return [r for r in self.returns if r > 0.0]

    @property
    def losses(self) -> List[float]:
        return [r for r in self.returns if r <= 0.0]

    @property
    def win_rate(self) -> float:
        return len(self.wins) / self.n_trades if self.n_trades else 0.0

    @property
    def total_return_pct(self) -> float:
        return sum(self.returns)

    @property
    def avg_return_pct(self) -> float:
        return self.total_return_pct / self.n_trades if self.n_trades else 0.0

    @property
    def avg_win_pct(self) -> float:
        return sum(self.wins) / len(self.wins) if self.wins else 0.0

    @property
    def avg_loss_pct(self) -> float:
        return sum(self.losses) / len(self.losses) if self.losses else 0.0

    @property
    def profit_factor(self) -> float:
        gross_loss = abs(sum(self.losses))
        if gross_loss <= 0.0:
            return float("inf") if self.wins else 0.0
        return sum(self.wins) / gross_loss

    @property
    def expectancy_pct(self) -> float:
        return self.avg_return_pct

    @property
    def max_drawdown_pct(self) -> float:
        """Max peak-to-trough drop of the cumulative (additive) equity curve."""
        peak = 0.0
        equity = 0.0
        max_dd = 0.0
        for r in self.returns:
            equity += r
            peak = max(peak, equity)
            max_dd = max(max_dd, peak - equity)
        return max_dd

    @property
    def avg_r_multiple(self) -> float:
        rs = [t.r_multiple for t in self.trades if t.r_multiple]
        return sum(rs) / len(rs) if rs else 0.0

    def exit_breakdown(self) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for trade in self.trades:
            counts[trade.exit_reason] = counts.get(trade.exit_reason, 0) + 1
        return counts

    def by_ticker(self) -> Dict[str, "BacktestResult"]:
        buckets: Dict[str, List[Trade]] = {}
        for trade in self.trades:
            buckets.setdefault(trade.ticker, []).append(trade)
        return {
            ticker: BacktestResult(trades, self.hold_minutes, self.mode, self.fee_bps)
            for ticker, trades in buckets.items()
        }

    def summary(self) -> str:
        if not self.trades:
            return "No trades generated (no qualifying signals had enough forward bars)."
        pf = self.profit_factor
        pf_text = "inf" if pf == float("inf") else f"{pf:.2f}"
        lines = [
            f"mode={self.mode} hold={self.hold_minutes}m fee={self.fee_bps:.1f}bps",
            f"trades       : {self.n_trades}",
            f"win rate     : {self.win_rate * 100:.1f}%",
            f"avg return   : {self.avg_return_pct:+.3f}%  (expectancy/trade)",
            f"avg win/loss : {self.avg_win_pct:+.3f}% / {self.avg_loss_pct:+.3f}%",
            f"total return : {self.total_return_pct:+.2f}%  (sum of trade returns)",
            f"profit factor: {pf_text}",
            f"max drawdown : {self.max_drawdown_pct:.2f}%",
        ]
        if self.avg_r_multiple:
            lines.append(f"avg R-multiple: {self.avg_r_multiple:+.2f}R")
        if any(t.exit_reason != "time" for t in self.trades):
            breakdown = ", ".join(f"{k}={v}" for k, v in sorted(self.exit_breakdown().items()))
            lines.append(f"exits        : {breakdown}")
        return "\n".join(lines)


class Backtester:
    """Generates ladder signals and simulates trades with a stop/target/time exit.

    Bars are segmented by trading day so no window or hold ever crosses an
    overnight gap. Exits are evaluated bar-by-bar using each bar's high/low:

        * ``stop_atr``/``target_atr`` > 0 enable an ATR-based bracket order.
        * ``hold_minutes`` is always the time stop (max bars held).
        * When both stop and target could trigger inside one bar, the stop is
          assumed to fill first (conservative).
    """

    # Regular-session trading minutes per year (252 days * 390 min), used to
    # prorate the annual borrow rate down to a per-minute holding cost.
    _TRADING_MINUTES_PER_YEAR = 252 * 390

    def __init__(
        self,
        settings: Settings,
        hold_minutes: int = 15,
        mode: str = "fade",
        fee_bps: float = 1.0,
        stop_atr: float = 0.0,
        target_atr: float = 0.0,
        slippage_bps: float = 0.0,
        borrow_rate_annual_pct: float = 0.0,
    ) -> None:
        if mode not in {"fade", "trend"}:
            raise ValueError("mode must be 'fade' or 'trend'")
        self.settings = settings
        self.hold_minutes = max(1, int(hold_minutes))
        self.mode = mode
        self.fee = fee_bps / 10_000.0  # commission per leg, fraction of notional
        self.fee_bps = fee_bps
        self.slippage = max(0.0, slippage_bps) / 10_000.0  # per leg, fraction of notional
        self.borrow_rate = max(0.0, borrow_rate_annual_pct) / 100.0  # annualized, shorts only
        self.stop_atr = max(0.0, stop_atr)
        self.target_atr = max(0.0, target_atr)
        self.detector = LadderDetector(settings)

    def _net_return_pct(self, side: str, gross: float, hold_bars: int) -> float:
        """Gross return minus round-trip commission, slippage, and short borrow."""
        cost = 2.0 * (self.fee + self.slippage)  # entry + exit, both legs
        if side == "short" and self.borrow_rate > 0:
            cost += self.borrow_rate * (hold_bars / self._TRADING_MINUTES_PER_YEAR)
        return (gross - cost) * 100.0

    def side_for(self, direction: str) -> str:
        if self.mode == "fade":
            return "short" if direction == "up" else "long"
        return "long" if direction == "up" else "short"

    @staticmethod
    def _segment_by_day(bars: Sequence[Bar]) -> List[List[Bar]]:
        days: Dict[dt.date, List[Bar]] = {}
        for bar in sorted(bars, key=lambda b: b.ts):
            days.setdefault(bar.ts.date(), []).append(bar)
        return [days[day] for day in sorted(days)]

    def _simulate_exit(self, day_bars: Sequence[Bar], entry_i: int, side: str, atr: float) -> tuple:
        """Return (exit_index, exit_price, reason) for one trade within a day."""
        entry = day_bars[entry_i].close
        stop = target = None
        if self.stop_atr > 0 and atr > 0:
            stop = entry - self.stop_atr * atr if side == "long" else entry + self.stop_atr * atr
        if self.target_atr > 0 and atr > 0:
            target = entry + self.target_atr * atr if side == "long" else entry - self.target_atr * atr

        last_i = min(entry_i + self.hold_minutes, len(day_bars) - 1)
        for i in range(entry_i + 1, last_i + 1):
            bar = day_bars[i]
            if side == "long":
                if stop is not None and bar.low <= stop:
                    return i, stop, "stop"
                if target is not None and bar.high >= target:
                    return i, target, "target"
            else:
                if stop is not None and bar.high >= stop:
                    return i, stop, "stop"
                if target is not None and bar.low <= target:
                    return i, target, "target"
        return last_i, day_bars[last_i].close, "time"

    def run_ticker(self, ticker: str, bars: Sequence[Bar]) -> List[Trade]:
        trades: List[Trade] = []
        for day_bars in self._segment_by_day(bars):
            if len(day_bars) <= self.hold_minutes:
                continue
            index = {bar.ts: i for i, bar in enumerate(day_bars)}
            for signal in self.detector.scan(ticker, day_bars):
                entry_i = index.get(signal.end_ts)
                if entry_i is None or entry_i + 1 >= len(day_bars):
                    continue
                entry_price = day_bars[entry_i].close
                if entry_price <= 0:
                    continue
                side = self.side_for(signal.direction)
                exit_i, exit_price, reason = self._simulate_exit(day_bars, entry_i, side, signal.atr)
                if exit_price <= 0:
                    continue
                move = exit_price / entry_price - 1.0
                gross = move if side == "long" else -move
                net = self._net_return_pct(side, gross, exit_i - entry_i)
                r_multiple = 0.0
                if self.stop_atr > 0 and signal.atr > 0:
                    risk_pct = (self.stop_atr * signal.atr / entry_price) * 100.0
                    r_multiple = net / risk_pct if risk_pct > 0 else 0.0
                trades.append(
                    Trade(
                        ticker=ticker,
                        direction=signal.direction,
                        side=side,
                        entry_ts=signal.end_ts,
                        entry_price=entry_price,
                        exit_ts=day_bars[exit_i].ts,
                        exit_price=round(exit_price, 4),
                        hold_minutes=exit_i - entry_i,
                        return_pct=round(net, 4),
                        exit_reason=reason,
                        r_multiple=round(r_multiple, 3),
                        signal=signal,
                    )
                )
        return trades

    def run(self, bars_by_ticker: Dict[str, Sequence[Bar]]) -> BacktestResult:
        all_trades: List[Trade] = []
        for ticker, bars in bars_by_ticker.items():
            all_trades.extend(self.run_ticker(ticker, bars))
        all_trades.sort(key=lambda trade: trade.entry_ts)
        return BacktestResult(all_trades, self.hold_minutes, self.mode, self.fee_bps)
