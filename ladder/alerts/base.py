"""Notifier protocol shared by all alert sinks."""

from __future__ import annotations

from typing import Protocol, Sequence, runtime_checkable

from ..models import LadderSignal, MarketContext


@runtime_checkable
class Notifier(Protocol):
    """Anything that can deliver a batch of fresh signals."""

    def send(self, signals: Sequence[LadderSignal], context: MarketContext) -> None: ...
