"""Polygon-compatible minute-bar data feed."""

from __future__ import annotations

import concurrent.futures as futures
import datetime as dt
import json
import time
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Tuple

from ..constants import NY_ZONE, USER_AGENT
from ..config import Settings
from ..models import Bar
from ..utils import safe_float


class PolygonFeed:
    """Thin Polygon aggregates client with threaded multi-ticker fetch."""

    def __init__(self, settings: Settings, api_key: str) -> None:
        self.base_url = settings.base_url.rstrip("/")
        self.adjusted = settings.adjusted
        self.timeout = settings.timeout
        self.workers = max(1, settings.workers)
        self.api_key = api_key

    def _request_json(self, path: str, params: Dict[str, Any]) -> Dict[str, Any]:
        url = f"{self.base_url}{path}?{urllib.parse.urlencode(params)}"
        req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        if str(payload.get("status") or "").upper() in {"ERROR", "NOT_AUTHORIZED"}:
            raise RuntimeError(str(payload.get("error") or payload.get("message") or "Polygon error"))
        return payload

    def fetch_minute_bars(self, ticker: str, start_dt: dt.datetime, end_dt: dt.datetime) -> List[Bar]:
        start_ms = int(start_dt.astimezone(dt.timezone.utc).timestamp() * 1000)
        end_ms = int(end_dt.astimezone(dt.timezone.utc).timestamp() * 1000)
        path = f"/v2/aggs/ticker/{urllib.parse.quote(ticker, safe='')}/range/1/minute/{start_ms}/{end_ms}"
        payload = self._request_json(
            path,
            {"adjusted": "true" if self.adjusted else "false", "sort": "asc", "limit": "50000", "apiKey": self.api_key},
        )
        bars: List[Bar] = []
        for row in payload.get("results") or []:
            ts_ms = row.get("t")
            open_p, close_p = safe_float(row.get("o")), safe_float(row.get("c"))
            if ts_ms is None or open_p is None or close_p is None:
                continue
            ts = dt.datetime.fromtimestamp(float(ts_ms) / 1000.0, tz=dt.timezone.utc).astimezone(NY_ZONE)
            bars.append(
                Bar(
                    ts=ts,
                    open=open_p,
                    high=safe_float(row.get("h")) or close_p,
                    low=safe_float(row.get("l")) or close_p,
                    close=close_p,
                    volume=float(safe_float(row.get("v")) or 0.0),
                )
            )
        return bars

    def fetch_history(
        self,
        ticker: str,
        start_date: dt.date,
        end_date: dt.date,
        chunk_days: int = 30,
        throttle_s: float = 0.0,
    ) -> List[Bar]:
        """Fetch many months of minute bars by paging in ``chunk_days`` windows.

        Polygon caps each aggregates response at 50k bars (~1-3 months of 1m data),
        so long backtests must page. Set ``throttle_s`` (e.g. 13s) to stay under the
        free tier's 5 requests/minute limit.
        """
        by_ts: Dict[dt.datetime, Bar] = {}
        cursor = start_date
        while cursor <= end_date:
            chunk_end = min(end_date, cursor + dt.timedelta(days=chunk_days - 1))
            start_dt = dt.datetime.combine(cursor, dt.time(0, 0), tzinfo=NY_ZONE)
            end_dt = dt.datetime.combine(chunk_end, dt.time(23, 59), tzinfo=NY_ZONE)
            for bar in self.fetch_minute_bars(ticker, start_dt, end_dt):
                by_ts[bar.ts] = bar
            cursor = chunk_end + dt.timedelta(days=1)
            if throttle_s > 0 and cursor <= end_date:
                time.sleep(throttle_s)
        return [by_ts[ts] for ts in sorted(by_ts)]

    def fetch_many(
        self, ranges: Dict[str, Tuple[dt.datetime, dt.datetime]]
    ) -> Tuple[Dict[str, List[Bar]], Dict[str, str]]:
        incoming: Dict[str, List[Bar]] = {}
        errors: Dict[str, str] = {}
        if not ranges:
            return incoming, errors

        def one(item: Tuple[str, Tuple[dt.datetime, dt.datetime]]):
            ticker, (start_dt, end_dt) = item
            try:
                return ticker, self.fetch_minute_bars(ticker, start_dt, end_dt), ""
            except Exception as exc:  # noqa: BLE001 - surfaced to the caller
                return ticker, [], str(exc)

        with futures.ThreadPoolExecutor(max_workers=self.workers, thread_name_prefix="fetch") as pool:
            for ticker, bars, err in pool.map(one, ranges.items()):
                if err:
                    errors[ticker] = err
                else:
                    incoming[ticker] = bars
        return incoming, errors
