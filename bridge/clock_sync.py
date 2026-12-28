"""Session-local clock comparison. Never change the system clock or source data."""
import asyncio
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from statistics import median
import time

from asyncua import ua
from asyncua.ua.ua_binary import struct_from_binary


# asyncua 2.1 dispatches each data change in a task inheriting the publish loop's
# context. DataValue.ServerTimestamp is NOT the notification send time.
publish_time = ContextVar("bridge_publish_time", default=None)
REFRESH = 60
MAX_AGE = 90


def valid_utc(value):
    return isinstance(value, datetime) and value.year > 1601 and value.utcoffset() is not None


@dataclass(frozen=True)
class Estimate:
    # Seconds, PC minus server. Add this to PublishTime to get PC time.
    offset: float
    rtt: float
    measured: float
    monotonic: float

    def valid(self, now, tick):
        age = tick - self.monotonic
        return 0 <= age < MAX_AGE and abs(now - self.measured - age) < .05

    def describe(self):
        if abs(self.offset) < .0005:
            return f"PC와 서버의 시계 차이 1 ms 미만   ·   왕복 {self.rtt * 1000:.1f} ms"
        direction = "빠름" if self.offset >= 0 else "느림"
        return f"서버보다 PC가 {abs(self.offset):.3f}초 {direction}   ·   왕복 {self.rtt * 1000:.1f} ms"


def estimate(samples):
    """Reject noisy probes and use the median of the three shortest round trips."""
    if len(samples) < 3:
        return None
    best = sorted(samples)[:3]
    rtt = best[-1][0]
    offsets = [s[1] for s in best]
    if rtt > .5 or max(offsets) - min(offsets) > max(.020, rtt):
        return None
    # Do not keep a majority from before a local wall-clock step.
    if any(abs((wall - samples[-1][2]) - (tick - samples[-1][3])) > .05
           for _, _, wall, tick in samples):
        return None
    _, _, wall, tick = samples[-1]
    return Estimate(median(offsets), median(s[0] for s in best), wall, tick)


def keep_previous(previous, candidate):
    """A short network stall can bias the midpoint by several milliseconds."""
    return (previous is not None and candidate is not None
            and previous.valid(candidate.measured, candidate.monotonic)
            and candidate.rtt > max(.010, 3 * previous.rtt)
            and abs(candidate.offset - previous.offset) < candidate.rtt)


async def probe(session):
    # The public read() drops the ResponseHeader. Use the same session and
    # request framing as UaSession.read; the node value itself can be cached.
    req = ua.ReadRequest()
    req.Parameters.NodesToRead = [ua.ReadValueId(
        NodeId=ua.NodeId(ua.ObjectIds.Server_ServerStatus_CurrentTime),
        AttributeId=ua.AttributeIds.Value)]
    start = time.time()
    tick = time.perf_counter()
    data = await session._send_request(req, timeout=2)
    end = time.time()
    finish = time.perf_counter()
    response = struct_from_binary(ua.ReadResponse, data)
    response.ResponseHeader.ServiceResult.check()
    stamp = response.ResponseHeader.Timestamp
    rtt = finish - tick
    if not valid_utc(stamp) or end < start or abs(end - start - rtt) > .010:
        return None
    return rtt, (start + end) / 2 - stamp.timestamp(), end, finish


class ServerClock:
    def __init__(self, diagnostics):
        self.diagnostics = diagnostics
        self.current = None
        self.message = "서버 시각 확인 중"
        self.task = None
        self.retry = asyncio.Event()

    def start(self, session):
        # Only this connection is instrumented. A failed comparison must never
        # prevent the subscription from delivering data.
        original = session.publish

        async def timed_publish(*args, **kwargs):
            response = await original(*args, **kwargs)
            stamp = response.Parameters.NotificationMessage.PublishTime
            publish_time.set(stamp if valid_utc(stamp) else None)
            return response

        session.publish = timed_publish
        self.task = asyncio.create_task(self._run(session))

    def stop(self):
        if self.task:
            self.task.cancel()
        self.current = None

    def at(self, wall, tick):
        current = self.current
        if current and not current.valid(wall, tick):
            self.recheck()
            return None
        return current

    def recheck(self):
        self.current = None
        self.message = "서버 시각 재확인 중"
        self.retry.set()

    async def _run(self, session):
        while True:
            self.retry.clear()
            samples = []
            error = ""
            try:
                for i in range(7):
                    if i:
                        await asyncio.sleep(.045)
                    sample = await probe(session)
                    if sample:
                        samples.append(sample)
            except Exception as exc:
                error = type(exc).__name__
            if self.retry.is_set():
                continue
            candidate = estimate(samples)
            if keep_previous(self.current, candidate):
                self.message = self.current.describe() + "   ·   재측정 대기"
                delay = 5
            else:
                self.current = candidate
                self.message = candidate.describe() if candidate else "시계 차이 측정 불가"
                delay = REFRESH if candidate else 15
            if self.diagnostics:
                self.diagnostics.record(f"시각 비교  {self.message}  {error}".strip())
            try:
                await asyncio.wait_for(self.retry.wait(), delay)
                # Rate-limit repeated bad timestamps without blocking reception.
                await asyncio.sleep(1)
            except asyncio.TimeoutError:
                pass


@dataclass(frozen=True)
class Timing:
    sent: datetime | None
    clock: Estimate | None
    received: datetime
    accepted: float
    converted: float

    @property
    def process_ms(self):
        return (self.converted - self.accepted) * 1000

    def from_send(self, tick):
        if not self.sent or not self.clock:
            return None
        travel = (self.received - self.sent).total_seconds() - self.clock.offset
        if travel < 0:
            return None
        return (travel + (tick - self.accepted)) * 1000
