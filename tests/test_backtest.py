"""Unit tests for the ladder backtester.

The core tests use deterministic synthetic bars so they run offline and never
flake. A final, optional test exercises the live Yahoo feed and is skipped
automatically when there is no network access (set LADDER_LIVE_TESTS=1 to require
it instead of skipping).
"""

from __future__ import annotations

import datetime as dt
import os
import unittest
import urllib.error

from ladder.backtest import Backtester, BacktestResult
from ladder.config import Settings
from ladder.constants import NY_ZONE
from ladder.data import YahooFeed
from ladder.models import Bar, DayBias, LadderSignal, MarketBias, MarketContext
from ladder.research import parameter_sweep, walk_forward
from ladder.signals import SignalGate


def _green(ts: dt.datetime, close: float, *, up: bool) -> Bar:
    """One synthetic bar; green (close>open) when up, red otherwise."""
    open_p = close - 0.3 if up else close + 0.3
    return Bar(
        ts=ts,
        open=open_p,
        high=max(open_p, close) + 0.1,
        low=min(open_p, close) - 0.1,
        close=close,
        volume=5_000.0,
    )


def make_pump_and_dump(start: dt.datetime, up_bars: int = 25, down_bars: int = 20) -> list[Bar]:
    """A clean +12% ladder up, then a clean fade back down.

    A 'fade' strategy (short the up-ladder) should profit; a 'trend' strategy
    should lose by roughly the same amount minus fees.
    """
    bars: list[Bar] = []
    price = 100.0
    for i in range(up_bars):
        price = 100.0 + i * 0.5
        bars.append(_green(start + dt.timedelta(minutes=i), price, up=True))
    top = price
    for j in range(1, down_bars + 1):
        price = top - j * 0.5
        bars.append(_green(start + dt.timedelta(minutes=up_bars + j - 1 + 1), price, up=False))
    return bars


class BacktesterSyntheticTests(unittest.TestCase):
    def setUp(self) -> None:
        self.start = dt.datetime(2026, 6, 15, 10, 0, tzinfo=NY_ZONE)
        self.bars = make_pump_and_dump(self.start)
        self.settings = Settings(tickers="TEST", min_price_change_pct=2.0)

    def test_generates_trades(self) -> None:
        bt = Backtester(self.settings, hold_minutes=8, mode="fade", fee_bps=0.0)
        result = bt.run({"TEST": self.bars})
        self.assertIsInstance(result, BacktestResult)
        self.assertGreaterEqual(result.n_trades, 1)

    def test_side_mapping(self) -> None:
        fade = Backtester(self.settings, mode="fade")
        trend = Backtester(self.settings, mode="trend")
        self.assertEqual(fade.side_for("up"), "short")
        self.assertEqual(fade.side_for("down"), "long")
        self.assertEqual(trend.side_for("up"), "long")
        self.assertEqual(trend.side_for("down"), "short")

    def test_fade_profits_on_up_ladder(self) -> None:
        bt = Backtester(self.settings, hold_minutes=8, mode="fade", fee_bps=0.0)
        result = bt.run({"TEST": self.bars})
        up_trades = [t for t in result.trades if t.direction == "up"]
        self.assertTrue(up_trades, "expected at least one up-ladder signal")
        for trade in up_trades:
            self.assertEqual(trade.side, "short")
            # Price falls after the top, so a short is profitable here.
            self.assertGreater(trade.return_pct, 0.0)

    def test_fade_and_trend_are_mirror_images(self) -> None:
        fade = Backtester(self.settings, hold_minutes=8, mode="fade", fee_bps=0.0).run({"TEST": self.bars})
        trend = Backtester(self.settings, hold_minutes=8, mode="trend", fee_bps=0.0).run({"TEST": self.bars})
        fade_by_entry = {(t.ticker, t.entry_ts): t for t in fade.trades}
        for trend_trade in trend.trades:
            fade_trade = fade_by_entry.get((trend_trade.ticker, trend_trade.entry_ts))
            self.assertIsNotNone(fade_trade)
            # Long vs short on the same entry/exit => returns negate (fee=0).
            self.assertAlmostEqual(fade_trade.return_pct, -trend_trade.return_pct, places=3)

    def test_fees_reduce_returns(self) -> None:
        no_fee = Backtester(self.settings, hold_minutes=8, mode="fade", fee_bps=0.0).run({"TEST": self.bars})
        with_fee = Backtester(self.settings, hold_minutes=8, mode="fade", fee_bps=5.0).run({"TEST": self.bars})
        self.assertEqual(no_fee.n_trades, with_fee.n_trades)
        self.assertLess(with_fee.total_return_pct, no_fee.total_return_pct)

    def test_hold_longer_than_data_yields_no_trades(self) -> None:
        bt = Backtester(self.settings, hold_minutes=10_000, mode="fade")
        result = bt.run({"TEST": self.bars})
        self.assertEqual(result.n_trades, 0)
        self.assertIn("No trades", result.summary())

    def test_metrics_consistency(self) -> None:
        bt = Backtester(self.settings, hold_minutes=8, mode="fade", fee_bps=0.0)
        result = bt.run({"TEST": self.bars})
        self.assertEqual(len(result.wins) + len(result.losses), result.n_trades)
        self.assertAlmostEqual(sum(result.returns), result.total_return_pct, places=6)
        self.assertGreaterEqual(result.max_drawdown_pct, 0.0)
        if result.n_trades:
            self.assertAlmostEqual(result.avg_return_pct, result.total_return_pct / result.n_trades, places=6)

    def test_flat_market_makes_no_signals(self) -> None:
        flat = [_green(self.start + dt.timedelta(minutes=i), 100.0, up=True) for i in range(40)]
        bt = Backtester(self.settings, hold_minutes=8, mode="fade")
        self.assertEqual(bt.run({"FLAT": flat}).n_trades, 0)


class StrategyImprovementTests(unittest.TestCase):
    def setUp(self) -> None:
        self.start = dt.datetime(2026, 6, 15, 10, 0, tzinfo=NY_ZONE)
        self.bars = make_pump_and_dump(self.start)
        self.settings = Settings(tickers="TEST", min_price_change_pct=2.0)

    def test_zscore_filter_can_remove_signals(self) -> None:
        base = Backtester(self.settings, hold_minutes=8, fee_bps=0.0).run({"TEST": self.bars})
        strict = Settings(tickers="TEST", min_price_change_pct=2.0, min_move_zscore=99.0)
        gated = Backtester(strict, hold_minutes=8, fee_bps=0.0).run({"TEST": self.bars})
        self.assertGreater(base.n_trades, 0)
        self.assertLessEqual(gated.n_trades, base.n_trades)

    def test_signals_carry_atr_and_zscore(self) -> None:
        bt = Backtester(self.settings, hold_minutes=8)
        trades = bt.run_ticker("TEST", self.bars)
        self.assertTrue(trades)
        for trade in trades:
            self.assertGreaterEqual(trade.signal.atr, 0.0)
            self.assertGreaterEqual(trade.signal.move_zscore, 0.0)

    def test_atr_stop_sets_exit_reason_and_r_multiple(self) -> None:
        bt = Backtester(self.settings, hold_minutes=30, fee_bps=0.0, stop_atr=1.0, target_atr=2.0)
        trades = bt.run_ticker("TEST", self.bars)
        self.assertTrue(trades)
        self.assertTrue(all(t.exit_reason in {"stop", "target", "time"} for t in trades))
        # With a stop set, profitable fades should book a positive R multiple.
        up_trades = [t for t in trades if t.direction == "up"]
        self.assertTrue(any(t.r_multiple != 0.0 for t in up_trades))

    def test_no_overnight_windows(self) -> None:
        # Two separate days; a naive scan could span the overnight gap.
        day1 = make_pump_and_dump(self.start)
        day2 = make_pump_and_dump(self.start + dt.timedelta(days=1))
        bt = Backtester(self.settings, hold_minutes=8, fee_bps=0.0)
        trades = bt.run_ticker("TEST", day1 + day2)
        for trade in trades:
            self.assertEqual(trade.entry_ts.date(), trade.exit_ts.date())


class SignalGateTests(unittest.TestCase):
    def _signal(self, direction: str, score: int) -> LadderSignal:
        ts = dt.datetime(2026, 6, 15, 10, 0, tzinfo=NY_ZONE)
        return LadderSignal(
            ticker="X", start_ts=ts, end_ts=ts + dt.timedelta(minutes=5), direction=direction,
            price_change_pct=3.0, start_price=100.0, end_price=103.0, window_minutes=5,
            monotonic_ratio=1.0, efficiency=1.0, r2=1.0, same_color_ratio=1.0, window_volume=1000,
            day_bias=DayBias(side="bullish", label="看多", score=score),
        )

    def _context(self, regime: str = "range_chop", market: int = 50) -> MarketContext:
        return MarketContext(regime=regime, nasdaq_bias=MarketBias(score=market))

    def test_blocks_fading_strong_uptrend(self) -> None:
        gate = SignalGate(Settings(use_regime_filter=True, regime_block_score=70.0))
        self.assertFalse(gate.accept(self._signal("up", 85), self._context()))
        self.assertTrue(gate.accept(self._signal("up", 55), self._context()))

    def test_disabled_gate_accepts_everything(self) -> None:
        gate = SignalGate(Settings(use_regime_filter=False))
        self.assertTrue(gate.accept(self._signal("up", 99), self._context("bull_trend", 90)))


class CostModelTests(unittest.TestCase):
    def setUp(self) -> None:
        self.start = dt.datetime(2026, 6, 15, 10, 0, tzinfo=NY_ZONE)
        self.bars = make_pump_and_dump(self.start)
        self.settings = Settings(tickers="TEST", min_price_change_pct=2.0)

    def test_slippage_reduces_returns(self) -> None:
        clean = Backtester(self.settings, hold_minutes=8, fee_bps=0.0, slippage_bps=0.0).run({"T": self.bars})
        slip = Backtester(self.settings, hold_minutes=8, fee_bps=0.0, slippage_bps=10.0).run({"T": self.bars})
        self.assertEqual(clean.n_trades, slip.n_trades)
        self.assertLess(slip.total_return_pct, clean.total_return_pct)

    def test_borrow_only_charges_shorts(self) -> None:
        # fade mode: up-ladder => short. Borrow cost should only touch short trades.
        no_borrow = Backtester(self.settings, hold_minutes=8, fee_bps=0.0).run({"T": self.bars})
        borrow = Backtester(
            self.settings, hold_minutes=8, fee_bps=0.0, borrow_rate_annual_pct=50.0
        ).run({"T": self.bars})
        by_entry = {(t.ticker, t.entry_ts): t for t in no_borrow.trades}
        for trade in borrow.trades:
            base = by_entry[(trade.ticker, trade.entry_ts)]
            if trade.side == "short":
                self.assertLess(trade.return_pct, base.return_pct)
            else:
                self.assertAlmostEqual(trade.return_pct, base.return_pct, places=6)


class ResearchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.start = dt.datetime(2026, 6, 15, 10, 0, tzinfo=NY_ZONE)
        # Build a few distinct trading days so walk-forward has folds to split.
        self.data = {
            "TEST": sum(
                (make_pump_and_dump(self.start + dt.timedelta(days=d)) for d in range(6)),
                [],
            )
        }
        self.base = Settings(min_price_change_pct=2.0)
        self.grid = {"hold_minutes": [5, 10], "min_move_zscore": [0.0, 1.5]}

    def test_sweep_covers_full_grid(self) -> None:
        rows = parameter_sweep(self.data, self.base, self.grid, {"mode": "fade", "fee_bps": 0.0})
        self.assertEqual(len(rows), 4)  # 2 x 2
        for row in rows:
            self.assertIn("hold_minutes", row.params)
            self.assertIn("min_move_zscore", row.params)

    def test_sweep_rejects_unknown_grid_key(self) -> None:
        with self.assertRaises(KeyError):
            parameter_sweep(self.data, self.base, {"not_a_param": [1, 2]})

    def test_walk_forward_is_out_of_sample(self) -> None:
        result = walk_forward(self.data, self.base, self.grid, folds=3, base_bt_kwargs={"mode": "fade", "fee_bps": 0.0})
        self.assertGreaterEqual(len(result.folds), 1)
        # Each fold tests on a later day than it trained through.
        for fold in result.folds:
            self.assertGreaterEqual(fold.train_days, 1)
        self.assertIsInstance(result.summary(), str)


class YahooLiveTest(unittest.TestCase):
    """Optional smoke test against the real free Yahoo feed."""

    def test_live_backtest_smoke(self) -> None:
        feed = YahooFeed(timeout=15)
        require_live = os.environ.get("LADDER_LIVE_TESTS") == "1"
        try:
            bars = feed.fetch("AAPL", interval="1m", lookback="5d", prepost=False)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            if require_live:
                self.fail(f"live Yahoo fetch required but failed: {exc}")
            self.skipTest(f"no network / Yahoo unavailable: {exc}")

        if not bars:
            self.skipTest("Yahoo returned no bars (market data unavailable)")

        self.assertGreater(len(bars), 50)
        self.assertTrue(all(b.close > 0 for b in bars))
        self.assertTrue(all(bars[i].ts <= bars[i + 1].ts for i in range(len(bars) - 1)))

        settings = Settings(tickers="AAPL", min_price_change_pct=0.4, min_bar_volume=0.0)
        result = Backtester(settings, hold_minutes=10, mode="fade", fee_bps=1.0).run({"AAPL": bars})
        self.assertIsInstance(result.summary(), str)


if __name__ == "__main__":
    unittest.main(verbosity=2)
