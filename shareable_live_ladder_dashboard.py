#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Launcher for the intraday ladder-pattern trading scanner (console edition).

The implementation lives in the ``ladder`` package, organized as a quant strategy:

    ladder/
        config.py            run configuration (universe, thresholds, risk, alerts)
        models.py            data models (Bar, Snapshot, *Bias, LadderSignal)
        data/                market data layer
            feed.py          Polygon-compatible minute-bar feed
            store.py         rolling in-memory bar store
        signals/             signal generation
            ladder.py        ladder alpha (clean-trend detector, O(1) windows)
            regime.py        market regime + weighted Nasdaq / per-ticker bias
        risk.py              position sizing
        alerts/              alert sinks (console, email)
        engine.py            orchestrator (feed -> alpha -> regime -> risk -> alerts)
        cli.py               argument parsing + entry point

What this tool intentionally does NOT contain:
    - API keys, email addresses, SMTP passwords
    - Personal account size or any user-specific file paths

Run example:
    py shareable_live_ladder_dashboard.py --api-key YOUR_POLYGON_KEY --tickers AAPL,NVDA,MSFT

Optional environment variables:
    POLYGON_API_KEY
    LADDER_SMTP_HOST  LADDER_SMTP_PORT  LADDER_SMTP_USER  LADDER_SMTP_PASSWORD
    LADDER_EMAIL_FROM  LADDER_EMAIL_TO

This is research software, not investment advice.
"""

from __future__ import annotations

from ladder.cli import main

if __name__ == "__main__":
    main()
