"""Strategy engine: orchestrates feed -> alpha -> regime -> risk -> alerts on a loop."""

from __future__ import annotations

import datetime as dt
import sys
import time
from typing import Dict, List, Optional, Sequence, Tuple

from .alerts import ConsoleNotifier, EmailNotifier, Notifier
from .config import Settings
from .constants import NY_ZONE
from .data import BarStore, PolygonFeed
from .models import LadderSignal, MarketContext
from .risk import PositionSizer
from .signals import LadderDetector, MarketAnalyzer, SignalGate
from .utils import parse_hhmm


class StrategyEngine:
    """Wires the components together and runs the refresh loop."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.api_key = settings.resolve_api_key()
        self.monitor_tickers = settings.monitor_tickers()
        self.fetch_tickers = settings.fetch_tickers()

        # Pipeline stages.
        self.feed = PolygonFeed(settings, self.api_key)
        self.store = BarStore()
        self.detector = LadderDetector(settings)
        self.analyzer = MarketAnalyzer(settings)
        self.gate = SignalGate(settings)
        self.sizer = PositionSizer(settings)
        self.notifiers: List[Notifier] = [ConsoleNotifier(), EmailNotifier(settings)]

        # Loop state.
        self.seen_alert_keys: set[str] = set()
        self.last_scan_date: Optional[dt.date] = None
        self.primed = False

    # -- public API ------------------------------------------------------- #
    def run(self) -> None:
        print(
            f"Ladder scanner online | monitor={len(self.monitor_tickers)} tickers "
            f"| fetch={len(self.fetch_tickers)} | refresh={self.settings.refresh_seconds}s",
            flush=True,
        )
        print("Press Ctrl+C to stop.\n", flush=True)
        try:
            while True:
                self.refresh_once()
                if self.settings.once:
                    return
                time.sleep(max(1, self.settings.refresh_seconds))
        except KeyboardInterrupt:
            print("\nStopping scanner...", flush=True)

    def refresh_once(self) -> None:
        try:
            now_ny = dt.datetime.now(tz=NY_ZONE)
            scan_date = self._resolve_scan_date(now_ny)
            if self.last_scan_date is not None and self.last_scan_date != scan_date:
                self._reset_for_new_day()
            self.last_scan_date = scan_date

            errors = self._update_data(scan_date, now_ny)
            context = self.analyzer.build_context(self.store)
            signals = self._generate_signals(context)

            fresh = self._take_fresh(signals)
            if fresh:
                self._notify(fresh, context)
            if self.settings.verbose:
                self._print_status(now_ny, signals, errors, context)
            self.primed = True
        except Exception as exc:  # noqa: BLE001 - keep the loop alive
            print(f"[ERROR] refresh failed: {exc}", file=sys.stderr, flush=True)

    # -- pipeline stages -------------------------------------------------- #
    def _update_data(self, scan_date: dt.date, now_ny: dt.datetime) -> Dict[str, str]:
        start_dt, end_dt = self._session_bounds(scan_date, now_ny)
        ranges = self.store.update_ranges(self.fetch_tickers, start_dt, end_dt)
        incoming, errors = self.feed.fetch_many(ranges)
        for ticker, bars in incoming.items():
            self.store.merge(ticker, bars)
        return errors

    def _generate_signals(self, context: MarketContext) -> List[LadderSignal]:
        """Alpha -> per-ticker bias feature -> regime gate -> position sizing."""
        signals: List[LadderSignal] = []
        for ticker in self.monitor_tickers:
            bars = self.store.get(ticker)
            raw = self.detector.scan(ticker, bars)
            if not raw:
                continue
            bias = self.analyzer.day_bias(ticker, bars, context)
            for signal in raw:
                signal.day_bias = bias
                if not self.gate.accept(signal, context):
                    continue
                self.sizer.apply(signal)
                signals.append(signal)
        signals.sort(key=lambda s: (s.end_ts, abs(s.price_change_pct)), reverse=True)
        return signals[: self.settings.max_rows]

    def _take_fresh(self, signals: Sequence[LadderSignal]) -> List[LadderSignal]:
        fresh: List[LadderSignal] = []
        for signal in signals:
            if signal.key in self.seen_alert_keys:
                continue
            self.seen_alert_keys.add(signal.key)
            # Suppress the initial historical dump when priming is enabled.
            if not self.settings.prime_alerts_on_start or self.primed:
                fresh.append(signal)
        return fresh[: max(1, self.settings.max_alert_rows)]

    def _notify(self, signals: Sequence[LadderSignal], context: MarketContext) -> None:
        for notifier in self.notifiers:
            try:
                notifier.send(signals, context)
            except Exception as exc:  # noqa: BLE001 - one sink must not break others
                print(f"[WARN] notifier {type(notifier).__name__} failed: {exc}", file=sys.stderr, flush=True)

    # -- helpers ---------------------------------------------------------- #
    def _reset_for_new_day(self) -> None:
        self.store.reset()
        self.seen_alert_keys.clear()
        self.primed = False

    def _print_status(
        self,
        now_ny: dt.datetime,
        signals: Sequence[LadderSignal],
        errors: Dict[str, str],
        context: MarketContext,
    ) -> None:
        loaded = self.store.loaded_count(self.monitor_tickers)
        err = f" | warnings={len(errors)}" if errors else ""
        print(
            f"[{now_ny:%H:%M:%S}] loaded {loaded}/{len(self.monitor_tickers)} "
            f"| active signals={len(signals)} | {context.summary}{err}",
            flush=True,
        )

    def _resolve_scan_date(self, now_ny: dt.datetime) -> dt.date:
        value = self.settings.scan_date
        if not value or value.lower() == "auto":
            date_value = now_ny.date()
            while date_value.weekday() >= 5:
                date_value -= dt.timedelta(days=1)
            return date_value
        return dt.date.fromisoformat(value)

    def _session_bounds(self, scan_date: dt.date, now_ny: dt.datetime) -> Tuple[dt.datetime, dt.datetime]:
        start_time = parse_hhmm(self.settings.start_time, dt.time(4, 0))
        start_dt = dt.datetime.combine(scan_date, start_time, tzinfo=NY_ZONE)
        if self.settings.end_time.lower() == "auto" and scan_date == now_ny.date():
            end_dt = now_ny
        else:
            end_time = parse_hhmm(self.settings.end_time, dt.time(20, 0))
            end_dt = dt.datetime.combine(scan_date, end_time, tzinfo=NY_ZONE)
        return start_dt, max(start_dt, end_dt)
