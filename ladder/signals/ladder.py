"""Ladder alpha: detect clean monotonic intraday trend windows.

The detector is pure signal generation. It does not size positions or attach
market bias -- those are separate concerns handled downstream (risk + regime).
"""

from __future__ import annotations

import datetime as dt
import math
from typing import List, Sequence

from ..config import Settings
from ..models import Bar, LadderSignal
from ..utils import clamp


class _Prefix:
    """Per-ticker cumulative sums enabling O(1) window quality evaluation."""

    __slots__ = (
        "n", "vol", "lowvol", "abs_delta", "pos_delta", "ge", "le",
        "sy", "syy", "si", "sii", "siy", "sr", "srr",
    )

    def __init__(self, bars: Sequence[Bar], min_volume: float) -> None:
        n = len(bars)
        self.n = n
        # +1 length prefix arrays (index k covers bars[0:k]).
        self.vol = [0.0] * (n + 1)
        self.lowvol = [0] * (n + 1)
        self.ge = [0] * (n + 1)
        self.le = [0] * (n + 1)
        self.sy = [0.0] * (n + 1)
        self.syy = [0.0] * (n + 1)
        self.si = [0.0] * (n + 1)
        self.sii = [0.0] * (n + 1)
        self.siy = [0.0] * (n + 1)
        # Delta / return arrays are keyed by bar index (value at bar i uses bar i-1).
        self.abs_delta = [0.0] * n
        self.pos_delta = [0] * n
        self.sr = [0.0] * n  # prefix sum of 1-bar pct returns
        self.srr = [0.0] * n  # prefix sum of squared pct returns
        for i, bar in enumerate(bars):
            close = bar.close
            self.vol[i + 1] = self.vol[i] + bar.volume
            self.lowvol[i + 1] = self.lowvol[i] + (1 if min_volume > 0 and bar.volume < min_volume else 0)
            self.ge[i + 1] = self.ge[i] + (1 if close >= bar.open else 0)
            self.le[i + 1] = self.le[i] + (1 if close <= bar.open else 0)
            self.sy[i + 1] = self.sy[i] + close
            self.syy[i + 1] = self.syy[i] + close * close
            self.si[i + 1] = self.si[i] + i
            self.sii[i + 1] = self.sii[i] + i * i
            self.siy[i + 1] = self.siy[i] + i * close
            if i > 0:
                prev_close = bars[i - 1].close
                delta = close - prev_close
                self.abs_delta[i] = self.abs_delta[i - 1] + abs(delta)
                self.pos_delta[i] = self.pos_delta[i - 1] + (1 if delta > 0 else 0)
                ret = (close / prev_close - 1.0) if prev_close > 0 else 0.0
                self.sr[i] = self.sr[i - 1] + ret
                self.srr[i] = self.srr[i - 1] + ret * ret

    def return_vol(self, end: int, window: int) -> float:
        """Std-dev of 1-bar pct returns over the ``window`` bars ending at index ``end``.

        Uses only data up to ``end`` (point-in-time, no look-ahead). Returns a
        fraction (not %). Returns 0.0 when there are too few samples.
        """
        start = max(0, end - window)
        count = end - start  # number of returns in (start, end]
        if count < 5:
            return 0.0
        mean = (self.sr[end] - self.sr[start]) / count
        var = (self.srr[end] - self.srr[start]) / count - mean * mean
        return math.sqrt(var) if var > 0 else 0.0

    def r2(self, a: int, b: int) -> float:
        """R^2 of a linear fit over closes[a:b+1]; x uses absolute index (shift-invariant)."""
        n = b - a + 1
        if n < 2:
            return 0.0
        sum_x = self.si[b + 1] - self.si[a]
        sum_y = self.sy[b + 1] - self.sy[a]
        ss_xx = (self.sii[b + 1] - self.sii[a]) - sum_x * sum_x / n
        ss_yy = (self.syy[b + 1] - self.syy[a]) - sum_y * sum_y / n
        if ss_xx <= 0 or ss_yy <= 0:
            return 0.0
        ss_xy = (self.siy[b + 1] - self.siy[a]) - sum_x * sum_y / n
        return clamp((ss_xy * ss_xy) / (ss_xx * ss_yy))


class LadderDetector:
    """Finds clean monotonic price-ladder windows within a session."""

    def __init__(self, settings: Settings) -> None:
        self.min_window = max(2, settings.min_window_minutes)
        self.max_window = max(self.min_window, settings.max_window_minutes)
        self.min_move = abs(settings.min_price_change_pct)
        self.min_volume = settings.min_bar_volume
        self.min_monotonic = settings.min_monotonic_ratio
        self.min_efficiency = settings.min_efficiency
        self.min_r2 = settings.min_r2
        self.min_same_color = settings.min_same_color_ratio
        self.max_per_ticker = max(1, settings.max_windows_per_ticker)
        self.min_move_zscore = max(0.0, settings.min_move_zscore)
        self.vol_lookback = max(5, settings.vol_lookback_minutes)
        self.atr_window = max(1, settings.atr_window)

    def scan(self, ticker: str, bars: Sequence[Bar]) -> List[LadderSignal]:
        n = len(bars)
        if n < max(3, self.min_window):
            return []

        prefix = _Prefix(bars, self.min_volume)
        candidates: List[LadderSignal] = []
        for end_i in range(1, n):
            for length in range(self.min_window, self.max_window + 1):
                start_i = end_i - length + 1
                if start_i < 0:
                    break  # longer windows only get more out of range
                if prefix.lowvol[end_i + 1] - prefix.lowvol[start_i] > 0:
                    continue
                start_price = bars[start_i].close
                end_price = bars[end_i].close
                if start_price <= 0:
                    continue
                change_pct = (end_price / start_price - 1.0) * 100.0
                if abs(change_pct) < self.min_move:
                    continue

                direction = "up" if change_pct > 0 else "down"
                num_deltas = end_i - start_i
                same_dir = prefix.pos_delta[end_i] - prefix.pos_delta[start_i]
                if direction == "down":
                    same_dir = num_deltas - same_dir
                monotonic = same_dir / num_deltas if num_deltas else 0.0
                if monotonic < self.min_monotonic:
                    continue

                path = prefix.abs_delta[end_i] - prefix.abs_delta[start_i]
                efficiency = abs(end_price - start_price) / path if path > 0 else 0.0
                if efficiency < self.min_efficiency:
                    continue

                r2 = prefix.r2(start_i, end_i)
                if r2 < self.min_r2:
                    continue

                color_prefix = prefix.ge if direction == "up" else prefix.le
                same_color = (color_prefix[end_i + 1] - color_prefix[start_i]) / length
                if same_color < self.min_same_color:
                    continue

                # Volatility-normalized over-extension: only fade moves that are
                # large relative to the stock's own recent noise (point-in-time).
                zscore = self._move_zscore(prefix, start_i, change_pct, length)
                if self.min_move_zscore > 0.0 and zscore < self.min_move_zscore:
                    continue

                candidates.append(
                    LadderSignal(
                        ticker=ticker,
                        start_ts=bars[start_i].ts,
                        end_ts=bars[end_i].ts,
                        direction=direction,
                        price_change_pct=round(change_pct, 3),
                        start_price=round(start_price, 4),
                        end_price=round(end_price, 4),
                        window_minutes=length,
                        monotonic_ratio=round(monotonic, 3),
                        efficiency=round(efficiency, 3),
                        r2=round(r2, 3),
                        same_color_ratio=round(same_color, 3),
                        window_volume=int(prefix.vol[end_i + 1] - prefix.vol[start_i]),
                        move_zscore=round(zscore, 3),
                    )
                )
        kept = self._reduce_overlaps(candidates)
        self._attach_atr(bars, kept)
        return kept

    def _move_zscore(self, prefix: "_Prefix", start_i: int, change_pct: float, length: int) -> float:
        """How many expected window std-devs the move represents.

        Volatility is estimated from the lookback window *before* the move so the
        move itself does not inflate its own denominator.
        """
        sigma_1m = prefix.return_vol(start_i, self.vol_lookback)  # fraction / minute
        if sigma_1m <= 0.0:
            return 0.0
        expected_pct = sigma_1m * math.sqrt(max(1, length)) * 100.0
        return abs(change_pct) / expected_pct if expected_pct > 0 else 0.0

    def _attach_atr(self, bars: Sequence[Bar], signals: List[LadderSignal]) -> None:
        if not signals:
            return
        ts_index = {bar.ts: i for i, bar in enumerate(bars)}
        for signal in signals:
            end_i = ts_index.get(signal.end_ts)
            if end_i is not None:
                signal.atr = round(self._atr(bars, end_i), 4)

    def _atr(self, bars: Sequence[Bar], end_i: int) -> float:
        start = max(1, end_i - self.atr_window + 1)
        trs: List[float] = []
        for i in range(start, end_i + 1):
            prev_close = bars[i - 1].close
            high, low = bars[i].high, bars[i].low
            trs.append(max(high - low, abs(high - prev_close), abs(low - prev_close)))
        if not trs and end_i >= 0:
            trs.append(bars[end_i].high - bars[end_i].low)
        return sum(trs) / len(trs) if trs else 0.0

    def _reduce_overlaps(self, candidates: List[LadderSignal]) -> List[LadderSignal]:
        candidates.sort(key=lambda s: (s.end_ts, abs(s.price_change_pct)), reverse=True)
        kept: List[LadderSignal] = []
        for signal in candidates:
            if any(self._overlaps(signal, existing) for existing in kept):
                continue
            kept.append(signal)
            if len(kept) >= self.max_per_ticker:
                break
        return kept

    @staticmethod
    def _overlaps(a: LadderSignal, b: LadderSignal) -> bool:
        if a.ticker != b.ticker or a.direction != b.direction:
            return False
        overlap = max(dt.timedelta(0), min(a.end_ts, b.end_ts) - max(a.start_ts, b.start_ts)).total_seconds()
        shorter = max(60.0, min((a.end_ts - a.start_ts).total_seconds(), (b.end_ts - b.start_ts).total_seconds()))
        return overlap / shorter >= 0.50
