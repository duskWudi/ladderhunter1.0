"""Email alert sink (optional SMTP mirror of console signals)."""

from __future__ import annotations

import os
import smtplib
import sys
from email.message import EmailMessage
from typing import Sequence

from ..config import Settings
from ..models import LadderSignal, MarketContext


class EmailNotifier:
    """Sends fresh signals via SMTP when fully configured."""

    def __init__(self, settings: Settings) -> None:
        env = os.environ.get
        self.enabled = settings.email_alerts
        self.smtp_host = (settings.smtp_host or env("LADDER_SMTP_HOST") or "").strip()
        self.smtp_port = int(settings.smtp_port or env("LADDER_SMTP_PORT") or 587)
        self.smtp_user = (settings.smtp_user or env("LADDER_SMTP_USER") or "").strip()
        self.smtp_password = (settings.smtp_password or env("LADDER_SMTP_PASSWORD") or "").strip()
        self.from_addr = (settings.email_from or env("LADDER_EMAIL_FROM") or "").strip()
        self.to_addr = (settings.email_to or env("LADDER_EMAIL_TO") or "").strip()
        self.last_error = ""

    def ready(self) -> bool:
        return all((self.from_addr, self.to_addr, self.smtp_host, self.smtp_user, self.smtp_password))

    def send(self, signals: Sequence[LadderSignal], context: MarketContext) -> None:
        if not self.enabled or not signals:
            return
        if not self.ready():
            self.last_error = "Email is enabled but SMTP settings are incomplete."
            print(f"[WARN] {self.last_error}", file=sys.stderr)
            return
        msg = EmailMessage()
        msg["From"] = self.from_addr
        msg["To"] = self.to_addr
        msg["Subject"] = (
            signals[0].alert_text(include_time=False) if len(signals) == 1 else f"Ladder Alert: {len(signals)} signals"
        )
        msg.set_content("\n".join(signal.alert_text() for signal in signals))
        try:
            with smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=20) as smtp:
                smtp.starttls()
                smtp.login(self.smtp_user, self.smtp_password)
                smtp.send_message(msg)
            self.last_error = ""
        except Exception as exc:  # noqa: BLE001 - reported, never fatal
            self.last_error = str(exc)
            print(f"[WARN] email send failed: {exc}", file=sys.stderr)
