"""Risk / position sizing layer."""

from __future__ import annotations

from typing import Iterable

from .config import Settings
from .models import LadderSignal


class PositionSizer:
    """Sizes a signal into a whole-share quantity.

    Two modes, kept separate from the alpha so sizing can evolve independently:

    * ``risk_per_trade_pct == 0`` -> fixed notional: ``capital // price``.
    * ``risk_per_trade_pct > 0``  -> volatility targeting: risk a fixed % of capital
      against an ATR-based stop, i.e. ``qty = (capital * risk%) / (stop_atr * ATR)``.
      This equalizes dollar risk across names of different volatility.
    """

    def __init__(self, settings: Settings, stop_atr: float = 1.0) -> None:
        self.account_capital = settings.account_capital
        self.risk_per_trade = max(0.0, settings.risk_per_trade_pct) / 100.0
        self.stop_atr = max(0.0, stop_atr)

    def apply(self, signal: LadderSignal) -> None:
        if self.account_capital <= 0 or signal.end_price <= 0:
            return
        if self.risk_per_trade > 0 and self.stop_atr > 0 and signal.atr > 0:
            risk_dollars = self.account_capital * self.risk_per_trade
            stop_distance = self.stop_atr * signal.atr
            signal.position_qty = int(risk_dollars / stop_distance) if stop_distance > 0 else 0
        else:
            signal.position_qty = int(self.account_capital // signal.end_price)

    def apply_all(self, signals: Iterable[LadderSignal]) -> None:
        for signal in signals:
            self.apply(signal)
