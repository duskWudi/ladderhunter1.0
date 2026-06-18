"""Market-regime features: proxy snapshots, weighted Nasdaq bias, per-ticker day bias."""

from __future__ import annotations

import datetime as dt
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..constants import DEFAULT_MEGA_CAP_TICKERS, DEFAULT_SEMI_TICKERS
from ..config import Settings
from ..data import BarStore
from ..models import Bar, DayBias, MarketBias, MarketContext, Snapshot
from ..utils import bias_side, clamp, format_hhmm, parse_tickers


class MarketAnalyzer:
    """Computes per-ticker snapshots, market regime, and weighted Nasdaq bias."""

    def __init__(self, settings: Settings) -> None:
        self.lookback = max(5, settings.context_lookback_minutes)
        self.context_tickers = parse_tickers(settings.market_context_tickers)
        self.bias_tickers = parse_tickers(settings.nasdaq_bias_tickers)
        self.mega = parse_tickers(DEFAULT_MEGA_CAP_TICKERS)
        self.semi = parse_tickers(DEFAULT_SEMI_TICKERS)

    @staticmethod
    def snapshot(ticker: str, bars: Sequence[Bar], lookback_minutes: int) -> Optional[Snapshot]:
        if len(bars) < 2:
            return None
        latest_price = bars[-1].close
        first_price = bars[0].close
        if first_price <= 0 or latest_price <= 0:
            return None
        cutoff = bars[-1].ts - dt.timedelta(minutes=lookback_minutes)
        window = [bar for bar in bars if bar.ts >= cutoff]
        if len(window) < 2:
            window = list(bars[-min(len(bars), max(2, lookback_minutes)):])
        lookback_start = window[0].close
        lookback_change = (latest_price / lookback_start - 1.0) * 100.0 if lookback_start > 0 else 0.0
        session_change = (latest_price / first_price - 1.0) * 100.0
        path = sum(
            abs(window[i].close / window[i - 1].close - 1.0) * 100.0
            for i in range(1, len(window))
            if window[i - 1].close > 0
        )
        efficiency = abs(lookback_change) / path if path > 0 else 0.0
        return Snapshot(
            ticker=ticker,
            latest_time=format_hhmm(bars[-1].ts),
            latest_price=round(latest_price, 4),
            lookback_change_pct=round(lookback_change, 3),
            session_change_pct=round(session_change, 3),
            efficiency=round(clamp(efficiency), 3),
        )

    def build_context(self, store: BarStore) -> MarketContext:
        proxies = {
            ticker: snap
            for ticker in self.context_tickers
            if (snap := self.snapshot(ticker, store.get(ticker), self.lookback))
        }
        if proxies:
            lookbacks = [s.lookback_change_pct for s in proxies.values()]
            sessions = [s.session_change_pct for s in proxies.values()]
            effs = [s.efficiency for s in proxies.values()]
            market_lookback = sum(lookbacks) / len(lookbacks)
            market_session = sum(sessions) / len(sessions)
            market_eff = sum(effs) / len(effs)
        else:
            market_lookback = market_session = market_eff = 0.0
        regime = self._classify_regime(market_lookback, market_session, market_eff)
        parts = [f"{t} {s.lookback_change_pct:+.2f}%" for t, s in sorted(proxies.items())]
        return MarketContext(
            regime=regime,
            market_session_pct=round(market_session, 3),
            summary=f"{regime}; {', '.join(parts) if parts else 'no proxy data'}",
            nasdaq_bias=self._weighted_bias(store),
        )

    @staticmethod
    def _classify_regime(lookback_pct: float, session_pct: float, efficiency: float) -> str:
        if abs(lookback_pct) < 0.15 or efficiency < 0.30:
            if session_pct > 0.50:
                return "bull_bias_chop"
            if session_pct < -0.50:
                return "bear_bias_chop"
            return "range_chop"
        return "bull_trend" if lookback_pct > 0 else "bear_trend"

    @staticmethod
    def _snapshot_score(snap: Snapshot) -> float:
        score = 50.0 + 27.0 * math.tanh(snap.session_change_pct / 0.75)
        score += 20.0 * math.tanh(snap.lookback_change_pct / 0.35)
        score += 6.0 * (snap.efficiency - 0.5) * (1.0 if snap.lookback_change_pct >= 0 else -1.0)
        return clamp(score, 0.0, 100.0)

    def _basket_score(
        self, members: Sequence[str], snapshots: Dict[str, Snapshot]
    ) -> Tuple[Optional[float], Dict[str, int]]:
        values: List[float] = []
        up = down = flat = 0
        for ticker in members:
            snap = snapshots.get(ticker)
            if not snap:
                continue
            values.append(self._snapshot_score(snap))
            if snap.session_change_pct > 0.05:
                up += 1
            elif snap.session_change_pct < -0.05:
                down += 1
            else:
                flat += 1
        if not values:
            return None, {"up": 0, "down": 0, "flat": 0, "count": 0}
        return sum(values) / len(values), {"up": up, "down": down, "flat": flat, "count": len(values)}

    def _weighted_bias(self, store: BarStore) -> MarketBias:
        snapshots = {
            ticker: snap
            for ticker in self.bias_tickers
            if (snap := self.snapshot(ticker, store.get(ticker), self.lookback))
        }
        if not snapshots:
            return MarketBias()

        components = [
            ("QQQ", 0.35, ["QQQ"]),
            ("SPY", 0.10, ["SPY"]),
            ("Mega", 0.25, self.mega),
            ("Semi", 0.20, self.semi),
            ("All", 0.10, self.bias_tickers),
        ]
        total = total_weight = 0.0
        details: List[Dict[str, Any]] = []
        for name, weight, members in components:
            score, breadth = self._basket_score(members, snapshots)
            if score is None:
                continue
            total += score * weight
            total_weight += weight
            details.append({"name": name, "weight": weight, "score": round(score, 1), "breadth": breadth})

        score = total / total_weight if total_weight else 50.0
        side, label_cn = bias_side(score, bull=58.0, bear=42.0)
        return MarketBias(
            side=side,
            label_cn=label_cn,
            score=int(round(clamp(score, 0.0, 100.0))),
            drivers=self._bias_drivers(snapshots, details),
            components=details,
        )

    @staticmethod
    def _bias_drivers(snapshots: Dict[str, Snapshot], details: List[Dict[str, Any]]) -> str:
        parts: List[str] = []
        for ticker in ("QQQ", "SPY"):
            snap = snapshots.get(ticker)
            if snap:
                parts.append(f"{ticker} {snap.session_change_pct:+.2f}%/{snap.lookback_change_pct:+.2f}%")
        for detail in details:
            if detail["name"] in {"Mega", "Semi"} and detail["breadth"]["count"]:
                breadth = detail["breadth"]
                parts.append(f"{detail['name']} {breadth['up']}/{breadth['count']} green")
        return "; ".join(parts) if parts else "loading"

    def day_bias(self, ticker: str, bars: Sequence[Bar], context: MarketContext) -> DayBias:
        snap = self.snapshot(ticker, bars, self.lookback)
        if not snap:
            return DayBias()
        vwap_change = self._vwap_change(bars) or 0.0
        market_session = context.market_session_pct
        score = (
            0.42 * (50.0 + 38.0 * math.tanh(snap.session_change_pct / 1.00))
            + 0.25 * (50.0 + 32.0 * math.tanh(snap.lookback_change_pct / 0.45))
            + 0.23 * (50.0 + 30.0 * math.tanh(vwap_change / 0.35))
            + 0.10 * (50.0 + 24.0 * math.tanh((snap.session_change_pct - market_session) / 0.75))
        )
        score = clamp(score, 0.0, 100.0)
        side, label_cn = bias_side(score, bull=52.0, bear=48.0)
        return DayBias(
            side=side,
            label=label_cn,
            score=int(round(score)),
            reason=(
                f"day {snap.session_change_pct:+.2f}%; {self.lookback}m {snap.lookback_change_pct:+.2f}%; "
                f"vwap {vwap_change:+.2f}%; market {market_session:+.2f}%"
            ),
        )

    @staticmethod
    def _vwap_change(bars: Sequence[Bar]) -> Optional[float]:
        if not bars:
            return None
        latest = bars[-1].close
        weighted = sum(bar.close * bar.volume for bar in bars if bar.volume > 0)
        volume = sum(bar.volume for bar in bars if bar.volume > 0)
        vwap = weighted / volume if volume > 0 else sum(bar.close for bar in bars) / len(bars)
        return (latest / vwap - 1.0) * 100.0 if vwap > 0 else None
