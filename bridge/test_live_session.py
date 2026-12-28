"""Publication and lifetime tests without a GUI or an OPC UA server."""
import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from live_session import LiveReceiver, complete_branch
from clock_sync import publish_time
from asyncua import ua
from receiver import address_key
from hd_usda_translator.mapping import make_rule


def source(i):
    uri, local = f"urn:test:{i % 3}", f"i={i}"
    return dict(identifier=address_key(uri, local), namespace_uri=uri, node_id=local,
                asset="OPC UA", metric=f"X{i}", unit="", data_type="Double")


class LiveTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        r = self.r = LiveReceiver(None, lambda: None)
        r.state, r.url = "Connected", "opc.tcp://example.invalid:4840"
        r.tags = [source(i) for i in range(500)]
        r.configure(object(), {t["identifier"] for t in r.tags}, {}, {})
        r.ready_selection = r.selection
        for i, tag in enumerate(r.tags):
            r._accept_sample(tag, ua.DataValue(ua.Variant(i / 500)))
        await asyncio.sleep(0)
        r.remap({key: make_rule(sample, f"Stream {i}", "Ratio", "%", input_unit="fraction")
                 for i, (key, sample) in enumerate(r.frame.snapshot.tags.items())})
        await asyncio.sleep(0)

    async def test_one_batch_one_publication_and_no_poll(self):
        r = self.r
        first = r.frame
        with patch.object(r, "publish", wraps=r.publish) as publish:
            for t in r.tags:
                r._accept_sample(t, ua.DataValue(ua.Variant(0.0)))
            await asyncio.sleep(0)
            self.assertEqual(publish.call_count, 1)
            self.assertEqual(len(r.frame.measurements), 500)
            self.assertTrue(all(m.status == "Live" and m.value == 0 for m in r.frame.measurements))
            self.assertTrue(any(m.value for m in first.measurements))
            await asyncio.sleep(.01)
            self.assertEqual(publish.call_count, 1)
            before = r.frame
            r._accept_sample(r.tags[-1], ua.DataValue(ua.Variant(.25)))
            await asyncio.sleep(0)
            self.assertEqual(publish.call_count, 2)
            self.assertEqual(sum(m.value for m in r.frame.measurements), 25)
            self.assertEqual(sum(t != before.converted[k] for k,t in r.frame.converted.items()), 1)

    async def test_edit_lost_connection_and_stop(self):
        r = self.r
        original = r.rules
        times = r.frame.timings.copy()
        r.remap({})
        await asyncio.sleep(0)
        self.assertEqual(times, r.frame.timings)
        self.assertEqual({m.status for m in r.frame.measurements}, {"Unmapped"})
        r.remap(original)
        await asyncio.sleep(0)
        self.assertEqual({m.status for m in r.frame.measurements}, {"Live"})
        r.state = "Reconnecting"
        r.lost()
        self.assertFalse(r.frame.timings)
        self.assertTrue(all(m.value is None and m.status=="Reconnecting" for m in r.frame.measurements))
        r.configure(None, set(), {}, {})
        await asyncio.sleep(0)
        self.assertIsNone(r.frame)

    async def test_unit_and_quality_changes(self):
        r = self.r
        bad = ua.DataValue(ua.Variant(.2), StatusCode=ua.StatusCode(ua.StatusCodes.BadOutOfService))
        r._accept_sample(r.tags[0], bad)
        await asyncio.sleep(0)
        self.assertEqual(r.frame.measurements[0].status, "Unavailable")
        self.assertEqual(r.frame.measurements[0].quality, "BadOutOfService")
        self.assertIsNone(r.frame.measurements[0].value)
        r._set_metadata(r.tags[0], "Double", "m", None)
        await asyncio.sleep(0)
        self.assertIsNone(r.frame.measurements[0].value)

    async def test_deferred_unit_check_preserves_notification_time(self):
        r = self.r
        tag = r.tags[0]
        k = tag["identifier"]
        r._node_tags["one"] = tag
        r._unit_nodes[k] = object()
        dv = ua.DataValue(ua.Variant(.75))
        sent = datetime.now(timezone.utc) - timedelta(milliseconds=7)
        token = publish_time.set(sent)
        try:
            r._accept_node("one", dv)
        finally:
            publish_time.reset(token)
        r._accept_sample(*r._pending_units.pop(k))
        await asyncio.sleep(0)
        key = (r.url, tag["namespace_uri"], tag["node_id"])
        self.assertEqual(r.frame.timings[key].sent, sent)
        self.assertEqual(r.frame.snapshot.tags[key].value, .75)

    def test_cache_only_complete_branches(self):
        c = SimpleNamespace(cancelled=False, truncated=False, failures={},
                            children={"a": ["b", "c"], "b": ["a"]})
        self.assertFalse(complete_branch(c, "a"))
        c.children["c"] = ()
        self.assertTrue(complete_branch(c, "a"))
        c.failures["b"] = "timeout"
        self.assertFalse(complete_branch(c, "a"))
        c.failures.clear()
        c.cancelled = True
        self.assertFalse(complete_branch(c, "a"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
