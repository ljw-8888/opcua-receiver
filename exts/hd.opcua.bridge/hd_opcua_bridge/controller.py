"""State shared by the Kit window, the graphics API and headless integration tests."""
import asyncio
from collections import Counter
from pathlib import Path
from statistics import median

from .core import source_rules as mapping, project, tag_files
from .core.connection_diagnostics import ConnectionLog
from .core.display_format import search_words
from .core.live_session import BridgeReceiver
from .core.tag_catalog import ROOT_NODE, contains_word, matches
from .core.receiver import validate_endpoint


class DiagnosticLog(ConnectionLog):
    def checkpoint(self):
        # Diagnostics remain in memory until the operator explicitly exports them.
        pass


def category(m):
    if m.status == "Excluded":
        return "제외"
    if m.status == "Unmapped":
        return "미매핑"
    if m.status in ("Mapping changed", "Check unit", "Unit unknown"):
        return "확인 필요"
    if m.status == "Duplicate":
        return "오류"
    return "매핑 완료" if m.target else "미매핑"


def by_key(frame, *, outputs=False):
    if not frame or not frame.snapshot:
        return {}
    if outputs:
        # The address also keeps unmapped and excluded rows distinct.
        return {(frame.snapshot.source, m.namespace_uri, m.identifier, m.target): m for m in frame.outputs}
    return {(frame.snapshot.source, m.namespace_uri, m.identifier): m for m in frame.measurements}


def parent_label(sample, words=""):
    """The tag has a separate column. Keep the parent matching the active search."""
    if not sample.paths:
        return ""
    tokens = search_words(words)
    def label(path):
        start = int(bool(path) and path[0].name == "Objects")
        return " › ".join(n.name for n in path[start:-1]) or "Objects"
    parents = [label(p) for p in sample.paths if p]
    return max(parents, key=lambda p: sum(contains_word(p.casefold(), t) for t in tokens), default="")


def search_rows(frame, words="", state="", scope=None, origin=None, *, outputs=False):
    result, totals, hidden = [], Counter(), 0
    tokens = search_words(words)
    for key, m in by_key(frame, outputs=outputs).items():
        address = key[:3]
        sample = frame.snapshot.tags[address]
        if origin is not None and getattr(m, "origin", "") != origin:
            continue
        group = category(m)
        totals[group] += 1
        if scope is not None and address not in scope:
            continue
        desc = frame.rules.get(address)
        targets = (m.target,) if outputs else (m.target, *getattr(desc, "extra_targets", ()))
        text = " ".join((sample.path_text, sample.display_name, sample.browse_name, sample.server_name,
                         key[1], key[2], *targets, getattr(m, "origin", ""), m.quantity, m.unit, desc.description if desc else "")).casefold()
        # Keep a number attached to its label. "Stream 1" must not match
        # Stream 10 just because a parent folder happens to be called "층1".
        fields = " ".join((*targets, m.quantity)).casefold().split()
        adjacent = ((a, b) for a, b in zip(tokens, tokens[1:]) if b.isdecimal() and a in fields)
        if any((a, b) not in zip(fields, fields[1:]) for a, b in adjacent):
            continue
        if not all(contains_word(text, word) for word in tokens):
            continue
        if state and state != group:
            hidden += 1
        else:
            result.append(key)
    return result, totals, hidden


def compare_sources(frame, words=""):
    """Use one frame. A shared sensor contributes one row per mapped target."""
    groups = {}
    matched = None
    if words:
        rows = by_key(frame, outputs=True)
        matched = {(rows[k].target, rows[k].quantity) for k in search_rows(frame, words, outputs=True)[0]}
    for m in frame.outputs:
        if not m.origin or not m.target:
            continue
        key = m.target, m.quantity
        if matched is not None and key not in matched:
            continue
        groups.setdefault(key, {})[m.origin] = m
    return groups


def review_detail(record, tag):
    def path(route):
        return " › ".join(part[3] or part[1] for part in route)
    route = next(iter(record["routes"]), [])
    label = f"{path(route) or record['browse_name']}    {record['node_id']}    {record['namespace_uri']}"
    if record.get("metadata_pending") and not record["data_type"] and not record["server_unit"] and tag and tag.get("data_type"):
        record = dict(record, data_type=tag["data_type"], server_unit=tag.get("server_unit", ""))
    changes = tag_files.selection_changes(record, tag) if tag else []
    if not changes:
        return [f"미조회    {label}"]
    lines = [f"원본 변경    {label}"]
    names = {"browse_name": "태그명", "server_unit": "서버 단위", "data_type": "자료형", "unit_override": "지정 단위"}
    for field, old, new in changes:
        if field == "routes":
            paths = " / ".join(map(path, new)) or "없음"
            lines.append(f"    서버 경로    {path(old)}   >   {paths}")
            for route in new:
                if path(route) == path(old):
                    for a, b in zip(old, route):
                        if a != b:
                            lines.append(f"    경로 식별자    {'  '.join(a)}   >   {'  '.join(b)}")
        else:
            lines.append(f"    {names[field]}    {old or '없음'}   >   {new or '없음'}")
    return lines


class Bridge:
    def __init__(self, loop):
        self.log = DiagnosticLog(None)
        self.rx = BridgeReceiver(loop, self.log)
        self.endpoint = ""
        self.mode, self.auth = "None", "Anonymous"
        self.project_path = None
        self.records = {}
        self.unresolved = {}
        self.review_details = {}
        self.held_details = {}
        self._baseline = None
        self.chosen = set()
        self.overrides = {}
        self.registered = {}
        self.rules = {}
        self.saved_originals = {}
        self.undo_stack, self.redo_stack = [], []
        self.progress = ""
        self.closed = False
        self.pending = None
        self.needs_review = False
        self.baseline()

    @property
    def connected(self):
        return self.rx.state == "Connected" and self.rx.client is not None

    @property
    def active(self):
        return bool(self.rx.selected)

    @property
    def tags(self):
        return {t["identifier"]: t for t in self.rx.tags}

    def latest(self):
        frame = self.rx.frame
        return frame.outputs if not self.closed and frame else ()

    def reception_state(self):
        if self.closed or not self.active:
            return "Stopped"
        state = self.rx.state
        if state != "Connected":
            return state
        frame = self.rx.frame
        if not frame or not frame.snapshot or frame.snapshot.connection != "Connected":
            return "Waiting"
        return "Live"

    def frame(self):
        frame = self.rx.frame
        if not frame or not frame.snapshot:
            raise ValueError("실시간 수신값을 확인한 후 다시 시도하세요.")
        return frame

    def _state(self):
        if self.needs_review:
            choices = {k: (r["alias"], r["unit_override"]) for k, r in self.records.items()}
        else:
            choices = {k: (self.overrides.get(k, {}).get("metric", ""),
                           self.overrides.get(k, {}).get("unit_override", "")) for k in self.chosen}
        return self.endpoint, self.mode, self.auth, choices, self.rules

    def baseline(self):
        self._baseline = self._state()

    @property
    def dirty(self):
        return self._state() != self._baseline

    def require_idle(self):
        if self.rx.worker:
            raise ValueError("먼저 서버 연결을 해제하세요.")

    def load(self, path):
        self.require_idle()
        data = project.load_project(path)
        self.reset()
        self.endpoint, self.mode, self.auth = data.endpoint, data.mode, data.auth
        self.project_path = Path(path)
        self.records = {tag_files.address_key(r["namespace_uri"], r["node_id"]): r
                        for r in data.selection["tags"]}
        self.needs_review = bool(self.records)
        self.rules, self.saved_originals = data.rules, data.originals
        self.baseline()

    def change_project_address(self, endpoint):
        """Use an explicitly confirmed alternate route to the same anonymous server."""
        self.require_idle()
        if not self.records or self.mode != "None" or self.auth != "Anonymous":
            raise ValueError("주소를 변경하려면 새 연결에서 서버와 인증 설정을 확인하세요.")
        endpoint = validate_endpoint(endpoint)
        def rekey(entries):
            return {(endpoint, uri, node): rule for (_, uri, node), rule in entries.items()}
        rules = rekey(self.rules)
        mapping.validate(endpoint, rules)
        self.endpoint, self.rules = endpoint, rules
        self.saved_originals = rekey(self.saved_originals)
        self.needs_review = True
        self.pending = self.project_path = None
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.unresolved.clear()
        self.held_details.clear()
        self.chosen.clear()
        self.registered.clear()
        self.overrides.clear()

    def reset(self):
        self.require_idle()
        self.endpoint, self.mode, self.auth = "", "None", "Anonymous"
        self.project_path = None
        self.records, self.chosen, self.overrides, self.registered = {}, set(), {}, {}
        self.rules, self.saved_originals = {}, {}
        self.needs_review = False
        self.pending = None
        self.unresolved.clear()
        self.held_details.clear()
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.baseline()

    @property
    def has_current_mapping(self):
        return any(source == self.endpoint and tag_files.address_key(uri, node) in self.chosen
                   and not rule.excluded for (source, uri, node), rule in self.rules.items())

    def export_project(self, keep_missing=True):
        validate_endpoint(self.endpoint)
        if self.needs_review:
            selection = dict(version=1, endpoint=self.endpoint,
                             tags=[r for key, r in self.records.items() if keep_missing or key not in self.unresolved])
            return project.Project(self.endpoint, self.mode, self.auth, selection,
                                   self.rules.copy(), self.saved_originals.copy())
        tags = [t for t in self.rx.tags if t["identifier"] in self.chosen]
        if len(tags) != len(self.chosen):
            raise ValueError("선택한 태그를 다시 조회하세요.")
        data = project.capture_project(self.endpoint, self.mode, self.auth, tags, self.overrides, self.rules)
        if keep_missing:
            data.selection["tags"].extend(row for key, row in self.unresolved.items() if key not in self.chosen)
        data.originals = self.saved_originals | data.originals
        return data

    def save(self, path, keep_missing=True):
        data = self.export_project(keep_missing)
        project.write_project(path, data)
        self.records = {tag_files.address_key(r["namespace_uri"], r["node_id"]): r
                        for r in data.selection["tags"]}
        if not keep_missing:
            self.unresolved.clear()
            self.held_details.clear()
        self.project_path = Path(path)
        self.saved_originals = data.originals
        self.baseline()

    def report(self, groups, tags):
        self.progress = f"경로 {groups:,}개 확인 · 태그 {tags:,}개 발견"

    async def connect(self, endpoint, options, auth="Anonymous", timeout=32):
        self.require_idle()
        endpoint = validate_endpoint(endpoint)
        if self.endpoint and self.endpoint != endpoint and (self.records or self.rules or self.project_path):
            raise ValueError("프로젝트의 서버 주소가 다릅니다. 새 프로젝트를 열어 주세요.")
        if auth == "Username / Password" and not options.get("username", "").strip():
            raise ValueError("사용자 이름을 입력하세요.")
        mode = options.get("mode", "None")
        self.log.begin(endpoint, mode, auth)
        self.rx.connect(endpoint, options)
        self.endpoint, self.mode, self.auth = endpoint, mode, auth
        try:
            async with asyncio.timeout(timeout):
                while True:
                    self.rx.pull()
                    if self.connected:
                        break
                    # A failed first handshake is actionable. Keep automatic retries
                    # only for a session that was successfully established.
                    if not self.rx.connections and self.log.failure:
                        raise ConnectionError(self.log.failure)
                    if self.rx.task.done():
                        self.rx.task.result()
                        raise ConnectionError("연결이 종료됐습니다.")
                    await asyncio.sleep(.05)
            await self.browse(ROOT_NODE, recursive=False)
            if self.records:
                return await self.review(self.records)
        except BaseException as error:
            detail = self.log.failure
            await self.rx.disconnect()
            if isinstance(error, TimeoutError):
                raise ConnectionError(detail or "연결 시간이 초과됐습니다. 서버 주소와 진단 기록을 확인하세요.") from error
            raise

    async def disconnect(self):
        try:
            if self.rx.worker and not self.needs_review:
                data = self.export_project()
                self.saved_originals = data.originals
                self.records = {tag_files.address_key(r["namespace_uri"], r["node_id"]): r
                                for r in data.selection["tags"]}
                self.needs_review = bool(self.records)
        finally:
            # A stale catalog must never prevent closing a live session.
            self.pending = None
            self.chosen.clear()
            self.registered.clear()
            self.overrides.clear()
            await self.rx.disconnect()

    async def shutdown(self):
        if not self.closed:
            self.closed = True
            try:
                await self.rx.disconnect()
            finally:
                await asyncio.to_thread(self.rx.close)

    async def browse(self, node, recursive=True, force=False):
        if not self.connected or self.active:
            raise ValueError("서버에 연결하고 수신을 중지한 상태에서 조회하세요.")
        self.progress = "서버 항목 조회 중"
        self.rx.force_scan = force
        return await self.rx.browse(node, recursive=recursive, progress=self.report, metadata=False)

    async def review(self, records):
        if not self.connected or self.active:
            raise ValueError("연결 후 수신을 중지한 상태에서 목록을 대조하세요.")
        failed, (keys, overrides, missing, changed) = await self.rx.verify(records, self.registered, self.report)
        self.pending = (self.rx.client, keys, overrides)
        tags = self.tags
        self.review_details = {k: review_detail(r, tags.get(k)) for k, r in records.items() if k not in keys}
        if records is self.records:
            # Keep the saved source metadata even when a partial review is dismissed.
            self.unresolved = {k: v for k, v in records.items() if k not in keys}
            self.held_details = self.review_details.copy()
            self.chosen.difference_update(self.unresolved)
        return len(keys), missing, changed, failed

    def approve(self):
        if not self.connected or not self.pending or self.pending[0] is not self.rx.client:
            raise ValueError("서버에 다시 연결했습니다. 목록을 다시 대조하세요.")
        _, keys, overrides = self.pending
        self.choose(keys, True)
        self.overrides.update(overrides)
        self.pending = None

    def choose(self, keys, on):
        if not self.connected or self.active:
            raise ValueError("수신을 중지한 뒤 선택을 변경하세요.")
        if not set(keys).issubset(self.tags):
            raise ValueError("태그 목록을 다시 조회하세요.")
        self.needs_review = False
        if on:
            self.chosen.update(keys)
            for key in keys:
                self.unresolved.pop(key, None)
                self.held_details.pop(key, None)
        else:
            self.chosen.difference_update(keys)

    async def add(self, uri, identifier, alias="", unit=""):
        if self.active or not self.connected:
            raise ValueError("연결 후 수신 대기 상태에서 등록하세요.")
        key = await self.rx.add_node(identifier.strip(), uri.strip())
        tag = self.tags[key]
        override = tag_files.manual_unit(tag, unit.strip())
        self.registered[key] = tag
        if alias.strip() or override:
            self.overrides[key] = dict(tag, metric=alias.strip() or tag["metric"], unit_override=override)
        self.choose([key], True)
        return key

    def start(self):
        if not self.connected or not self.chosen or self.active:
            raise ValueError("서버에 연결하고 수신할 태그를 선택하세요.")
        available = self.rx.catalog.keys | self.registered.keys()
        if not self.chosen.issubset(available):
            raise ValueError("선택한 태그가 서버에서 사라졌습니다. 목록을 다시 확인하세요.")
        self.rx.select(self.chosen, self.overrides, self.rules)

    def stop(self):
        self.rx.select(set())

    def apply(self, rules, record=True):
        mapping.validate(self.endpoint, rules)
        if self.rules == rules:
            return
        if record:
            self.undo_stack = (self.undo_stack + [self.rules])[-50:]
            self.redo_stack.clear()
        self.rules = dict(rules)
        self.rx.remap(self.rules)

    def history(self, redo=False):
        take, put = (self.redo_stack, self.undo_stack) if redo else (self.undo_stack, self.redo_stack)
        if take:
            put.append(self.rules)
            self.apply(take.pop(), record=False)

    def set_rule(self, key, rule):
        updated = self.rules.copy()
        if rule is None:
            updated.pop(key, None)
        else:
            updated[key] = rule
        self.apply(updated)

    def export_rules(self, path):
        mapping.save_rules(path, self.endpoint, self.rules, originals=self.export_project().originals)

    def check_import(self, rules):
        frame = self.frame()
        for key, rule in rules.items():
            if key not in frame.snapshot.tags or not rule.matches(frame.snapshot.tags[key]):
                raise ValueError(f"{key[2]}의 원본 정보가 바뀌었습니다. 다시 대조하세요.")
        self.apply(self.rules | rules)

    def diagnostics(self, path):
        frame = self.rx.frame
        if frame:
            for name, elapsed in (
                ("서버 발행 → 수신 (추정)", lambda t: t.from_send(t.accepted)),
                ("수신 → 변환", lambda t: t.process_ms),
                ("서버 발행 → 변환 (추정)", lambda t: t.from_send(t.converted)),
            ):
                times = [v for t in frame.timings.values() if (v := elapsed(t)) is not None]
                if times:
                    self.log.record(f"{name}  {len(times)}개   중앙값 {median(times):.1f} ms   최대 {max(times):.1f} ms")
        self.log.save(path)
