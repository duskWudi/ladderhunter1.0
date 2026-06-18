"""Small, dependency-free helpers shared across the package."""

from __future__ import annotations

import datetime as dt
import math
from typing import Any, Iterable, List, Optional, Tuple


def normalize_ticker(value: Any) -> str:
    return str(value or "").strip().upper().replace("/", ".")


def dedupe_keep_order(values: Iterable[str]) -> List[str]:
    seen: set[str] = set()
    out: List[str] = []
    for value in values:
        item = normalize_ticker(value)
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def parse_tickers(value: str) -> List[str]:
    return dedupe_keep_order(str(value or "").replace(";", ",").split(","))


def safe_float(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(number) else number


def clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def format_hhmm(value: dt.datetime) -> str:
    return value.strftime("%H:%M")


def bias_side(score: float, bull: float, bear: float) -> Tuple[str, str]:
    if score >= bull:
        return "bullish", "Bull/看多"
    if score <= bear:
        return "bearish", "Bear/看空"
    return "neutral", "Neutral/中性"


def parse_hhmm(value: str, fallback: dt.time) -> dt.time:
    try:
        hour, minute = str(value).split(":", 1)
        return dt.time(int(hour), int(minute))
    except (ValueError, AttributeError):
        return fallback
