"""Bridge I/O and conversion run on one asyncio thread. No Qt objects cross to it."""
import asyncio
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timezone
import logging
import time
from threading import Thread

if __package__ == "hd_opcua_bridge.core":
    from .bridge_engine import capture, memory_snapshot
    from .clock_sync import ServerClock, Timing, publish_time
    from .subscription_info import SubscriptionCapture
    from .measurements import translate
    from .receiver import Receiver, address_key, validate_endpoint, validate_security
    from .tag_files import browse_selection, check_selection
else:
    from bridge_engine import capture, memory_snapshot
    from clock_sync import ServerClock, Timing, publish_time
    from subscription_info import SubscriptionCapture
    from source_rules import translate, expand
    from receiver import Receiver, address_key, validate_endpoint, validate_security
    from tag_files import browse_selection, check_selection

@dataclass(frozen=True)
class Frame:
    selection: object
    rules: dict
    snapshot: object
    measurements: tuple
    samples: dict
    converted: dict
    error: str = ""
    timings: dict = field(default_factory=dict)
    outputs: tuple = ()


def complete_branch(catalog, node):
    """A page cached by a single click does not imply its subtree is complete."""
    if not catalog or catalog.cancelled or catalog.truncated:
        return False
    seen, pending = set(), [node]
    while pending:
        key = pending.pop()
        if key in seen:
            continue
        if key not in catalog.children or key in catalog.failures:
            return False
        seen.add(key)
        pending.extend(catalog.children[key])
    return True


class LiveReceiver(Receiver):
    """Own the UA client, its mutable browse graph and the conversion inputs."""
    queue_size = 1

    def __init__(self, diagnostics):
        super().__init__(on_session_lost=self.lost, diagnostics=diagnostics)
        self.view = self.frame = self.token = None
        self.selection = None
        self.overrides = {}
        self.rules = {}
        self.pending_frame = None
        self.preparing = False
        self.ready_selection = None
        self.clock = None
        self.pending_times = {}
        self.subscription_info = None

    def update_view(self):
        # The UI may browse its copy while the worker is modifying the live catalog.
        if self.client is not None and self.token is not None:
            tags, catalog = deepcopy((self.tags, self.catalog), {id(self.client): self.token})
            self.view = self.token, tags, catalog, self.browse_note

    def lost(self):
        self.subscription_info = None
        if self.clock:
            self.clock.stop()
            self.clock = None
        self.pending_times.clear()
        self.view = self.token = None
        self.frame = None
        self.ready_selection = None
        self.publish()

    async def _subscribe(self, client, subscription):
        self.subscription_info = None
        if self.token is None:
            self.clock = ServerClock(self.diagnostics)
            self.clock.start(client.uaclient.session)
            self.token = object()
            self.update_view()
        revision = self._revision
        self.preparing = True
        self.samples.clear()
        self.pending_times.clear()
        settings = SubscriptionCapture()
        try:
            with settings.observe(client.uaclient.session):
                sub = await super()._subscribe(client, subscription)
        finally:
            self.preparing = False
        if revision == self._revision:
            if self.selected:
                self.subscription_info = settings.report(self)
                if self.diagnostics:
                    self.diagnostics.record(f"구독 요청값  샘플링 {self.sampling_ms} ms  발행 {self.publishing_ms} ms  큐 {self.queue_size}개")
                    for line in self.subscription_info.diagnostics():
                        self.diagnostics.record(line)
            self.ready_selection = self.selection
            self.update_view()
            self.samples_changed()
        return sub

    def configure(self, selection, keys, overrides, rules):
        self.subscription_info = None
        self.selection, self.overrides, self.rules = selection, overrides, rules
        self.ready_selection = None
        self.frame = None
        self.samples.clear()
        self.select(keys)

    def remap(self, rules):
        self.rules = rules
        self.samples_changed()

    def _accept_node(self, address, dv):
        # Unit verification can defer acceptance to a different task. Keep the
        # publication paired with that exact DataValue, never the next one.
        tag = self._node_tags.get(address)
        if tag and tag["identifier"] in self._unit_nodes:
            self.pending_times[tag["identifier"]] = dv, publish_time.get()
        super()._accept_node(address, dv)

    def _accept_sample(self, tag, dv):
        key = tag["identifier"]
        if key not in self.selected:
            return
        sent = publish_time.get()
        if key in self._unit_nodes:
            pending = self.pending_times.get(key)
            sent = None
            if pending and pending[0] is dv:
                sent = self.pending_times.pop(key)[1]
        received = datetime.now(timezone.utc)
        tick = time.perf_counter()
        clock = self.clock.at(received.timestamp(), tick) if self.clock else None
        if clock and sent and (received - sent).total_seconds() - clock.offset < -max(.010, clock.rtt):
            self.clock.recheck()
            clock = None
        super()._accept_sample(tag, dv)
        self.samples[key]["arrival"] = sent, clock, received, tick

    def _set_metadata(self, tag, kind, unit, prop):
        changed = tag.get("data_type") != kind or tag.get("server_unit") != unit
        super()._set_metadata(tag, kind, unit, prop)
        if changed and not self.preparing and tag["identifier"] in self.selected:
            self.samples_changed()

    def samples_changed(self):
        # All callbacks from one UA notification run before this queued callback.
        if (self.selected and self.ready_selection is self.selection
                and not self.preparing and self.pending_frame is None):
            self.pending_frame = asyncio.get_running_loop().call_soon(self.publish)

    def publish(self):
        if self.pending_frame is not None:
            self.pending_frame.cancel()
            self.pending_frame = None
        if (not self.selected or self.preparing
                or (self.state == "Connected" and self.ready_selection is not self.selection)):
            return
        try:
            snapshot = memory_snapshot(self.url, self.state, capture(self, self.overrides))
            status = "Live" if self.state == "Connected" else self.state
            measurements = translate(snapshot, status, self.rules)
            outputs = (measurements if __package__ == 'hd_opcua_bridge.core'
                       else expand(measurements, self.rules, snapshot.source))
            stamp = datetime.now(timezone.utc)
            ready = time.perf_counter()
            # Keep each tag's own conversion time when only a different tag changed.
            previous = self.frame
            converted = {}
            timings = {}
            for key, sample in snapshot.tags.items():
                # Remapping an old value must not count as extra transmission time.
                raw_key = address_key(*key[1:])
                origin = self.samples.get(raw_key)
                if sample.state == "Current" and origin and "arrival" in origin:
                    if (previous and previous.timings and key in previous.timings
                            and previous.samples.get(raw_key) is origin):
                        timings[key] = previous.timings[key]
                    else:
                        timings[key] = Timing(*origin["arrival"], ready)
                if (previous and not previous.error and previous.rules is self.rules
                        and previous.snapshot.tags.get(key) == sample):
                    converted[key] = previous.converted[key]
                else:
                    converted[key] = stamp
            self.frame = Frame(self.selection, self.rules, snapshot, measurements,
                               self.samples.copy(), converted, timings=timings, outputs=outputs)
        except Exception as exc:
            logging.exception("Bridge conversion failed")
            self.frame = Frame(self.selection, self.rules, None, (), self.samples.copy(), {},
                               str(exc) or type(exc).__name__)

    async def verify(self, records, registered, progress):
        failed = await browse_selection(self, records, progress)
        # Only complete previously unknown metadata for addresses discovered by
        # browsing the connected server. Paths and aliases still need validation.
        pending = {k for k, r in records.items() if r.get("metadata_pending") is True
                   and not r["data_type"] and not r["server_unit"] and k in self.catalog.keys}
        if pending:
            await self.metadata(pending)
            records = records.copy()
            for tag in self.tags:
                key = tag["identifier"]
                if key in pending and tag.get("data_type"):
                    records[key] = dict(records[key], data_type=tag["data_type"],
                                        server_unit=tag.get("server_unit", ""))
        checked = await check_selection(self, records, registered)
        return failed, checked


class BridgeReceiver:
    """GUI adapter. Only immutable publications and copies of the catalog reach Qt."""
    def __init__(self, ui, diagnostics):
        self.ui = ui
        self.diagnostics = diagnostics
        self.loop = asyncio.new_event_loop()
        self.thread = Thread(target=self._serve, name="OPC UA", daemon=True)
        self.thread.start()
        self.worker = self.task = self.client = self.catalog = self._view = None
        self.selection = None
        self.rules = {}
        self.url = self.browse_note = ""
        self.tags = []
        self.samples = {}
        self.selected = set()
        self.force_scan = False

    def _serve(self):
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_forever()
        finally:
            tasks = asyncio.all_tasks(self.loop)
            for task in tasks:
                task.cancel()
            self.loop.run_until_complete(asyncio.gather(*tasks, return_exceptions=True))
            self.loop.run_until_complete(self.loop.shutdown_asyncgens())
            self.loop.run_until_complete(self.loop.shutdown_default_executor())
            self.loop.close()

    def close(self):
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join()

    @property
    def state(self):
        if not self.worker:
            return "Disconnected"
        return self.worker.state

    @property
    def connections(self):
        return self.worker.connections if self.worker else 0

    @property
    def clock_message(self):
        clock = self.worker.clock if self.worker and self.state == "Connected" else None
        if clock:
            return clock.message
        return "서버 시각 확인 중" if self.state == "Connected" else ""

    @property
    def subscription_count(self):
        return self.worker.subscription_count if self.worker else 0

    @property
    def subscription_info(self):
        worker = self.worker
        if worker and worker.state == "Connected" and self.selection is not None:
            info = worker.subscription_info
            if info and info.selection is self.selection:
                return info
        return None

    def connect(self, url, options):
        if self.task and not self.task.done():
            raise ValueError("먼저 연결을 해제하세요.")
        self.url = validate_endpoint(url)
        security = validate_security(options)
        worker = self.worker = LiveReceiver(self.diagnostics)
        worker.state = "Connecting"
        self.tags, self.samples, self.selected = [], {}, set()
        self.selection = self.client = self.catalog = self._view = None

        async def serve():
            worker.connect(url, security)
            await worker.task
        self.task = asyncio.run_coroutine_threadsafe(serve(), self.loop)

    async def disconnect(self):
        if self.worker:
            await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(self.worker.disconnect(), self.loop))
            try:
                await asyncio.wrap_future(self.task)
            except asyncio.CancelledError:
                pass
            self.worker = self.client = self.catalog = self._view = None
            self.selection = None
            self.selected.clear()
            self.samples = {}

    def select(self, keys, overrides=None, rules=None):
        keys = set(keys)
        if not keys and not self.selected:
            return
        if not keys.issubset(t["identifier"] for t in self.tags):
            raise ValueError("서버에서 태그를 다시 조회하세요.")
        self.selected = keys
        self.samples = {}
        self.selection = object() if keys else None
        self.rules = rules if rules is not None else {}
        if self.worker:
            self.loop.call_soon_threadsafe(self.worker.configure, self.selection, keys.copy(),
                                           deepcopy(overrides or {}), self.rules)

    def remap(self, rules):
        if self.selected and self.rules is not rules:
            self.rules = rules
            self.loop.call_soon_threadsafe(self.worker.remap, rules)

    @property
    def frame(self):
        worker = self.worker
        frame = worker.frame if worker else None
        if (frame and frame.selection is self.selection and self.selection is not None
                and frame.rules is self.rules):
            if frame.snapshot and frame.snapshot.connection == "Connected" and worker.state != "Connected":
                return None
            return frame
        return None

    def pull(self):
        view = self.worker.view if self.worker else None
        if view is not self._view:
            self._view = view
            if view:
                self.client, self.tags, self.catalog, self.browse_note = view
            else:
                self.client = self.catalog = None
        frame = self.frame
        if frame:
            self.samples = frame.samples
        elif self.state != "Connected":
            self.samples = {}

    async def _request(self, method, *args, progress=None, **kwargs):
        worker, token = self.worker, self.client
        if not worker or token is None:
            raise ValueError("서버에 연결하세요.")
        if progress:
            # The callback touches widgets; ignore queued progress after cancellation.
            task = asyncio.current_task()
            def report(*values):
                if not task.done() and not task.cancelling() and self.client is token:
                    progress(*values)
            kwargs["progress"] = lambda *values: self.ui.call_soon_threadsafe(report, *values)

        async def work():
            if worker.token is not token:
                raise ValueError("서버 연결이 변경되었습니다.")
            try:
                return await getattr(worker, method)(*args, **kwargs)
            finally:
                if worker.token is token:
                    worker.update_view()
                    if worker.selected:
                        worker.samples_changed()
        try:
            return await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(work(), self.loop))
        finally:
            self.pull()

    async def browse(self, node, *, recursive, progress, metadata):
        if recursive and not self.force_scan and complete_branch(self.catalog, node):
            self.browse_note = "기존 조회 결과 사용"
            return self.catalog.scope(node, True)
        self.force_scan = False
        return await self._request("browse", node, recursive=recursive, progress=progress, metadata=metadata)

    async def verify(self, records, registered, progress):
        return await self._request("verify", records, deepcopy(registered), progress=progress)

    async def add_node(self, text, namespace_uri):
        return await self._request("add_node", text, namespace_uri)

    async def metadata(self, keys):
        return await self._request("metadata", set(keys))
