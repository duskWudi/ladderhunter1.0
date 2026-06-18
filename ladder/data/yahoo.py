"""Free Yahoo Finance minute-bar feed (no API key required).

Yahoo's public chart endpoint serves intraday 1-minute bars for roughly the last
7 days for US equities. It is rate-limited and unofficial, so it is used for
research/backtesting only -- the live scanner still uses Polygon.
"""

from __future__ import annotations

import datetime as dt
import json
import urllib.parse
import urllib.request
from typing import Dict, List

from ..constants import NY_ZONE, USER_AGENT
from ..models import Bar
from ..utils import safe_float

_BASE_URL = "https://query1.finance.yahoo.com/v8/finance/chart/"


class YahooFeed:
    """Fetches historical minute bars from Yahoo Finance for backtesting."""

    def __init__(self, timeout: int = 20) -> None:
        self.timeout = timeout

    def fetch(
        self,
        ticker: str,
        interval: str = "1m",
        lookback: str = "5d",
        prepost: bool = True,
    ) -> List[Bar]:
        params = {
            "interval": interval,
            "range": lookback,
            "includePrePost": "true" if prepost else "false",
        }
        url = f"{_BASE_URL}{urllib.parse.quote(ticker)}?{urllib.parse.urlencode(params)}"
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))

        chart = payload.get("chart") or {}
        if chart.get("error"):
            raise RuntimeError(f"Yahoo error for {ticker}: {chart['error']}")
        results = chart.get("result") or []
        if not results:
            return []

        result = results[0]
        timestamps = result.get("timestamp") or []
        quote = ((result.get("indicators") or {}).get("quote") or [{}])[0]
        opens = quote.get("open") or []
        highs = quote.get("high") or []
        lows = quote.get("low") or []
        closes = quote.get("close") or []
        volumes = quote.get("volume") or []

        bars: List[Bar] = []
        for i, epoch in enumerate(timestamps):
            open_p = safe_float(opens[i]) if i < len(opens) else None
            close_p = safe_float(closes[i]) if i < len(closes) else None
            if epoch is None or open_p is None or close_p is None:
                continue
            ts = dt.datetime.fromtimestamp(float(epoch), tz=dt.timezone.utc).astimezone(NY_ZONE)
            bars.append(
                Bar(
                    ts=ts,
                    open=open_p,
                    high=(safe_float(highs[i]) if i < len(highs) else None) or close_p,
                    low=(safe_float(lows[i]) if i < len(lows) else None) or close_p,
                    close=close_p,
                    volume=float((safe_float(volumes[i]) if i < len(volumes) else None) or 0.0),
                )
            )
        bars.sort(key=lambda bar: bar.ts)
        return bars

    def fetch_many(
        self,
        tickers: List[str],
        interval: str = "1m",
        lookback: str = "5d",
        prepost: bool = True,
    ) -> Dict[str, List[Bar]]:
        out: Dict[str, List[Bar]] = {}
        for ticker in tickers:
            try:
                out[ticker] = self.fetch(ticker, interval, lookback, prepost)
            except Exception as exc:  # noqa: BLE001 - skip unavailable tickers
                print(f"[WARN] Yahoo fetch failed for {ticker}: {exc}")
        return out

    def session_bars(self, bars: List[Bar], day: dt.date) -> List[Bar]:
        """Filter already-fetched bars down to a single trading day (NY date)."""
        return [bar for bar in bars if bar.ts.date() == day]
