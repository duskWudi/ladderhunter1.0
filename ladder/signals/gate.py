"""Regime gate: suppress fades that fight a strong prevailing trend.

The ladder strategy is a mean-reversion / fade. Its worst losses come from fading
a move that simply keeps going (a strong trend day). This gate uses the already
computed per-ticker day bias and the market regime to skip those setups.

It only ever *removes* trades, so it cannot manufacture look-ahead profit; it is a
risk filter, not an alpha source.
"""

from __future__ import annotations

from ..config import Settings
from ..models import LadderSignal, MarketContext


class SignalGate:
    def __init__(self, settings: Settings) -> None:
        self.enabled = settings.use_regime_filter
        self.block_score = settings.regime_block_score

    def accept(self, signal: LadderSignal, context: MarketContext) -> bool:
        if not self.enabled:
            return True

        score = signal.day_bias.score
        if score is not None:
            # Fading an up-ladder means going short; block it if the name is
            # already strongly bullish (high continuation risk). Symmetric short side.
            if signal.direction == "up" and score >= self.block_score:
                return False
            if signal.direction == "down" and score <= (100.0 - self.block_score):
                return False

        # Also avoid fading the whole market when it is trending hard.
        regime = context.regime
        market = context.nasdaq_bias.score
        if signal.direction == "up" and regime == "bull_trend" and market >= 60:
            return False
        if signal.direction == "down" and regime == "bear_trend" and market <= 40:
            return False
        return True
