"""Check both signs of the clock offset, missing timestamps and session boundaries."""
import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from clock_sync import Estimate, ServerClock, Timing, estimate, keep_previous, publish_time


class ClockTests(unittest.TestCase):
    def test_signed_offset_and_original_clock(self):
        for delta in (8.043, -12.71, 0):
            sent = datetime(2026, 12, 28, 8, 10, 0, tzinfo=timezone.utc)
            received = sent + timedelta(seconds=delta + .004)
            offset = Estimate(delta, .003, received.timestamp(), 30)
            t = Timing(sent, offset, received, 30, 30.002)
            self.assertAlmostEqual(t.process_ms, 2)
            self.assertAlmostEqual(t.from_send(t.accepted), 4)
            self.assertAlmostEqual(t.from_send(t.converted), 6)
            self.assertAlmostEqual(t.from_send(30.072), 76)  # 4 ms delivery + 72 ms on PC
            self.assertEqual(t.sent, sent)
            self.assertEqual(t.received, received)

    def test_prefer_short_rtts_and_reject_bad_probes(self):
        probes = [(.005, 8.044, 201, 1), (.002, 8.042, 202, 2),
                  (.003, 8.043, 203, 3), (.4, 8.188, 204, 4)]
        self.assertAlmostEqual(estimate(probes).offset, 8.043)
        self.assertIsNone(estimate(probes[:2]))
        self.assertIsNone(estimate(probes[:2] + [(.005, -1, 203, 3)]))
        self.assertIsNone(estimate(probes + [(.1, 8.043, 209, 5)]))
        self.assertIsNone(estimate([(.9, 1, 0, 0)] * 4))

    def test_no_fabricated_latency(self):
        now = datetime.now(timezone.utc)
        clock = Estimate(.010, .002, now.timestamp(), 50)
        for t in (Timing(None, clock, now, 50, 50.003), Timing(now, None, now, 50, 50.003),
                  Timing(now, clock, now, 50, 50.003)):
            self.assertIsNone(t.from_send(t.accepted))
            self.assertAlmostEqual(t.process_ms, 3)

    def test_noisy_refresh_does_not_replace_recent_low_rtt_estimate(self):
        prev = Estimate(8.037, .0025, 1000, 10)
        self.assertTrue(keep_previous(prev, Estimate(8.031, .020, 1060, 70)))
        self.assertFalse(keep_previous(prev, Estimate(8.036, .002, 1065, 75)))
        self.assertFalse(keep_previous(prev, Estimate(8.031, .020, 1092, 102)))
        self.assertFalse(keep_previous(prev, Estimate(.031, .020, 1060, 70)))

    def test_recheck_after_pc_step_or_expiry(self):
        for wall, tick in ((202, 1), (199, 1), (300, 100)):
            c = ServerClock(None)
            c.current = Estimate(1, .001, 200, 0)
            self.assertIsNotNone(c.at(200.5, .5))
            self.assertIsNone(c.at(wall, tick))
            self.assertTrue(c.retry.is_set())


class DispatchTests(unittest.IsolatedAsyncioTestCase):
    async def test_callback_context_is_per_publication(self):
        stamps = [datetime.now(timezone.utc), datetime.now(timezone.utc) + timedelta(seconds=1),
                  None, datetime(1601, 1, 1, tzinfo=timezone.utc)]
        async def send(i):
            msg = SimpleNamespace(PublishTime=stamps[i])
            return SimpleNamespace(Parameters=SimpleNamespace(NotificationMessage=msg))
        session = SimpleNamespace(publish=send)
        monitor = ServerClock(None)
        async def delayed():
            await asyncio.sleep(0)
            return publish_time.get()
        tasks = []
        with patch("clock_sync.probe", AsyncMock(side_effect=TimeoutError)):
            monitor.start(session)
            for i in range(len(stamps)):
                await session.publish(i)
                tasks.append(asyncio.create_task(delayed()))
            self.assertEqual(await asyncio.gather(*tasks), stamps[:2] + [None, None])
            self.assertIsNone(monitor.current)
            self.assertIn("측정 불가", monitor.message)
            monitor.stop()
            await asyncio.gather(monitor.task, return_exceptions=True)
