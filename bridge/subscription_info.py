"""Capture the OPC UA server's revised settings during subscription setup."""
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass


def interval_text(ms):
    return "—" if ms is None else f"{ms:g} ms"


def range_text(values, suffix=""):
    numbers = set(values)
    numbers.discard(None)
    if not numbers:
        return "—"
    if len(numbers) == 1:
        return f"{min(numbers):g}{suffix}"
    return f"{min(numbers):g}–{max(numbers):g}{suffix}"


@dataclass(frozen=True)
class ItemInfo:
    name: str
    path: str
    uri: str
    node: str
    sampling: float | None
    queue: int | None
    status: str


@dataclass(frozen=True)
class SubscriptionInfo:
    selection: object
    publishing: float | None
    items: tuple[ItemInfo, ...]

    @property
    def count(self):
        return sum(row.sampling is not None for row in self.items)

    def summary(self):
        return (range_text((i.sampling for i in self.items), " ms"),
                interval_text(self.publishing),
                range_text(i.queue for i in self.items))

    def diagnostics(self):
        groups = Counter((i.sampling, i.queue) for i in self.items if i.sampling is not None)
        rows = [f"서버 적용  발행 {interval_text(self.publishing)}  구독 {self.count}/{len(self.items)}개"]
        for (ms, size), count in sorted(groups.items()):
            rows.append(f"서버 적용  샘플링 {interval_text(ms)}  큐 {size}개  태그 {count}개")
        return rows


class SubscriptionCapture:
    def __init__(self):
        self.publishing = None
        self.by_node = {}

    @contextmanager
    def observe(self, session):
        # asyncua 2.1's high-level API returns handles and retains *requested*
        # item parameters only. Observe the full results on this one session,
        # including a possible automatic ModifySubscription after creation.
        create = session.create_subscription
        update = session.update_subscription
        monitor = session.create_monitored_items

        async def created(*args, **kwargs):
            result = await create(*args, **kwargs)
            self.publishing = result.RevisedPublishingInterval
            return result

        async def updated(*args, **kwargs):
            result = await update(*args, **kwargs)
            self.publishing = result.RevisedPublishingInterval
            return result

        async def monitored(params):
            results = await monitor(params)
            for request, result in zip(params.ItemsToCreate, results):
                if result.StatusCode.is_good():
                    address = request.ItemToMonitor.NodeId.to_string()
                    self.by_node[address] = (result.RevisedSamplingInterval, result.RevisedQueueSize)
            return results

        hooks = dict(create_subscription=created, update_subscription=updated,
                     create_monitored_items=monitored)
        previous = {key: vars(session)[key] for key in hooks if key in vars(session)}
        try:
            vars(session).update(hooks)
            yield
        finally:
            for key in hooks:
                vars(session).pop(key, None)
            vars(session).update(previous)

    def report(self, receiver):
        # NodeIds in the response use this session's namespace indexes. Use the
        # receiver's exact address lookup, excluding any heartbeat-only node.
        accepted = {tag["identifier"]: self.by_node[node]
                    for node, tag in receiver._node_tags.items() if node in self.by_node}
        rows = []
        for tag in receiver.tags:
            key = tag["identifier"]
            if key not in receiver.selected:
                continue
            sampling, queue = accepted.get(key, (None, None))
            status = "구독 중" if key in accepted else receiver.samples.get(key, {}).get("quality", "확인 불가")
            rows.append(ItemInfo(tag.get("browse_name") or tag["metric"], tag.get("path_text", ""),
                                 tag["namespace_uri"], tag["node_id"], sampling, queue, status))
        return SubscriptionInfo(receiver.selection, self.publishing, tuple(rows))
