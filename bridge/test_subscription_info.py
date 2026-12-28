"""Only the server's response for the active selection is an applied value."""
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from live_session import LiveReceiver
from asyncua import ua
from receiver import Receiver
from subscription_info import SubscriptionCapture


class SubscriptionTests(IsolatedAsyncioTestCase):
    def test_bridge_only_changes_queue(self):
        self.assertEqual((Receiver.sampling_ms, Receiver.publishing_ms, Receiver.queue_size),
                         (200, 250, 10))
        self.assertEqual((LiveReceiver.sampling_ms, LiveReceiver.publishing_ms, LiveReceiver.queue_size),
                         (200, 250, 1))

    async def test_per_node_revisions_and_failure(self):
        session = NS(create_subscription=AsyncMock(return_value=NS(RevisedPublishingInterval=500)),
                     update_subscription=AsyncMock(return_value=NS(RevisedPublishingInterval=750)),
                     create_monitored_items=AsyncMock())
        nodes = [ua.NodeId(101, i) for i in (2, 3, 4, 5)]
        requests = [NS(ItemToMonitor=NS(NodeId=n)) for n in nodes]
        results = [NS(StatusCode=ua.StatusCode(), RevisedSamplingInterval=ms, RevisedQueueSize=size)
                   for ms, size in ((100, 1), (500, 4), (900, 12))]
        results.append(NS(StatusCode=ua.StatusCode(ua.StatusCodes.BadNodeIdUnknown)))
        session.create_monitored_items.return_value = results
        original = vars(session).copy()
        capture = SubscriptionCapture()
        with capture.observe(session):
            await session.create_subscription()
            await session.update_subscription()
            self.assertIs(await session.create_monitored_items(NS(ItemsToCreate=requests)), results)
        self.assertEqual(vars(session), original)
        # Index 4 is a heartbeat only. Index 5 was rejected by the server.
        tags = [dict(identifier=i, namespace_uri=f"urn:test:{i}", node_id="i=101", metric="P")
                for i in (2, 3, 5)]
        r = NS(tags=tags, selected={2, 3, 5}, selection=object(),
               samples={5: {"quality": "BadNodeIdUnknown"}},
               _node_tags={nodes[i].to_string(): t for i, t in zip((0, 1, 3), tags)})
        info = capture.report(r)
        self.assertIs(info.selection, r.selection)
        self.assertEqual(info.summary(), ("100–500 ms", "750 ms", "1–4"))
        self.assertEqual(info.count, 2)
        self.assertEqual([row.queue for row in info.items], [1, 4, None])
        self.assertEqual(info.items[2].status, "BadNodeIdUnknown")
        self.assertIn("구독 2/3개", info.diagnostics()[0])
        self.assertEqual(SubscriptionCapture().report(r).summary(), ("—", "—", "—"))

    async def test_session_methods_restored_after_error(self):
        class Session:
            async def create_subscription(self):
                raise ConnectionError()
            update_subscription = create_monitored_items = create_subscription

        a, b = Session(), Session()
        with self.assertRaises(ConnectionError):
            with SubscriptionCapture().observe(a):
                self.assertEqual(vars(b), {})
                await a.create_subscription()
        self.assertEqual(vars(a), {})
