"""Dockable Kit controls. Only this module and extension.py own UI objects."""
import asyncio
import inspect
import json
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import url2pathname

import omni.ui as ui

from .controller import Bridge, by_key, category, search_rows, parent_label, compare_sources
from .integration import change_kind, import_summary, match_import, mapping_report, rule_usage
from .core import source_rules as mapping, tag_files, workbook, project
from .core.display_format import korea_time, natural_key
from .core.mapping_diff import describe, display_unit
from .core.receiver import SECURITY_MODES, validate_endpoint
from .core.tag_catalog import ROOT_NODE, address_key, matches, path_label

TITLE = "OPC UA Data Bridge"
TABS = ("서버 연결", "수신 태그", "태그 매핑", "변환 결과")
STATES = ("전체 상태", "매핑 완료", "미매핑", "확인 필요", "오류", "제외")
PAGE = 48
STYLE = {
    "Label": {"font_size": 16, "color": 0xffeeeeee},
    "Label::title": {"font_size": 21, "color": 0xfff2f2f2},
    "Label::heading": {"color": 0xffe4d4bb},
    "Button::entry": {"background_color": 0xff494440, "border_radius": 4, "border_width": 1,
                      "border_color": 0xff68645e},
    "Button::entry:hovered": {"background_color": 0xff685435, "border_color": 0xffdfae72},
    "Button::entry.Label": {"font_size": 18, "color": 0xfffcfcfc},
    "Label::muted": {"color": 0xffc4bbb2},
    "Label::error": {"color": 0xff7fc5ff},
    "Button": {"border_radius": 3, "background_color": 0xff494642},
    "Button:hovered": {"background_color": 0xff605c58},
    "Button::primary": {"background_color": 0xff655e24},
    "Button::primary:hovered": {"background_color": 0xff827332},
    "Button::current": {"background_color": 0xff514834, "border_width": 1, "border_color": 0xffad9868},
    "Button:disabled": {"background_color": 0xff363431},
    "Button.Label": {"font_size": 16},
    "Button.Label:disabled": {"color": 0xff939393},
    "Field": {"background_color": 0xff232221, "font_size": 16, "border_radius": 2},
    "ScrollingFrame": {"background_color": 0xff302e2c},
}
LABELS = {"Connected": "연결됨", "Disconnected": "연결 안 됨", "Connecting": "연결 중",
          "Reconnecting": "재연결 중", "Live": "정상", "Unmapped": "미매핑", "Excluded": "제외",
          "Mapping changed": "원본 변경", "Check unit": "단위 확인", "Unit unknown": "단위 미확인",
          "Duplicate": "중복", "Unavailable": "수신 불가", "Waiting": "수신 대기", "Missing": "값 없음"}


def label(value):
    return LABELS.get(value, value)


def reception_banner(bridge):
    state = bridge.reception_state()
    count = len(bridge.rx.selected)
    if state == "Live":
        return f"연결됨   ·   수신 중 {count}개"
    if state == "Stopped":
        return f"{label(bridge.rx.state)}   ·   수신 대기"
    return f"{label(state)}   ·   선택 {count}개"


def number(value):
    return "—" if value is None else f"{value:.8g}" if isinstance(value, float) else str(value)


def comparison_summary(groups):
    # Each row is one target and quantity, even if both sources have readings.
    measured = sum("HYCONIS" in group for group in groups.values())
    simulated = sum("HYSYS" in group for group in groups.values())
    both = sum("HYCONIS" in group and "HYSYS" in group for group in groups.values())
    return (f"측정 항목 {len(groups):,}개     실측과 해석 모두 매핑 {both:,}개     "
            f"실측만 매핑 {measured - both:,}개     해석만 매핑 {simulated - both:,}개")


def text(value, width=0, name="", tooltip=None):
    return ui.Label(str(value), name=name, width=width or ui.Fraction(1), height=25,
                    elided_text=True, tooltip=str(value if tooltip is None else tooltip))


def mapping_preview(rule):
    if not rule or rule.excluded:
        text("제외" if rule else "—")
        return
    tip = describe(rule).replace("→", ">")
    extra = len(getattr(rule, "extra_targets", ()))
    target = f"{rule.target} +{extra}" if extra else rule.target
    origin = getattr(rule, "origin", "")
    unit = display_unit(rule).replace("→", ">")
    with ui.VStack(width=ui.Fraction(1), height=50):
        text(f"{target} / {rule.quantity}", tooltip=tip)
        text(f"{origin}    {unit}".strip(), name="muted", tooltip=tip)


def button(title, fn, width=100, enabled=True, name="", **opts):
    return ui.Button(title, clicked_fn=fn, width=width, height=28, name=name,
                     enabled=bool(enabled), **opts)


def row(height=30):
    return ui.HStack(height=height, spacing=5)


def checked(title, model):
    with ui.HStack(width=0, height=28, spacing=3):
        ui.CheckBox(model=model, width=20)
        ui.Label(title, width=0, height=26)


JSON_HINTS = {
    "project": "연결 설정 파일입니다. 시작 화면의 ‘기존 설정 불러오기’에서 여세요.",
    "selection": "수신 목록입니다. 서버에 연결한 뒤 ‘수신 태그 → 목록 관리 → JSON 불러오기’에서 여세요.",
    "rules": "매핑 파일입니다. 수신을 시작한 뒤 ‘태그 매핑 → 매핑 불러오기 (JSON)’에서 여세요.",
    "invalid": "JSON 파일을 읽을 수 없습니다. 파일 형식과 내용을 확인하세요.",
}


def json_kind(path):
    """Only diagnose a file after its normal loader rejected it."""
    try:
        if path.stat().st_size > 64 * 1024 * 1024:
            return ""
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return "invalid"
    if not isinstance(data, dict):
        return ""
    if data.get("format") == project.FORMAT:
        return "project"
    if "tags" in data:
        return "selection"
    if "rules" in data:
        return "rules"
    return ""


def local_path(filename, dirname):
    url = urlsplit(dirname)
    if url.scheme == "file":
        if url.netloc not in ("", "localhost"):
            raise ValueError("로컬 파일을 선택하세요.")
        dirname = url2pathname(url.path)
    elif len(url.scheme) > 1:
        raise ValueError("로컬 파일을 선택하세요.")
    if not filename:
        raise ValueError("파일 이름을 입력하세요.")
    return Path(dirname) / filename


class Panel:
    def __init__(self, loop, settings):
        self.loop = loop
        self.b = Bridge(loop)
        self.settings = settings
        self.recent = None
        if settings.is_file():
            try:
                # Older preferences also contained startup instructions. Only keep the shortcut.
                recent = json.loads(settings.read_text(encoding="utf-8")).get("recent")
                if isinstance(recent, str) and recent:
                    self.recent = Path(recent)
            except (ValueError, AttributeError, OSError):
                pass
        self.home = True
        self.security = self.export_menu = False
        self.opening = self.retry_review = False
        self.connect_button = None
        self.recent_endpoint = ""
        self.models = {}
        self.tab = self.page = 0
        self.scope = ROOT_NODE
        self.expanded = {ROOT_NODE}
        self.descend = False
        self.origins = {2: None, 3: None}
        self.comparing = False
        self.filters = ["", "", "", "매핑 완료"]
        self.query = [""] * 4
        self.focus = self.draft = self.frozen = None
        self.notice = ""
        self.error = self.closed = self.small = False
        self.compact = self.narrow = self.split_tools = self.tiny = False
        self.wide = False
        self.manual = self.extra = self.stats = False
        self.task = self.picker = self.dialog = self.window = self.frame = None
        self.changed = True
        self.version = self.drawn = self.layout_id = None
        self.cells = {}
        self.font_checked = False
        self.disconnecting = self.connecting = False
        self.work_size = (1140, 680)
        self.in_workspace = False
        self.list_scroll = None
        self.scroll_restore = None

    def latest(self):
        return () if self.disconnecting else self.b.latest()

    def reception_state(self):
        return "Stopped" if self.disconnecting else self.b.reception_state()

    def connection_state(self):
        if self.disconnecting:
            return "Disconnecting"
        if self.connecting and not self.b.rx.connections:
            return "Connecting"
        return self.b.rx.state

    def request_disconnect(self):
        if self.closed or self.disconnecting:
            return False
        pending = self.task if self.task and not self.task.done() else None
        if not self.b.rx.worker and not self.connecting:
            return False
        self.disconnecting = True
        self.changed = True
        self.task = self.loop.create_task(self.disconnect(pending))
        return True

    def model(self, key):
        if key not in self.models:
            self.models[key] = ui.SimpleStringModel("")
        return self.models[key]

    def value(self, key):
        return self.model(key).as_string.strip()

    def set(self, key, value=""):
        self.model(key).set_value(value)

    def field(self, key, password=False, width=0, enabled=True):
        return ui.StringField(model=self.model(key), password_mode=password, width=width or ui.Fraction(1),
                              enabled=enabled, height=27)

    def info(self, note="", error=False):
        self.notice, self.error, self.changed = str(note), error, True

    def preferred_size(self):
        if self.home:
            return 650, (295 if self.recent else 218) + (64 if self.dirty() else 0) + (54 if self.notice else 0)
        if not self.in_workspace:
            if self.security and self.b.mode != "None":
                return 960, 620
            return 960, 350 if self.security else 300
        return self.work_size

    def show(self):
        if self.home and self.recent and not self.recent_endpoint:
            try:
                self.recent_endpoint = project.load_project(self.recent).endpoint
            except (ValueError, OSError):
                pass
        if not self.visible() and self.b.active and not self.has_draft():
            self.tab, self.page = (3 if self.b.has_current_mapping else 2), 0
            self.extra = self.stats = self.export_menu = False
        if self.window is None:
            width, height = self.preferred_size()
            self.last_size = (width, height)
            self.window = ui.Window(TITLE, width=width, height=height, visible=True)
            self.window.frame.set_build_fn(self.build)
        else:
            self.window.visible = True
            self.window.focus()
        # The hidden window refreshes less often. Rebuild before its first click.
        self.changed = True
        self.tick()

    def set_home(self, home):
        if self.home == home:
            return
        self.home = home
        self.changed = True

    def fit_window(self):
        win = self.window
        size = self.preferred_size()
        if size == self.last_size:
            return
        previous = self.last_size
        self.last_size = size
        if win and not getattr(win, "docked", False):
            if previous == self.work_size:
                self.work_size = (win.width, win.height)
            width, height = size
            if self.in_workspace and not self.home:
                width, height = max(width, win.width), max(height, win.height)
            x = max(0, win.position_x + (win.width - width) / 2)
            y = max(0, win.position_y + (win.height - height) / 2)
            win.width, win.height = width, height
            win.position_x, win.position_y = x, y

    def to_home(self):
        async def go():
            if self.b.rx.worker:
                await self.b.disconnect()
            self.reset()
            self.set_home(True)
            self.info()
        if self.b.rx.worker or self.dirty():
            notes = []
            if self.b.rx.worker:
                notes.append("현재 서버 연결을 종료합니다.")
            if self.dirty():
                notes.append("저장하지 않은 변경 사항은 사라집니다.")
            self.confirm("시작 화면", "\n".join(notes), go, "시작 화면으로")
        else:
            return go()

    def new_setup(self, path=None):
        def begin():
            return self.open_project(path) if path else self.reset()
        if self.dirty():
            self.confirm("연결 설정 변경", "저장하지 않은 설정과 매핑을 버리고 다른 설정으로 진행하시겠습니까?",
                         begin, "변경 사항 버리기")
        else:
            return begin()

    def resume_setup(self):
        self.set_home(False)
        self.opening = bool(self.b.records)
        self.info("편집 중인 매핑을 적용하거나 취소하세요." if self.frozen else
                  "설정을 저장하거나 서버에 다시 연결하세요.")

    def visible(self):
        return self.window and self.window.visible

    def invoke(self, fn, *args):
        if self.closed or (self.task and not self.task.done()) or (self.dialog and self.dialog.visible):
            return
        self.error = False
        self.b.progress = ""
        async def work():
            try:
                v = fn(*args)
                if inspect.isawaitable(v):
                    await v
            except asyncio.CancelledError:
                self.info("작업을 취소했습니다.")
            except Exception as exc:
                self.info(str(exc) or type(exc).__name__, True)
            finally:
                self.changed = True
        self.task = asyncio.ensure_future(work())
        self.changed = True

    def action(self, name, fn, width=100, enabled=True, style="", tip=None):
        busy = self.task and not self.task.done()
        widget = button(name, lambda: self.invoke(fn), width, enabled and not busy, style)
        if tip:
            widget.tooltip = tip
        return widget

    def toggle(self, key):
        setattr(self, key, not getattr(self, key))
        self.changed = True

    def confirm(self, title, message, accept, yes="확인", cancel=None, build=None, *, height=None):
        self.hide_dialog()
        self.dialog = ui.Window(title, width=860 if build else 580, height=height or (532 if build else 204),
                                flags=getattr(ui, 'WINDOW_FLAGS_MODAL', 0), visible=True)
        dialog = self.dialog
        def dismiss(fn):
            if self.closed or self.dialog is not dialog:
                return
            self.hide_dialog()
            if fn:
                self.invoke(fn)
        def finish(fn):
            # Kit forbids destroying the parent container inside a button callback.
            self.loop.call_soon(dismiss, fn)
        with self.dialog.frame, ui.VStack(style=STYLE, spacing=8, margin=10):
            ui.Label(message, height=72 if build else 98, word_wrap=True)
            bind_action = build() if build else None
            ui.Spacer()
            with row():
                ui.Spacer()
                action = button(yes, lambda: finish(accept), 166, True, "primary")
                if bind_action:
                    bind_action(action)
                if accept or cancel:
                    button("취소", lambda: finish(cancel), 82)

    def hide_dialog(self):
        if self.dialog:
            self.dialog.visible = False
            self.dialog.destroy()
            self.dialog = None

    def pick(self, title, callback, save="", guard=True, default=""):
        from omni.kit.window.filepicker import FilePickerDialog
        def close(*args):
            if self.picker:
                self.picker.hide()
                self.picker = None
        def accept(filename, dirname):
            close()
            try:
                file = local_path(filename, dirname)
                if default and not file.suffix:
                    file = file.with_suffix(".project.json")
                if save and not file.suffix:
                    file = file.with_suffix(save)
                if save and file.suffix.lower() != save:
                    raise ValueError(f"{save} 파일 이름을 입력하세요.")
                if save and file.exists():
                    if not guard:
                        raise ValueError("다른 파일 이름을 입력하세요.")
                    self.confirm(title, f"{file.name} 파일을 덮어쓰시겠습니까?", lambda: callback(file), "덮어쓰기")
                else:
                    self.invoke(callback, file)
            except Exception as exc:
                self.info(exc, True)
        self.picker = FilePickerDialog(title, allow_multi_selection=False,
                                       apply_button_label="Save" if save else "Open",
                                       click_apply_handler=accept, click_cancel_handler=close)
        self.picker.show()
        if default:
            self.picker.set_filename(default)

    def remember(self):
        path = self.b.project_path
        settings = {"recent": str(path)}
        self.settings.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.settings.with_suffix(".tmp")
        tmp.write_text(json.dumps(settings, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.settings)
        self.recent = path
        self.recent_endpoint = self.b.endpoint

    def configure(self):
        self.focus = self.frozen = self.draft = None
        self.scope, self.descend, self.expanded = ROOT_NODE, False, {ROOT_NODE}
        self.page = self.tab = 0
        self.query = [""] * 4
        self.in_workspace = False
        self.origins = {2: None, 3: None}
        self.comparing = False
        self.filters = ["", "", "", "매핑 완료"]
        self.models.clear()
        self.set("endpoint", self.b.endpoint)
        self.extra = self.manual = self.stats = self.security = False
        self.export_menu = self.opening = self.retry_review = False

    async def open_project(self, path):
        path = Path(path)
        if not path.is_file():
            raise ValueError("설정 파일을 찾을 수 없습니다. 다른 파일을 선택하세요.")
        try:
            self.b.load(path)
        except ValueError as exc:
            kind = json_kind(path)
            if kind and kind != "project":
                raise ValueError(JSON_HINTS[kind]) from exc
            raise ValueError("연결 설정 JSON 파일을 확인하세요.") from exc
        self.configure()
        self.opening = True
        previous = self.recent_endpoint
        self.set_home(False)
        if self.b.mode != "None" or self.b.auth != "Anonymous":
            self.security = True
            self.info("인증 정보를 입력하고 연결하면 저장된 태그를 대조합니다.")
            return
        if previous and previous != self.b.endpoint:
            self.confirm("연결할 서버 확인", f"최근 서버    {previous}\n선택한 설정    {self.b.endpoint}",
                         self.connect, "이 서버에 연결")
            return
        await self.connect()

    def reset(self):
        self.b.reset()
        self.configure()
        self.set_home(False)
        self.info()

    def dirty(self):
        return self.b.dirty or self.has_draft() or bool(
            self.value("endpoint") != self.b.endpoint)

    def save_dialog(self):
        self.guard_draft()
        if not self.b.connected and not self.b.project_path and not self.b.records:
            raise ValueError("먼저 서버에 연결하세요.")
        if self.value("endpoint") != self.b.endpoint:
            raise ValueError("변경한 서버에 연결한 후 저장하세요.")
        name = self.b.project_path.name if self.b.project_path else "bridge.project.json"
        self.pick("연결 설정 저장 (.json)", self.save, ".json", default=name)

    def save(self, path):
        self.guard_draft()
        b = self.b
        keep = ui.SimpleBoolModel(True)
        n = len(b.records) if b.needs_review else len(b.chosen)
        usage = rule_usage(b.rules, b.records if b.needs_review else b.chosen)
        def options():
            if b.unresolved:
                checked(f"일치하지 않은 태그 {len(b.unresolved)}개도 기존 정보로 보관", keep)
            if not n:
                text("수신 태그가 없어 다음 연결 시 태그를 선택해야 합니다.", name="muted")
            if b.mode != "None" or b.auth != "Anonymous":
                text("계정과 인증서 경로는 저장하지 않습니다.", name="muted")
        def write():
            self.guard_draft()
            b.save(path, keep_missing=keep.as_bool)
            self.remember()
            self.info(f"{path.name} 저장 완료    태그 {len(b.records)}개 · {usage}")
        show_options = b.unresolved or not n or b.mode != "None" or b.auth != "Anonymous"
        self.confirm("연결 설정 확인", f"{path.name}\n{b.endpoint}     태그 {n}개\n{usage}",
                     write, "저장", build=options if show_options else None,
                     height=260 if b.unresolved else 204)

    async def connect(self):
        self.guard_draft()
        b = self.b
        entered = self.value("endpoint")
        try:
            new_endpoint = validate_endpoint(entered)
        except ValueError as exc:
            raise ValueError("서버 주소를 opc.tcp://서버주소:포트 형식으로 입력하세요.") from exc
        if b.endpoint and b.endpoint != new_endpoint and (b.project_path or b.records or b.rules):
            if b.records and b.mode == "None" and b.auth == "Anonymous":
                async def use_address():
                    b.change_project_address(new_endpoint)
                    self.opening = True
                    self.set("endpoint", new_endpoint)
                    await self.connect()
                self.confirm("같은 서버의 주소 변경",
                             f"저장한 주소    {b.endpoint}\n연결할 주소    {new_endpoint}\n"
                             "같은 서버의 다른 주소일 때만 진행하세요. 태그를 다시 대조한 뒤 일치하면 수신합니다. "
                             "원래 설정 파일은 유지됩니다.", use_address, "대조 후 연결", height=230)
                return
            def new_project():
                self.reset()
                self.set("endpoint", new_endpoint)
                self.info("새 서버에서 수신을 시작한 뒤 ‘매핑 불러오기 (JSON)’에서 이전 설정을 여세요.")
            self.confirm("서버 주소 변경", f"저장한 주소    {b.endpoint}\n입력한 주소    {new_endpoint}\n"
                         "새 연결로 전환하면 저장하지 않은 변경 사항이 사라집니다.\n"
                         "새 서버에서 수신한 뒤 기존 프로젝트나 매핑 JSON을 대조할 수 있습니다.",
                         new_project, "새 연결로 전환", height=224)
            return
        options = {"mode": b.mode}
        if b.mode != "None":
            for key in ("certificate", "private_key", "server_certificate", "application_uri"):
                options[key] = self.value(key)
            options["key_password"] = self.model("key_password").as_string
        if b.auth != "Anonymous":
            options.update(username=self.value("username"), password=self.model("password").as_string)
        self.connecting = True
        try:
            check = await b.connect(self.value("endpoint"), options, b.auth)
        finally:
            self.connecting = False
        self.in_workspace = True
        self.set("endpoint", b.endpoint)
        self.tab, self.page, self.scope = 1, 0, ROOT_NODE
        self.descend = False
        self.info("설비를 선택한 뒤 하위 태그를 조회하세요.")
        if check:
            self.review_selection(check, self.opening, project_review=True)
        elif self.opening:
            if b.project_path:
                self.remember()
            self.info("수신 태그 미설정 · 설비를 선택하고 하위 태그를 조회하세요.")
        self.opening = False

    def review_selection(self, check, auto=False, project_review=False):
        count, missing, changed, failed = check
        partial = bool(missing or changed or failed or (project_review and len(self.b.records) != count))
        def apply():
            self.b.approve()
            self.retry_review = False
            self.scope = "chosen"
            self.page = 0
            if auto:
                self.start()
                # A cancelled review should not replace the last working shortcut.
                if project_review and self.b.project_path:
                    self.remember()
            else:
                self.info(f"{count}개를 수신 목록에 추가했습니다.")
        if count and not partial and auto:
            apply()
            return
        self.retry_review = project_review
        note = f"일치 {count}개    미조회 {len(missing)}개    변경 {len(changed)}개    조회 실패 {len(failed)}개"
        if project_review:
            self.info(note + "    다시 확인하려면 ‘저장 태그 대조 후 수신’을 누르세요.")
        if not self.visible():
            return
        def differences():
            lines = [line for detail in self.b.review_details.values() for line in detail]
            lines.extend(f"조회 실패    {uri}    {node}" for uri, node in failed)
            self.inspect_rows(lines)
        if changed:
            note += "     설정값 > 서버값"
        hint = ("일치한 태그만 이번에 수신합니다. 기존 설정 파일은 그대로 유지됩니다." if count else
                "수신할 수 있는 태그가 없습니다. 서버 주소와 태그 정보를 확인하세요.")
        yes = f"일치한 {count}개만 수신" if auto and partial else "목록에 추가"
        self.confirm("수신 태그 확인", note + ("\n" + hint if auto or not count else ""),
                     apply if count else None, yes if count else "닫기", build=differences if partial else None)

    def show_held(self):
        lines = [line for detail in self.b.held_details.values() for line in detail]
        self.confirm("수신 보류 태그", f"보류 {len(self.b.unresolved)}개    설정값 > 서버값\n"
                     "다시 확인하려면 수신을 중지한 뒤 ‘수신 태그’에서 ‘저장 태그 대조 후 수신’을 누르세요.",
                     None, "닫기", build=lambda: self.inspect_rows(lines))

    async def disconnect(self, pending):
        cancelled = self.connecting
        try:
            if pending:
                pending.cancel()
                await asyncio.gather(pending, return_exceptions=True)
            self.hide_dialog()
            if self.picker:
                self.picker.hide()
                self.picker = None
            if self.has_draft():
                self.frozen = self.frozen or self.b.rx.frame or self.drawn
            else:
                self.focus = self.frozen = self.draft = None
            self.tab, self.page = (2 if self.frozen else 0), 0
            self.retry_review = self.manual = self.extra = self.stats = False
            self.set("password")
            self.set("key_password")
            await self.b.disconnect()
            if cancelled:
                self.info("연결을 취소했습니다.")
            else:
                # Preserve unsaved selections and drafts until the user resumes or discards them.
                if not self.dirty():
                    self.reset()
                self.set_home(True)
                self.info()
        except Exception as exc:
            self.info(str(exc) or type(exc).__name__, True)
        finally:
            self.disconnecting = False
            self.changed = True

    def start(self):
        self.b.start()
        self.retry_review = False
        self.manual = self.extra = self.stats = False
        self.export_menu = False
        self.tab, self.page = (3 if self.b.has_current_mapping else 2), 0
        self.comparing = False
        self.origins = {2: None, 3: None}
        self.filters[3] = "매핑 완료"
        self.query[3] = self.query[2] = ""
        self.set("search3")
        self.set("search2")
        self.filters[2] = ""
        self.info()

    def stop(self):
        self.comparing = False
        if self.has_draft():
            self.tab = 2
            self.frozen = self.b.rx.frame or self.drawn
            self.info("수신 중지 · 마지막 수신값입니다. 편집 중인 매핑을 적용하거나 취소하세요.")
        else:
            self.focus = self.draft = None
            self.manual = self.extra = False
            self.stats = False
            self.tab = 0 if self.tab == 0 else 1
            self.info("수신을 중지했습니다. 서버 연결은 유지됩니다.")
        self.b.stop()

    def switch(self, i):
        if self.comparing:
            self.toggle_compare()
            if i == 3:
                return
            self.scroll_restore = None
        if self.tab != i:
            self.guard_draft()
            self.focus = self.draft = None
        self.export_menu = self.comparing = False
        self.tab, self.page, self.extra, self.stats = i, 0, False, False
        self.info()

    def filter(self, name):
        self.filters[self.tab] = name
        self.info()
        self.page = 0
        self.changed = True

    def set_origin(self, origin):
        self.origins[self.tab] = origin
        self.comparing = self.export_menu = False
        self.page = 0
        self.info()

    def toggle_compare(self):
        self.comparing = not self.comparing
        self.export_menu = False
        if self.comparing:
            self.before_compare = (self.query[3], self.page, self.focus,
                                   self.list_scroll.scroll_y if self.list_scroll else 0)
            self.focus = None
            self.page = 0
        else:
            self.restore_list()
        self.info()

    def restore_list(self):
        self.query[3], self.page, self.focus, self.scroll_restore = self.before_compare
        self.set("search3", self.query[3])

    def clear_search(self):
        if not self.comparing or self.tab != 3:
            if self.tab in self.origins:
                self.origins[self.tab] = None
            self.filters[self.tab] = "매핑 완료" if self.tab == 3 else ""
        self.set("search" + str(self.tab))
        self.query[self.tab] = ""
        self.page = 0
        self.changed = True

    def tick(self):
        if self.closed:
            return
        self.b.rx.pull()
        if not self.visible():
            return
        b, rx = self.b, self.b.rx
        busy = bool(self.task and not self.task.done())
        self.small = self.window.width < 945
        self.compact = self.window.height < 630
        self.split_tools = self.window.width < 1020
        self.wide = self.window.width >= 1250
        self.narrow = self.window.width < 860
        self.tiny = self.window.width < 720
        meta = (rx.state, rx.connections, b.active, busy, self.small, self.compact, self.tab,
                self.split_tools, self.narrow, self.wide, self.tiny)
        if self.changed or meta != self.version:
            self.version, self.changed = meta, False
            self.fit_window()
            self.window.frame.rebuild()
            return
        if self.home:
            return
        if self.tab == 0 and self.connect_button is not None:
            self.connect_button.enabled = bool(self.value("endpoint")) and not busy
        if not getattr(self, "banner", None):
            return
        if self.scroll_restore is not None and self.list_scroll:
            self.list_scroll.scroll_y = self.scroll_restore
            self.scroll_restore = None
        if not self.font_checked:
            width = getattr(self.glyph, "computed_content_width", 0)
            other = getattr(self.fallback, "computed_content_width", 0)
            if width and other:
                self.font_checked = True
                if abs(width - other) < .1:
                    self.font_hint.text = "Korean font unavailable. Enable Autoload for OPC UA Data Bridge and restart Kit."
                    self.font_hint.visible = True
                    self.no_korean = True
        self.footer.text = self.notice
        if busy and b.progress:
            self.footer.text = b.progress
        if rx.state == "Reconnecting" and not self.connecting:
            self.footer.text = b.log.failure or "서버에 다시 연결하고 있습니다."
        current = self.frozen or rx.frame
        if current and current.error:
            self.footer.text = current.error
        self.banner.text = self.status_text(current)
        self.banner.tooltip = self.banner.text
        self.footer.tooltip = self.footer.text
        if self.tab == 0:
            self.path_title.text = self.project_label()
        if self.tab and self.list_area:
            s = self.value("search" + str(self.tab))
            if self.query[self.tab] != s:
                self.page = 0
                self.query[self.tab] = s
                if not self.error and not self.frozen:
                    self.notice = ""
                self.list_area.rebuild()
            elif current is not self.drawn:
                if not current or not current.snapshot:
                    self.list_area.rebuild()
                elif self.tab == 1:
                    self.refresh(current)
                elif (not self.drawn or not self.drawn.snapshot or current.rules is not self.drawn.rules or
                      self.layout_id != self.status_key(current)):
                    self.list_area.rebuild()
                else:
                    self.refresh(current)
        if self.stats and self.tab == 0 and getattr(self, "subs", None) is not rx.subscription_info:
            self.changed = True

    def project_label(self):
        name = self.b.project_path.name if self.b.project_path else "새 연결 설정"
        changed = self.dirty()
        if self.narrow:
            name = name.removesuffix(".project.json")
            if self.b.unresolved and self.b.connected:
                return "변경됨" if changed else "연결 설정"
            if len(name) > 12:
                name = name[:9] + "…"
        return name + ("   ·   변경됨" if changed else "")

    def status_text(self, frame):
        if self.disconnecting:
            return "연결 해제 중"
        if self.connecting:
            return "서버 확인 중" if self.b.connected else "연결 중"
        if self.b.reception_state() != "Live" or not frame or not frame.snapshot:
            return reception_banner(self.b)
        rows = frame.measurements
        live = sum(m.status == "Live" and m.value is not None for m in frame.outputs)
        mapped = sum(category(m) == "매핑 완료" for m in rows)
        if self.b.unresolved:
            return f"보류 {len(self.b.unresolved)}개  ·  수신 {len(rows)}개  ·  정상 측정값 {live}개"
        return f"수신 태그 {len(rows)}개  ·  매핑 {mapped}개  ·  정상 측정값 {live}개"

    def welcome(self, busy):
        recent = self.recent
        with ui.VStack(spacing=10, style=STYLE):
            ui.Spacer(height=8)
            with ui.HStack():
                ui.Spacer(width=22)
                with ui.VStack(spacing=12):
                    ui.Label("OPC UA 연동", height=34, name="title")
                    with ui.HStack(height=86, spacing=12):
                        for title, desc, fn in (
                            ("직접 연결 설정", "서버 주소 입력부터 태그 매핑까지", self.new_setup),
                            ("기존 설정 불러오기", "저장한 연결 정보와 매핑으로 수신",
                             lambda: self.pick("연결 설정 불러오기 (.json)", self.new_setup)),
                        ):
                            with ui.VStack(width=ui.Fraction(1), spacing=3):
                                ui.Button(title, height=48, name="entry", enabled=not busy,
                                          clicked_fn=lambda cb=fn: self.invoke(cb))
                                ui.Label(desc, name="muted", height=26, alignment=ui.Alignment.CENTER)
                    if self.dirty():
                        ui.Line(height=1)
                        with row(44):
                            text("저장하지 않은 설정    " + self.b.endpoint)
                            self.action("이어서 편집", self.resume_setup, 110, not busy)
                    if recent:
                        ui.Line(height=1)
                        with row(52):
                            with ui.VStack(spacing=1):
                                text("최근 설정    " + recent.name, tooltip=recent)
                                text(self.recent_endpoint or "파일 위치를 확인하세요.", name="muted", tooltip=recent)
                            self.action("연결", lambda: self.new_setup(recent), 92,
                                        not busy and bool(self.recent_endpoint), "primary")
                    if self.notice:
                        ui.Label(self.notice, height=44, word_wrap=True, name="error" if self.error else "muted")
                ui.Spacer(width=22)

    def build(self):
        if self.closed:
            return
        b, rx = self.b, self.b.rx
        busy = bool(self.task and not self.task.done())
        self.list_area = self.list_scroll = None
        self.cells.clear()
        self.connect_button = self.banner = None
        if self.home:
            self.welcome(busy)
            return
        with ui.VStack(spacing=5, style=STYLE, margin=8):
            self.font_hint = ui.Label("Korean font unavailable. Enable Autoload for OPC UA Data Bridge and restart Kit.",
                                      height=22, visible=getattr(self, "no_korean", False))
            with row():
                with ui.ZStack(width=1, height=1):
                    # ZStack children otherwise share the same width even with a Korean font.
                    with ui.HStack(width=0):
                        self.glyph = ui.Label("압압압", style={"color": 0})
                    with ui.HStack(width=0):
                        self.fallback = ui.Label("???", style={"color": 0})
                if not b.active:
                    self.action("시작 화면", self.to_home, 90, not busy)
                path = b.project_path.name if b.project_path else "새 연결 설정"
                self.path_title = text(self.project_label(), tooltip=b.project_path or path)
                banner_width = 284 if self.tiny else 342 if self.small else 385
                if self.narrow and not b.active:
                    banner_width = 162
                self.banner = text(self.status_text(b.rx.frame), banner_width)
                if b.unresolved and b.connected:
                    self.action(f"보류 {len(b.unresolved)}개", self.show_held, 96, not busy, "current")
                if busy:
                    if self.disconnecting or self.connecting:
                        ui.Spacer(width=104)
                    else:
                        button("작업 취소", lambda: self.task.cancel(), 104)
                elif b.active:
                    self.action("수신 중지", self.stop, 105)
                else:
                    self.action(f"{len(b.chosen)}개 수신 시작" if b.chosen else "수신 시작", self.start, 138,
                                b.connected and b.chosen and not self.frozen, "primary")
            with row():
                for i, title in enumerate(TABS):
                    self.action(title, lambda n=i: self.switch(n), 87 if self.small else 110,
                                not busy and (i == 0 or (i == 1 and rx.worker) or b.active or self.frozen),
                                "current" if i == self.tab else "")
                ui.Spacer()
                self.action("연결 설정 저장", self.save_dialog, 136,
                            (b.connected or b.project_path or b.records) and not busy,
                            tip="서버 주소, 보안 설정, 수신 목록과 매핑을 JSON 파일 하나에 저장합니다.")
            ui.Line(height=1)
            with ui.ZStack(enabled=not busy or self.tab == 0):
                if self.tab == 0:
                    self.server()
                else:
                    with ui.VStack(spacing=5):
                        self.tools()
                        self.list_area = ui.Frame()
                        self.list_area.set_build_fn(self.table)
            self.footer = text(b.progress if busy and b.progress else self.notice, name="error" if self.error else "muted")

    def server(self):
        b = self.b
        idle = not (b.rx.worker or self.connecting or self.disconnecting)
        with ui.ScrollingFrame(), ui.VStack(height=0, spacing=8):
            with row():
                text("서버 주소", 85)
                self.field("endpoint", enabled=idle)
                if idle:
                    self.connect_button = self.action("연결", self.connect, 88, self.value("endpoint"), "primary")
                elif self.disconnecting:
                    button("해제 중", None, 102, False)
                else:
                    button("연결 취소" if self.connecting else "연결 해제", self.request_disconnect, 102)
            if idle:
                text("opc.tcp://서버주소:포트    서버에 지정된 경로가 있으면 포트 뒤에 입력하세요.", name="muted")
            ui.Line(height=1)
            with row():
                self.action("보안 및 인증 닫기" if self.security else "보안 및 인증", lambda: self.toggle("security"), 156)
                text(f"{b.mode}    ·    {b.auth}", name="muted")
            if self.security:
                with row():
                    text("보안 정책", 85)
                    self.choice("mode", SECURITY_MODES, 286, idle)
                    text("사용자 인증", 100)
                    self.choice("auth", ["Anonymous", "Username / Password"], 213, idle and b.mode != "None")
                if b.mode != "None":
                    for key, title in (("certificate", "클라이언트 인증서"), ("private_key", "개인 키 파일"),
                                       ("server_certificate", "서버 인증서"), ("application_uri", "클라이언트 URI"),
                                       ("key_password", "개인 키 암호"), ("username", "사용자 이름"), ("password", "비밀번호")):
                        if b.auth == "Anonymous" and key in ("username", "password"):
                            continue
                        with row():
                            text(title, 138)
                            self.field(key, "password" in key, enabled=idle)
                            if key in ("certificate", "private_key", "server_certificate"):
                                self.action("찾아보기", lambda k=key: self.pick("인증서 또는 개인 키 선택", lambda p: self.set(k, str(p))), 85, idle)
            if b.active or self.error or b.log.failure:
                ui.Line(height=1)
                with row():
                    if b.active:
                        self.action("구독 정보 닫기" if self.stats else "구독 정보", lambda: self.toggle("stats"), 126)
                    self.action("진단 기록 저장", lambda: self.pick("진단 기록 저장", b.diagnostics, ".txt"), 138)
                    ui.Spacer()
            if self.stats:
                self.subs = b.rx.subscription_info
                for i, title in enumerate(("샘플링 주기", "발행 주기", "큐 크기")):
                    with row():
                        text(title, 132)
                        text("요청   " + ("200 ms", "250 ms", "1")[i], 155)
                        text("서버 적용   " + (self.subs.summary()[i] if self.subs else "—"))
                self.action("태그별 적용값", self.subscription_table, 137, self.subs)
            if b.records:
                ui.Line(height=1)
                text(f"수신 목록 {len(b.records)}개    ·    매핑 규칙 {len(b.rules)}개", name="muted")

    def choice(self, key, values, width, enabled):
        def change(model, *_):
            value = values[model.get_item_value_model().as_int]
            setattr(self.b, key, value)
            if self.b.mode == "None":
                self.b.auth = "Anonymous"
            self.changed = True
        box = ui.ComboBox(values.index(getattr(self.b, key)), *values, width=width, height=27, enabled=enabled)
        box.model.add_item_changed_fn(change)

    def subscription_table(self):
        items = self.b.rx.subscription_info.items
        def build():
            self.inspect_rows([f"{r.name}   {r.node}   {r.path}   ·   {r.sampling} ms   /   {r.queue}   ·   {r.status}   {r.uri}"
                               for r in items])
        self.confirm("태그별 적용값", "태그 · NodeId · 서버 경로 · 샘플링 주기 / 큐 크기 · 상태 · Namespace URI", None, "닫기", build=build)

    def tools(self):
        b = self.b
        if self.tab == 1:
            with row():
                self.action("태그 직접 등록", lambda: self.toggle("manual"), 126, not b.active,
                            "current" if self.manual and not b.active else "")
                self.action("목록 관리", lambda: self.toggle("extra"), 98, True, "current" if self.extra else "")
                if not b.active and (self.retry_review or b.unresolved or (self.extra and b.records)):
                    self.action("저장 태그 대조 후 수신", self.recheck, 180, True,
                                "primary" if self.retry_review else "",
                                "저장한 태그가 모두 일치하면 수신을 시작합니다.")
                ui.Spacer()
            if self.extra:
                with row():
                    text("수신 목록", 85, "heading")
                    self.action("JSON 불러오기", lambda: self.pick("수신 목록 불러오기 (.json)", self.import_selection),
                                138, not b.active, tip="서버에서 확인한 태그를 수신 목록에 추가합니다.")
                    self.action("JSON 저장", self.save_selection, 110, b.chosen,
                                tip=f"선택한 태그 {len(b.chosen)}개를 저장합니다. 검색 조건은 적용하지 않습니다.")
            if self.manual and not b.active:
                with row():
                    for key, title in (("uri", "Namespace URI"), ("node", "NodeId")):
                        text(title, 129 if key == "uri" else 64)
                        self.field(key)
                with row():
                    text("표시명", 72)
                    self.field("alias")
                    text("단위", 40)
                    self.field("manual_unit")
                    self.action("목록에 추가", self.add_tag, 110)
        elif self.tab == 2 and not (self.compact and self.draft is not None):
            def json_buttons():
                self.action("매핑 불러오기 (JSON)", lambda: self.pick("매핑 JSON 불러오기 (.json)", self.import_json),
                            168, not self.frozen, tip="매핑 파일이나 연결 설정에서 매핑만 불러옵니다.")
                self.action("매핑 저장 (JSON)", self.export_json, 146, b.rules and not self.frozen,
                            tip="다른 수신 목록에도 적용할 수 있도록 매핑만 저장합니다.")
            with row():
                self.action("매핑 Excel 만들기", self.write_excel, 150, not self.frozen,
                            tip="수신 중인 모든 태그와 기존 매핑을 Excel 양식에 채워 저장합니다.")
                self.action("작성한 Excel 불러오기", lambda: self.pick("매핑 Excel 불러오기 (.xlsx)", self.import_excel),
                            178, not self.frozen, tip="작성한 양식을 열고 적용할 행을 선택합니다.")
                if not self.tiny:
                    ui.Spacer(width=10)
                    json_buttons()
                if not self.split_tools:
                    ui.Spacer()
                    self.mapping_commands()
            if self.split_tools:
                with row():
                    if self.tiny:
                        json_buttons()
                        ui.Spacer()
                    self.mapping_commands()
        with row():
            text("검색", 44)
            self.field("search" + str(self.tab))
            only_search = self.tab == 1 or self.comparing
            self.action("검색 지우기" if only_search else "검색·필터 초기화", self.clear_search,
                        106 if only_search else 144)
            if self.tab == 3 and not self.comparing:
                self.action("Excel 내보내기", lambda: self.toggle("export_menu"), 142, not self.frozen,
                            "current" if self.export_menu else "")

    def mapping_commands(self):
        b = self.b
        self.action("매핑 비교", lambda: self.pick("설정 또는 매핑 비교", self.compare), 96, not self.frozen)
        self.action("실행 취소", self.undo, 96, b.undo_stack and not self.frozen)
        self.action("다시 실행", lambda: self.undo(True), 96, b.redo_stack and not self.frozen)

    def visible_tags(self):
        b, catalog = self.b, self.b.rx.catalog
        if self.scope == "chosen":
            scope = b.chosen
        elif self.scope == "all":
            scope = (catalog.keys if catalog else set()) | b.registered.keys()
        else:
            scope = catalog.scope(self.scope, self.descend) if catalog else set()
        return [t for t in b.rx.tags if t["identifier"] in scope and
                matches(t, self.query[1], b.overrides.get(t["identifier"], {}).get("metric", ""))]

    def tree(self):
        catalog = self.b.rx.catalog
        def branch(key, title, trail):
            if key in trail:
                return
            kids = catalog.groups.get(key, [])
            mark = ("- " if key in self.expanded else "+ ") if kids or key not in catalog.children else ""
            with ui.HStack(height=28):
                if trail:
                    ui.Spacer(width=12 * min(len(trail), 7))
                self.action(mark + title, lambda: self.scan(key, False), ui.Fraction(1),
                            not self.b.active or key in catalog.children, "current" if key == self.scope else "")
            if key in self.expanded:
                for child, name in kids:
                    branch(child, name, trail | {key})
        with ui.ScrollingFrame(width=164 if self.small else 212), ui.VStack(height=0, spacing=3):
            self.action(f"수신할 태그 ({len(self.b.chosen)})", lambda: self.scope_only("chosen"), ui.Fraction(1),
                        True, "current" if self.scope == "chosen" else "")
            self.action("조회한 태그", lambda: self.scope_only("all"), ui.Fraction(1),
                        True, "current" if self.scope == "all" else "")
            if catalog:
                branch(ROOT_NODE, "Objects", set())

    def scope_only(self, scope):
        self.scope, self.page = scope, 0
        self.changed = True

    async def scan(self, key, sub, force=False):
        if not self.b.active and (force or sub or key not in self.b.rx.catalog.children):
            await self.b.browse(key, recursive=sub, force=force)
        self.scope_only(key)
        self.descend = sub
        if not sub and key in self.expanded:
            self.expanded.remove(key)
        else:
            self.expanded.add(key)
        catalog = self.b.rx.catalog
        bad = len(catalog.failures)
        count = len(catalog.scope(key, sub))
        info = f"현재 경로에서 태그 {count}개 조회"
        if not sub and catalog.groups.get(key):
            if not (count or bad or catalog.truncated or self.b.active or self.query[1]):
                self.info()
                return
            info = f"이 경로의 태그 {count}개 · 하위 경로 {len(catalog.groups[key])}개"

        self.info(info +
                  (f" · 조회 실패 {bad}개" if bad else "") + (" · 조회 한도 도달" if catalog.truncated else ""),
                  bool(bad or catalog.truncated))

    async def add_tag(self):
        await self.b.add(*(self.value(k) for k in ("uri", "node", "alias", "manual_unit")))
        self.scope_only("chosen")
        for k in ("uri", "node", "alias", "manual_unit"):
            self.set(k)
        self.info("수신 목록에 추가했습니다.")

    async def export_tags(self, keys):
        # Browsing defers type/unit reads. The worker replaces the catalog copy
        # after metadata(), so reselect by address before serialising the tags.
        b = self.b
        tags = b.tags
        if not keys or not keys.issubset(tags):
            raise ValueError("내보낼 태그를 다시 조회하세요.")
        missing = {k for k in keys if not tags[k].get("data_type")}
        if missing:
            self.b.progress = f"태그 {len(missing)}개의 자료형과 단위 확인 중"
            try:
                await b.rx.metadata(missing)
            finally:
                self.b.progress = ""
        rows = [t for t in b.rx.tags if t["identifier"] in keys]
        if len(rows) != len(keys):
            raise ValueError("태그 목록이 바뀌었습니다. 다시 조회하세요.")
        return rows

    def save_selection(self):
        b = self.b
        keys = set(b.chosen)
        async def write(path):
            tags = await self.export_tags(keys)
            unknown = sum(not t.get("data_type") for t in tags)
            if unknown:
                raise ValueError(f"태그 {unknown}개의 자료형을 확인할 수 없어 저장하지 못했습니다. 다시 조회하세요.")
            tag_files.save_selection(path, b.endpoint, tags, b.overrides)
            self.info(f"{path.name}에 수신할 태그 {len(tags)}개를 저장했습니다.")
        self.pick("수신 목록 저장 (.json)", write, ".json", False)

    async def import_selection(self, path):
        try:
            records = tag_files.load_selection(path, self.b.endpoint)
        except ValueError as exc:
            if str(exc) == "Endpoint mismatch":
                raise ValueError("목록에 저장된 서버 주소가 현재 연결된 주소와 다릅니다.") from exc
            if str(exc) == "Selection file too large":
                raise ValueError("수신 목록 파일은 32 MB까지 불러올 수 있습니다.") from exc
            if str(exc) == "Invalid tag list":
                kind = json_kind(path)
                if kind and kind != "selection":
                    raise ValueError(JSON_HINTS[kind]) from exc
            raise ValueError("수신 목록을 읽을 수 없습니다. ‘목록 관리’에서 저장한 JSON 파일을 선택하세요.") from exc
        # As with older project files, resolve omitted metadata on the server.
        # The receiver still checks the saved path, address, name and overrides.
        for record in records.values():
            if not record["data_type"] and not record["server_unit"]:
                record["metadata_pending"] = True
        self.review_selection(await self.b.review(records))

    async def recheck(self):
        self.review_selection(await self.b.review(self.b.records), auto=True, project_review=True)

    def export_catalog(self):
        keys = {t["identifier"] for t in self.visible_tags()}
        async def write(path):
            rows = await self.export_tags(keys)
            await asyncio.to_thread(tag_files.export_catalog, path, self.b.endpoint, rows)
            unknown = sum(not t.get("data_type") for t in rows)
            hint = f"  자료형 미확인 {unknown}개" if unknown else ""
            self.info(f"{path.name}에 태그 {len(rows)}개와 서버 경로를 저장했습니다.{hint}")
        self.pick("현재 목록 Excel 내보내기 (.xlsx)", write, ".xlsx", False)

    @staticmethod
    def status_key(frame):
        return tuple((k, m.status) for k, m in by_key(frame).items())

    def comparison_table(self, frame):
        groups = compare_sources(frame, self.query[3])
        with row():
            self.action("목록으로", self.toggle_compare, 105)
            text(comparison_summary(groups), tooltip="")
        with row():
            for title in ("측정 대상", "측정 항목", "HYCONIS  실측", "HYSYS  해석"):
                text(title, name="muted")
        keys = self.page_items(sorted(groups, key=lambda pair: tuple(map(natural_key, pair))))
        self.list_scroll = ui.ScrollingFrame()
        with self.list_scroll, ui.VStack(height=0, spacing=2):
            for key in keys:
                with row(28):
                    text(key[0])
                    text(key[1])
                    self.cells[key] = [text("") for _ in mapping.ORIGINS]
            if not keys:
                text("일치하는 측정 항목이 없습니다.")
        text("매핑 없음    해당 출처에 연결한 태그가 없습니다.", name="muted")
        self.refresh_comparison(groups)

    def refresh_comparison(self, groups):
        for key, cells in self.cells.items():
            for origin, cell in zip(mapping.ORIGINS, cells):
                m = groups.get(key, {}).get(origin)
                if m is None:
                    cell.text, cell.tooltip = "매핑 없음", ""
                else:
                    cell.text = (f"{number(m.value)} {m.unit}".strip()
                                 if m.status == "Live" and m.value is not None else label(m.status))
                    cell.tooltip = f"{m.identifier}    {m.quality}    {korea_time(m.received_at)} KST"

    def table(self):
        self.cells.clear()
        self.drawn = frame = self.frozen or self.b.rx.frame
        self.detail = None
        self.layout_id = self.status_key(frame) if frame and frame.snapshot else None
        if self.tab == 1:
            with ui.HStack(spacing=6):
                self.tree()
                with ui.VStack(spacing=4):
                    tags = self.visible_tags()
                    keys = {t["identifier"] for t in tags}
                    def pick(on):
                        held = keys.intersection(self.b.unresolved) if on else set()
                        if keys - held:
                            self.b.choose(keys - held, on)
                        self.info()
                        if held:
                            self.info(f"보류 중인 태그 {len(held)}개는 전체 선택에서 제외했습니다. 변경 내용을 확인하세요.")
                    def selection_buttons():
                        self.action("전체 선택", lambda: pick(True), 88, keys,
                                    tip="검색 조건에 맞는 모든 페이지의 태그를 선택합니다.")
                        self.action("전체 선택 해제", lambda: pick(False), 120, keys,
                                    tip="현재 목록의 모든 페이지에서 선택을 해제합니다.")
                    browse = self.scope not in ("chosen", "all") and not self.b.active
                    split = browse and self.narrow
                    with row():
                        if browse:
                            self.action("하위 태그 조회", lambda: self.scan(self.scope, True), 126, True, "primary")
                            self.action("새로고침", lambda: self.scan(self.scope, True, True), 88,
                                        tip="서버에서 하위 태그를 다시 조회합니다.")
                        self.action("현재 목록 내보내기 (Excel)", self.export_catalog, 207, tags,
                                    tip=f"체크 여부와 관계없이 모든 페이지의 태그 {len(tags)}개를 저장합니다.")
                        ui.Spacer()
                        if not split and not self.b.active:
                            selection_buttons()
                    if split and self.tiny:
                        with row():
                            selection_buttons()
                    items = self.page_items(tags, selection_buttons if split and not self.tiny else None)
                    with row():
                        text("선택", 46)
                        for h in self.headings():
                            text(h, self.tag_width(h), name="muted")
                    if not items:
                        self.empty_tag_list()
                        self.refresh(frame)
                        return
                    self.list_scroll = ui.ScrollingFrame()
                    with self.list_scroll, ui.VStack(height=0, spacing=2):
                        for t in items:
                            k = t["identifier"]
                            full = (self.b.endpoint, t["namespace_uri"], t["node_id"])
                            with row(26):
                                check = ui.SimpleBoolModel(k in self.b.chosen)
                                ui.CheckBox(model=check, width=46, enabled=not self.b.active)
                                check.add_value_changed_fn(lambda model, key=k: self.set_checked(key, model.as_bool))
                                self.cells[full] = [text("", self.tag_width(h), tooltip=t.get("path_text", "") + "\n"
                                                         + t["namespace_uri"] + "   " + t["node_id"])
                                                    for h in self.headings()]
            self.refresh(frame)
            return
        if not frame or not frame.snapshot:
            text("변환 대기 중" if self.b.active else "수신을 시작하세요.")
            return
        with ui.VStack(spacing=4):
            if self.tab == 3 and self.comparing:
                self.comparison_table(frame)
                return
            compact_edit = self.tab == 2 and self.compact and self.draft is not None
            if not any(getattr(r, "origin", "") for r in frame.rules.values()):
                self.origins[self.tab] = None
            elif not compact_edit:
                with row():
                    for origin, title in ((None, "전체 출처"), ("HYCONIS", "HYCONIS 실측"),
                                          ("HYSYS", "HYSYS 해석"), ("", "미지정")):
                        self.action(title, lambda v=origin: self.set_origin(v), 117, True,
                                    "current" if self.origins[self.tab] == origin else "")
                    if self.tab == 3:
                        ui.Spacer()
                        self.action("실측 · 해석 비교", self.toggle_compare, 152, True, "primary")
            result, counts, hidden = search_rows(frame, self.query[self.tab], self.filters[self.tab],
                                                origin=self.origins[self.tab], outputs=self.tab == 3)
            data = by_key(frame, outputs=self.tab == 3)
            if self.tab == 3:
                def order(k):
                    return natural_key(data[k].target), natural_key(data[k].quantity), data[k].origin
                result.sort(key=order)
            else:
                result.sort(key=lambda k: natural_key(frame.snapshot.tags[k].path_text))
            if self.tab == 3 and self.export_menu:
                with row():
                    text("Excel로 저장할 범위", 162)
                    self.action(f"현재 표시 {len(result)}개", lambda: self.results(result), 166, result)
                    self.action(f"전체 출력 {len(data)}개", lambda: self.results(sorted(data, key=order)), 166, data)
                    text("모든 페이지 포함", name="muted")
            if not compact_edit:
                with row():
                    for s in STATES:
                        name = s if s != STATES[0] else ""
                        n = counts[s] if name else sum(counts.values())
                        self.action(f"{name or '전체'} {n}", lambda v=name: self.filter(v),
                                    ui.Fraction(1), True, "current" if self.filters[self.tab] == name else "")
            if self.tab == 3 and not counts["매핑 완료"] and not self.query[3] and self.origins[3] is None and not hidden:
                with row():
                    text("현재 수신 목록에 적용된 매핑이 없습니다.")
                    self.action("태그 매핑으로 이동", lambda: self.switch(2), 174, True, "primary")
            if (self.query[self.tab] and not compact_edit and len(result) <= PAGE) or hidden:
                with row():
                    text(f"검색 결과 {len(result)}개" if self.query[self.tab] else f"표시 {len(result)}개")
                    if hidden:
                        self.action(f"필터로 숨긴 {hidden}개도 보기", self.unfilter, 230)
            weights = {"서버 경로": 2.3, "원본 태그": 1.65, "측정 대상": 1.36,
                       "측정 항목": 1.46, "NodeId": 1.58, "시각 (KST)": 1.25,
                       "단위": .78, "출력 단위": .8, "원본 단위": .8}
            def width(column):
                return ui.Fraction(weights.get(column, 1))
            items = self.page_items(result)
            titles = self.headings()
            total = sum(weights.get(h, 1) for h in titles)
            first_width = (self.window.width - 30 - 5 * len(titles)) * weights[titles[0]] / total
            with row():
                for title in titles:
                    text(title, width(title), name="muted")
            self.list_scroll = ui.ScrollingFrame()
            with self.list_scroll, ui.VStack(height=0, spacing=2):
                for k in items:
                    s = frame.snapshot.tags[k[:3]]
                    with row(28):
                        first = (s.browse_name or s.display_name) if self.tab == 2 else (data[k].target or "—")
                        # Long plant names must not move the other columns in this row.
                        limit = max(5, int(first_width / (9 if first.isascii() else 16)))
                        caption = first if len(first) <= limit else first[:limit-4] + "…" + first[-3:]
                        self.action(caption, lambda key=k: self.select_row(key), width(titles[0]), True,
                                    "current" if self.focus == k else "", first)
                        self.cells[k] = [text("", width(title), tooltip=s.path_text + "\n" + k[1] + "   " + k[2])
                                         for title in titles[1:]]
                        for cell in self.cells[k]:
                            cell.set_mouse_pressed_fn(lambda x, y, btn, mods, key=k:
                                                      self.invoke(self.select_row, key) if btn == 0 else None)
                if not items and not hidden:
                    origin = self.origins[self.tab]
                    if not counts and origin is not None:
                        subject = f"{origin} 태그" if origin else "출처가 지정되지 않은 태그"
                        text(f"현재 수신 목록에 {subject}가 없습니다.")
                    elif self.query[self.tab]:
                        text(f"‘{self.query[self.tab]}’에 맞는 항목이 없습니다.")
                    elif self.tab != 3 or counts["매핑 완료"] or origin is not None:
                        text(f"‘{self.filters[self.tab] or '전체'}’에 해당하는 항목이 없습니다.")
            if self.tab == 2 and self.focus and self.focus in data and self.draft is not None:
                sample = frame.snapshot.tags[self.focus]
                with row():
                    text(f"편집 중    {sample.path_text or sample.display_name}     ·     {self.focus[2]}", name="heading")
                    if self.focus not in items:
                        self.action("편집 태그로 돌아가기", self.return_to_edit, 184, True, "primary")
                        self.action("입력 취소", self.end_edit, 94)
                if self.focus in items:
                    self.edit_fields()
                else:
                    text("검색 또는 페이지 이동으로 편집 태그가 숨겨졌습니다. 해당 태그로 돌아가서 적용하세요.")
            if self.focus and (self.focus in items or (self.tab == 2 and self.focus in data)):
                self.detail = text("")

            elif self.tab == 2:
                text("행을 선택하고 측정 대상과 항목을 입력하세요.", name="muted")
            else:
                if items:
                    text("행을 선택하면 원본 태그와 수신 시각이 표시됩니다.", name="muted")
        self.refresh(frame)

    def empty_tag_list(self):
        catalog = self.b.rx.catalog
        groups = catalog.groups.get(self.scope, []) if catalog else []
        if self.query[1]:
            here = {"all": "조회한 태그", "chosen": "수신할 태그"}.get(self.scope, "선택한 경로")
            hint = f"{here}에서 ‘{self.query[1]}’에 맞는 태그가 없습니다."
        elif self.retry_review:
            hint = "저장된 태그를 대조한 뒤 수신을 시작하세요."
        elif groups and not self.descend and not self.b.active:
            hint = f"하위 경로 {len(groups)}개가 있습니다. 위의 ‘하위 태그 조회’를 누르세요."
        elif self.scope == "chosen":
            hint = "수신할 태그가 없습니다. 왼쪽에서 설비를 선택하세요."
        else:
            hint = "이 경로에 표시할 태그가 없습니다."
        with ui.ZStack():
            ui.Rectangle(style={"background_color": 0xff302e2c})
            ui.Label(hint, alignment=ui.Alignment.CENTER, word_wrap=True)

    def unfilter(self):
        self.filters[self.tab] = ""
        self.page = 0

    def set_checked(self, key, on):
        try:
            if on and key in self.b.unresolved:
                self.invoke(self.confirm_held, key)
                return
            self.b.choose([key], on)
            self.info()
            if self.list_scroll and self.scope != "chosen":
                self.scroll_restore = self.list_scroll.scroll_y
            self.changed = True
        except ValueError as exc:
            self.info(exc, True)

    def confirm_held(self, key):
        detail = self.b.held_details[key]
        def select():
            self.b.choose([key], True)
            self.info("현재 서버의 태그를 선택했습니다. 수신 후 매핑을 확인하세요.")
        self.confirm("보류 태그 선택", "설정값 > 서버값\n현재 서버 정보로 이 태그를 선택하시겠습니까?",
                     select, "현재 태그 선택", build=lambda: self.inspect_rows(detail))

    def page_items(self, rows, extra=None):
        last = max(0, (len(rows) - 1) // PAGE)
        self.page = min(last, max(self.page, 0))
        start = self.page * PAGE
        if last or self.tab == 1:
            def turn(n):
                self.page += n
            with row():
                scope = "검색 결과" if self.query[self.tab] else "전체"
                span = f" 중 {start + 1}–{min(start + PAGE, len(rows))}" if last else ""
                text(f"{scope} {len(rows):,}개{span}", name="muted")
                if last:
                    self.action("이전", lambda: turn(-1), 58, self.page)
                    self.action("다음", lambda: turn(1), 58, self.page < last)
                if extra:
                    extra()
        return rows[start:start + PAGE]

    def tag_width(self, title):
        if title == "서버 경로":
            return ui.Fraction(1.4 if self.b.active else 1.8)
        if title == "수신값":
            return 106
        if title == "시각 (KST)":
            return 98
        if title == "단위":
            return 59 if self.small else 72
        if title == "품질":
            return 71 if self.small else 84
        return ui.Fraction(1)

    def headings(self):
        if self.tab == 1:
            if not self.b.active:
                return ("태그", "서버 경로", "NodeId", "단위")
            address = () if self.narrow else ("NodeId",)
            return ("태그", "서버 경로") + address + ("수신값", "단위", "품질") + (() if self.small else ("시각 (KST)",))
        if self.tab == 2:
            return ("원본 태그", "서버 경로", "출처", "매핑 상태", "측정 대상", "측정 항목", "출력 단위") + (
                ("NodeId",) if self.wide else ()) + (() if self.small else ("원본값", "원본 단위"))
        return ("측정 대상", "측정 항목", "출처", "값", "단위", "상태") + (
            () if self.small else ("시각 (KST)", "원본 태그", "서버 경로"))

    def refresh(self, frame):
        self.drawn = frame
        if self.tab == 3 and self.comparing and frame:
            # Only values change between layout rebuilds. Keep search off the hot path.
            self.refresh_comparison(compare_sources(frame))
            return
        rows = by_key(frame, outputs=self.tab == 3)
        tags = self.b.tags if self.tab == 1 else {}
        for key, cells in self.cells.items():
            m = rows.get(key)
            sample = frame.snapshot.tags[key[:3]] if m else None
            stamp = korea_time(m.received_at)[11:23] if m else ""
            if self.tab == 1:
                t = tags.get(address_key(key[1], key[2]))
                if not t:
                    continue
                alias = self.b.overrides.get(t["identifier"], {}).get("metric")
                values = (alias or t.get("browse_name") or t["metric"], path_label(t, query=self.query[1]))
                if not (self.b.active and self.narrow):
                    values += (key[2],)
                if self.b.active:
                    values += (number(sample.value) if sample else "", sample.unit if sample else t.get("unit", ""),
                               (sample.quality if sample.state == "Current" else label(sample.state)) if sample else "", stamp)
                else:
                    values += (t.get("unit", ""),)
            elif not m:
                continue
            elif self.tab == 2:
                rule = frame.rules.get(key)
                extra = len(getattr(rule, "extra_targets", ()))
                target = f"{m.target} +{extra}" if extra else m.target
                values = (parent_label(sample, self.query[self.tab]), getattr(m, "origin", "") or "—",
                          category(m), target, m.quantity, m.unit)
                if self.wide:
                    values += (key[2],)
                values += (number(sample.value), sample.unit or (rule.input_unit if rule else ""))
            else:
                values = (m.quantity, getattr(m, "origin", "") or "—", number(m.value), m.unit, label(m.status), stamp,
                          sample.browse_name or sample.display_name, parent_label(sample, self.query[self.tab]))
            for cell, v in zip(cells, values):
                if cell.text != str(v):
                    cell.text = str(v)
                    if self.tab == 1:
                        cell.tooltip = f"{v}\n{t.get('path_text', '')}\n{key[1]}   {key[2]}"
        if self.tab in (2, 3) and self.detail and self.focus in rows:
            key = self.focus
            s = frame.snapshot.tags[key[:3]]
            stamp = korea_time(rows[key].received_at)[11:23]
            targets = rows[key].target if self.tab == 3 else mapping.target_text(frame.rules.get(key))
            prefix = f"{targets}   ·   " if targets else ""
            self.detail.text = (f"{prefix}수신 {stamp or '—'} KST    {s.path_text or s.display_name}   ·   {key[2]}   ·   "
                                f"{number(s.value)} {s.unit}   ·   {s.quality}")
            self.detail.tooltip = self.detail.text + "\n" + key[1] + "   " + korea_time(s.received_at)

    fields = ("target", "quantity", "input_unit", "unit", "description")

    def values(self):
        return tuple(self.value(k) for k in self.fields) + (self.unitless.as_bool, self.value("origin"))

    def has_draft(self):
        return self.draft is not None and self.values() != self.draft

    def select_row(self, key, discard=False):
        if key == self.focus and self.draft is not None:
            return
        if self.has_draft() and not discard:
            self.confirm("매핑 편집", "적용하지 않은 입력을 버리고 다른 태그를 선택하시겠습니까?",
                         lambda: self.select_row(key, True), "입력 버리기")
            return
        if self.list_scroll:
            self.scroll_restore = self.list_scroll.scroll_y
        self.focus = key
        self.draft = None
        self.info()
        if self.tab != 2:
            return
        f = self.frozen or self.b.frame()
        r = self.b.rules.get(key)
        sample = f.snapshot.tags[key]
        for k in self.fields:
            self.set(k, sample.unit if k == "input_unit" and sample.unit else getattr(r, k, ""))
        self.set("target", mapping.target_text(r))
        self.set("origin", getattr(r, "origin", ""))
        self.unitless = ui.SimpleBoolModel(bool(r and r.unitless))
        self.draft = self.values()

    def edit_fields(self):
        with row():
            text("데이터 출처", 84)
            names = ("", *mapping.ORIGINS)
            box = ui.ComboBox(names.index(self.value("origin")), "미지정", *mapping.ORIGINS, width=135, height=27)
            box.model.add_item_changed_fn(
                lambda model, *_: self.set("origin", names[model.get_item_value_model().as_int]))
            text("측정 대상", 72)
            self.field("target")
            text("여러 대상은 세미콜론(;)으로 구분", 205, "muted")
        with row():
            for k, title in zip(self.fields[1:], ("측정 항목", "원본 단위", "출력 단위")):
                text(title, 72)
                self.field(k)
        with row():
            text("설명", 52)
            self.field("description")
            checked("단위 없음", self.unitless)
            self.action("매핑 적용", lambda: self.edit("map"), 94, True, "primary")
            self.action("제외", lambda: self.edit("exclude"), 60)
            self.action("해제", lambda: self.edit("clear"), 60, self.focus in self.b.rules)
            self.action("입력 취소", self.end_edit, 90)

    def return_to_edit(self):
        self.clear_search()
        frame = self.frozen or self.b.frame()
        result = sorted(by_key(frame), key=lambda k: natural_key(frame.snapshot.tags[k].path_text))
        self.page = result.index(self.focus) // PAGE
        self.scroll_restore = (result.index(self.focus) % PAGE) * 30

    def edit(self, kind):
        frame = self.frozen or self.b.frame()
        rows = search_rows(frame, self.value("search2"), self.filters[2], origin=self.origins[2])[0]
        rows.sort(key=lambda k: natural_key(frame.snapshot.tags[k].path_text))
        if self.tab != 2 or self.focus not in rows[self.page * PAGE:(self.page + 1) * PAGE]:
            raise ValueError("편집 중인 원본 태그로 돌아가서 적용하세요.")
        s = frame.snapshot.tags[self.focus]
        target, quantity, source, unit, desc, unitless, origin = self.values()
        rule = None
        if kind == "map":
            rule = mapping.make_rule(s, target, quantity, unit, desc, unitless=unitless, input_unit=source, origin=origin)
        elif kind == "exclude":
            rule = mapping.base.make_exclusion(s, desc)
        self.b.set_rule(self.focus, rule)
        self.end_edit()
        self.info("매핑 설정을 변경했습니다.")

    def end_edit(self):
        self.focus = self.draft = None
        if self.frozen:
            self.tab = 1 if self.b.rx.worker else 0
            self.frozen = None
        self.info()

    def guard_draft(self):
        if self.has_draft():
            raise ValueError("먼저 편집하던 태그에 매핑을 적용하거나 입력을 취소하세요.")

    def undo(self, redo=False):
        self.guard_draft()
        self.end_edit()
        self.b.history(redo)
        self.info("매핑 변경을 다시 적용했습니다." if redo else "마지막 매핑 변경을 취소했습니다.")

    def export_json(self):
        self.guard_draft()
        def write(path):
            self.b.export_rules(path)
            self.info(f"{path.name}에 매핑 규칙 {len(self.b.rules)}개를 저장했습니다.")
        self.pick("매핑 JSON 저장 (.json)", write, ".json")

    def write_excel(self):
        self.guard_draft()
        f = self.b.frame()
        async def write(path):
            await asyncio.to_thread(workbook.template, path, f.snapshot, f.rules, backend=mapping)
            self.info(f"{path.name}에 매핑 양식을 저장했습니다.")
        self.pick("매핑 Excel 만들기 (.xlsx)", write, ".xlsx", False)

    def results(self, keys):
        # Table buttons can survive many data updates between redraws.
        f = self.b.frame()
        data = by_key(f, outputs=True)
        if not set(keys).issubset(data):
            raise ValueError("수신 목록이 바뀌었습니다. 내보낼 목록을 확인하세요.")
        selected = [data[key] for key in keys]
        self.export_menu = False
        async def write(path):
            count = await asyncio.to_thread(workbook.export_outputs, path, f.snapshot, f.rules, selected)
            self.info(f"{path.name}에 변환 결과 {count}개를 저장했습니다.")
        self.pick("변환 결과 Excel 저장 (.xlsx)", write, ".xlsx", False)

    def inspect_rows(self, lines):
        with ui.ScrollingFrame(height=344), ui.VStack(height=0, spacing=2):
            for line in lines:
                text(line.replace("→", ">"))

    def read_mapping(self, path):
        try:
            return mapping.read_rules(path)
        except ValueError as original:
            try:
                saved = project.load_project(path)
            except ValueError:
                kind = json_kind(path)
                if kind in ("selection", "invalid"):
                    raise ValueError(JSON_HINTS[kind]) from original
                if kind == "project":
                    raise
                if not kind:
                    raise ValueError("매핑 또는 연결 설정을 저장한 JSON 파일을 선택하세요.") from original
                raise original
            return saved.endpoint, saved.rules

    def compare(self, path):
        source, rules = self.read_mapping(path)
        note, lines = mapping_report(source, rules, self.b.frame())
        self.confirm("매핑 비교", f"{path.name} > 현재 설정의 매핑\n{note}", None, "닫기",
                     build=(lambda: self.inspect_rows(lines)) if lines else None)

    async def import_excel(self, path):
        self.guard_draft()
        f = self.b.frame()
        report = await asyncio.to_thread(workbook.inspect_template, path, f.snapshot, f.rules, backend=mapping)
        self.review_import(path, report.entries, len(report.missing), len(report.changed), report.skipped,
                           report.source)

    def import_json(self, path):
        self.guard_draft()
        endpoint, rules = self.read_mapping(path)
        eligible, missing, changed = match_import(endpoint, rules, self.b.frame().snapshot)
        self.review_import(path, eligible, missing, changed, 0, endpoint)

    def review_import(self, path, entries, missing, changed, skipped, source):
        other = bool(source and source != self.b.endpoint)
        note = (f"파일    {source}\n현재    {self.b.endpoint}\n" if other else "")
        if not entries:
            self.confirm("매핑 확인", note + f"적용할 태그가 없습니다. 미조회 {missing}개, 원본 변경 {changed}개, 미입력 {skipped}개",
                         None, "닫기")
            return
        prior = self.b.rules
        tags = self.b.frame().snapshot.tags
        kinds = {k: change_kind(prior, k, r) for k, r in entries.items()}
        choices = {k: ui.SimpleBoolModel(not other and kinds[k] != "동일") for k in entries}
        selected = {k for k, model in choices.items() if model.as_bool}
        totals = action = None
        selecting = False

        def update():
            if not selecting and action is not None:
                totals.text = import_summary(kinds, selected)
                action.text = f"선택 {len(selected):,}개 적용"
                action.enabled = bool(selected)

        def toggle(key, on):
            if on:
                selected.add(key)
            else:
                selected.discard(key)
            update()

        def bind(widget):
            nonlocal action
            action = widget
            update()

        def apply():
            wanted = {k: r for k, r in entries.items() if k in selected}
            if not wanted:
                raise ValueError("선택한 행이 없습니다.")
            if prior is not self.b.rules:
                raise ValueError("매핑이 변경됐습니다. 파일을 다시 열어 주세요.")
            self.b.check_import(wanted)
            self.end_edit()
            self.info(f"{len(wanted)}개 선택 · 변경 {sum(kinds[k] != '동일' for k in wanted)}개 · 나머지는 기존 설정 유지")

        def rows():
            nonlocal totals
            def select_all(on):
                nonlocal selecting
                selecting = True
                try:
                    for model in choices.values():
                        model.set_value(on)
                finally:
                    selecting = False
                update()
            with row():
                totals = text("")
                button("전체 선택", lambda: select_all(True))
                button("전체 선택 해제", lambda: select_all(False), 130)
            with row():
                ui.Spacer(width=25)
                text("구분", 48, "muted")
                text("서버 경로 · NodeId", 244, "muted")
                text("현재 매핑", name="muted")
                ui.Spacer(width=20)
                text("적용 후", name="muted")
            with ui.ScrollingFrame(height=282), ui.VStack(height=0):
                for k, rule in entries.items():
                    with row(52):
                        choices[k].add_value_changed_fn(lambda model, key=k: toggle(key, model.as_bool))
                        ui.CheckBox(model=choices[k], width=25)
                        text(kinds[k], 48, "muted" if kinds[k] == "동일" else "")
                        route = tags[k].path_text
                        short = route.split("\n")[0].removeprefix("Objects › ") if route else tags[k].display_name
                        with ui.VStack(width=244, height=50):
                            text(short, tooltip=route)
                            text(k[2], name="muted", tooltip=f"{k[1]}   {k[2]}")
                        mapping_preview(prior.get(k))
                        text(">", 20)
                        mapping_preview(rule)
            return bind

        hint = ("서버 주소가 다릅니다. 같은 설비인지 확인한 뒤 행을 직접 선택하세요." if other else
                "신규·변경 행만 체크했습니다. 선택하지 않은 행은 기존 설정이 유지됩니다.")
        message = f"{path.name}     미조회 {missing}개    원본 변경 {changed}개    미입력 {skipped}개"
        self.confirm("매핑 확인", note + message + "\n" + hint, apply, "선택 적용", build=rows)

    async def shutdown(self):
        self.closed = True
        if self.task and not self.task.done():
            if not self.disconnecting:
                self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        await self.b.shutdown()

    def dispose(self):
        self.closed = True
        if self.picker:
            self.picker.hide()
            self.picker = None
        self.hide_dialog()
        if self.window:
            self.window.destroy()
            self.window = None
        self.cells.clear()
        self.models.clear()
