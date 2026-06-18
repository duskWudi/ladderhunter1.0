"""Alert sinks for fresh signals (console, email)."""

from __future__ import annotations

from .base import Notifier
from .console import ConsoleNotifier
from .email import EmailNotifier

__all__ = ["Notifier", "ConsoleNotifier", "EmailNotifier"]
