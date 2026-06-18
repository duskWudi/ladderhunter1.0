"""Console alert sink: prints fresh signals to the terminal output bar."""

from __future__ import annotations

import datetime as dt
from typing import Sequence

from ..constants import NY_ZONE
from ..models import LadderSignal, MarketContext


class ConsoleNotifier:
    """Prints fresh signals to stdout."""

    def send(self, signals: Sequence[LadderSignal], context: MarketContext) -> None:
        if not signals:
            return
        bias = context.nasdaq_bias
        header = (
            f"[{dt.datetime.now(tz=NY_ZONE):%H:%M:%S}] {len(signals)} new signal(s)  "
            f"| market/大盘 {bias.label_cn} {bias.score}/100 | {context.regime}"
        )
        lines = [header] + [f"  {signal.console_line()}" for signal in signals]
        print("\n".join(lines), flush=True)
