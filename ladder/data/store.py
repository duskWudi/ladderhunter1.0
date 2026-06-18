"""In-memory rolling store of minute bars per ticker."""

from __future__ import annotations

import datetime as dt
from typing import Dict, List, Sequence, Tuple

from ..models import Bar


class BarStore:
    """Holds merged minute bars per ticker and yields incremental fetch ranges."""

    def __init__(self) -> None:
        self._bars: Dict[str, List[Bar]] = {}

    def reset(self) -> None:
        self._bars.clear()

    def get(self, ticker: str) -> List[Bar]:
        return self._bars.get(ticker, [])

    def merge(self, ticker: str, new_bars: Sequence[Bar]) -> None:
        if not new_bars:
            return
        by_ts: Dict[dt.datetime, Bar] = {bar.ts: bar for bar in self._bars.get(ticker, [])}
        for bar in new_bars:
            by_ts[bar.ts] = bar
        self._bars[ticker] = [by_ts[ts] for ts in sorted(by_ts)]

    def loaded_count(self, tickers: Sequence[str]) -> int:
        return sum(1 for ticker in tickers if self._bars.get(ticker))

    def update_ranges(
        self, tickers: Sequence[str], start_dt: dt.datetime, end_dt: dt.datetime
    ) -> Dict[str, Tuple[dt.datetime, dt.datetime]]:
        """Compute the smallest fetch window per ticker to extend what we already hold."""
        ranges: Dict[str, Tuple[dt.datetime, dt.datetime]] = {}
        for ticker in tickers:
            bars = self._bars.get(ticker)
            fetch_start = max(start_dt, bars[-1].ts + dt.timedelta(minutes=1)) if bars else start_dt
            if fetch_start <= end_dt:
                ranges[ticker] = (fetch_start, end_dt)
        return ranges
