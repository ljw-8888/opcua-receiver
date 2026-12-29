"""Dockable Kit controls. Only this module and extension.py own UI objects."""
import asyncio
import inspect
import hashlib
import json
import time
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import url2pathname

import omni.ui as ui

from .controller import Bridge, by_key, category, search_rows, parent_label
from .integration import change_kind, import_summary, match_import
from .core import mapping, tag_files, workbook, project
from .core.display_format import korea_time, natural_key
from .core.mapping_diff import output_changes, describe, summary
from .core.receiver import SECURITY_MODES, validate_endpoint
from .core.tag_catalog import ROOT_NODE, address_key, matches, path_label

TITLE = "OPC UA Data Bridge"
TABS = ("서버 연결", "수신 태그", "태그 매핑", "변환 결과")
STATES = ("전체 상태", "매핑 완료", "미매핑", "확인 필요", "오류", "제외")
PAGE = 48
STYLE = {
    "Label": {"font_size": 16, "color": 0xffeeeeee},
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
          "Duplicate": "중복", "Waiting": "수신 대기", "Missing": "값 없음"}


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


def text(value, width=0, name="", tooltip=None):
    return ui.Label(str(value), name=name, width=width or ui.Fraction(1), height=25,
                    elided_text=True, tooltip=str(value if tooltip is None else tooltip))


def button(title, fn, width=100, enabled=True, name="", **opts):
    return ui.Button(title, clicked_fn=fn, width=width, height=28, name=name,
                     enabled=bool(enabled), **opts)


def row(height=30):
    return ui.HStack(height=height, spacing=5)


def checked(title, model):
    with ui.HStack(width=0, height=28, spacing=3):
        ui.CheckBox(model=model, width=20)
        ui.Label(title, width=0, height=26)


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
        self.options = {}
        if settings.is_file():
            try:
                saved = json.loads(settings.read_text(encoding="utf-8"))
                self.options = {k: v for k, v in saved.items() if k in ("recent", "restore", "start", "approved")}
            except (ValueError, AttributeError, OSError):
                pass
        self.restore = ui.SimpleBoolModel(self.options.get("restore") is True)
        self.auto = ui.SimpleBoolModel(self.options.get("start") is True)
        self.models = {}
        self.tab = self.page = 0
        self.scope = ROOT_NODE
        self.expanded = {ROOT_NODE}
        self.descend = False
        self.filters = ["", "", "", "매핑 완료"]
        self.query = [""] * 4
        self.focus = self.draft = self.frozen = None
        self.notice = "서버 주소를 입력하거나 프로젝트를 여세요."
        self.error = self.closed = self.small = False
        self.manual = self.extra = self.stats = False
        self.task = self.picker = self.dialog = self.window = self.frame = None
        self.changed = True
        self.version = self.drawn = self.layout_id = None
        self.cells = {}
        self.font_checked = False
        self.draw_times = {}
        self.list_scroll = None
        self.scroll_restore = None
        self.result_tool = None

    def latest(self):
        return self.b.latest()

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

    def show(self):
        if self.window is None:
            self.window = ui.Window(TITLE, width=1140, height=680, visible=True)
            self.window.frame.set_build_fn(self.build)
        else:
            self.window.visible = True
            self.window.focus()
        self.changed = True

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

    def action(self, name, fn, width=100, enabled=True, style=""):
        return button(name, lambda: self.invoke(fn), width, enabled, style)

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

    def pick(self, title, callback, save="", guard=True):
        from omni.kit.window.filepicker import FilePickerDialog
        def close(*args):
            if self.picker:
                self.picker.hide()
                self.picker = None
        def accept(filename, dirname):
            close()
            try:
                file = local_path(filename, dirname)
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

    def update_options(self, recent=None):
        if recent is not None:
            self.options["recent"] = str(recent)
            if self.options.get("approved") != self.fingerprint():
                self.auto.set_value(False)
                self.options.pop("approved", None)
        if self.auto.as_bool and (not self.restore.as_bool or not self.options.get("recent")):
            raise ValueError("프로젝트를 저장한 후 ‘최근 프로젝트 열기’를 함께 선택하세요.")
        self.options["restore"] = self.restore.as_bool
        self.options["start"] = self.auto.as_bool and self.restore.as_bool
        if self.options["start"]:
            self.options["approved"] = self.fingerprint()
        else:
            self.options.pop("approved", None)
        self.settings.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.settings.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.options, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.settings)
        self.info("시작 설정을 저장했습니다.")

    def fingerprint(self):
        return hashlib.sha256(Path(self.options["recent"]).read_bytes()).hexdigest()

    async def boot(self):
        if self.restore.as_bool and self.options.get("recent"):
            auto_requested = self.auto.as_bool
            self.load(Path(self.options["recent"]))
            if auto_requested and not self.auto.as_bool:
                self.info("프로젝트가 변경되어 자동 연결을 보류했습니다. 설정을 확인하세요.", True)
            if self.auto.as_bool:
                if self.b.mode == "None" and self.b.auth == "Anonymous":
                    await self.connect(auto=True)
                else:
                    self.info("보안 및 인증 정보를 입력한 후 연결하세요.")

    def configure(self):
        if self.result_tool:
            self.result_tool.stop()
        self.focus = self.frozen = self.draft = None
        self.scope, self.descend, self.expanded = ROOT_NODE, False, {ROOT_NODE}
        self.page = self.tab = 0
        self.query = [""] * 4
        self.draw_times.clear()
        self.filters = ["", "", "", "매핑 완료"]
        self.models.clear()
        self.set("endpoint", self.b.endpoint)
        self.extra = self.manual = self.stats = False

    def load(self, path):
        self.b.load(path)
        self.configure()
        self.update_options(path)
        self.info(f"{path.name} · 태그 {len(self.b.records)}개. 연결하면 서버의 태그와 대조합니다.")

    def reset(self):
        self.b.reset()
        self.configure()
        self.info("새 프로젝트입니다. 서버 주소를 입력하세요.")

    def dirty(self):
        return self.b.dirty or self.has_draft() or bool(
            self.b.endpoint and self.value("endpoint") != self.b.endpoint)

    def leave(self, fn):
        if self.dirty():
            self.confirm("프로젝트 변경", "저장하지 않은 변경 사항을 버리고 계속하시겠습니까?\n취소하면 현재 프로젝트에서 저장할 수 있습니다.",
                         fn, "변경 사항 버리기")
        else:
            fn()

    def save(self, path):
        if self.has_draft():
            raise ValueError("입력 중인 매핑을 적용하거나 취소하세요.")
        if self.value("endpoint") != self.b.endpoint:
            raise ValueError("변경한 서버에 연결한 후 저장하세요.")
        self.b.save(path)
        self.update_options(path)
        self.info(f"{path.name}에 프로젝트를 저장했습니다." + (" 자동 연결은 시작 설정에서 다시 켜세요." if self.restore.as_bool and not self.auto.as_bool else ""))

    async def connect(self, auto=False):
        b = self.b
        entered = self.value("endpoint")
        if b.endpoint and b.endpoint != entered and (b.project_path or b.records or b.rules):
            new_endpoint = validate_endpoint(entered)
            if new_endpoint != b.endpoint:
                def new_project():
                    self.reset()
                    self.set("endpoint", new_endpoint)
                    self.info("새 서버에 연결하고 태그를 수신한 뒤 ‘매핑 관리’에서 이전 JSON을 가져오세요.")
                self.confirm("서버 주소 변경", f"프로젝트    {b.endpoint}\n입력한 주소    {new_endpoint}\n"
                             "새 프로젝트로 전환하면 저장하지 않은 변경 사항이 사라집니다.\n"
                             "새 서버에서 수신한 뒤 기존 프로젝트나 매핑 JSON을 대조할 수 있습니다.",
                             new_project, "새 프로젝트로 전환", height=224)
                return
        options = {"mode": b.mode}
        if b.mode != "None":
            for key in ("certificate", "private_key", "server_certificate", "application_uri"):
                options[key] = self.value(key)
            options["key_password"] = self.model("key_password").as_string
        if b.auth != "Anonymous":
            options.update(username=self.value("username"), password=self.model("password").as_string)
        check = await b.connect(self.value("endpoint"), options, b.auth)
        self.set("endpoint", b.endpoint)
        self.tab, self.page, self.scope = 1, 0, ROOT_NODE
        self.descend = False
        self.info("설비를 선택한 뒤 하위 태그를 조회하세요.")
        if check:
            self.review_selection(check, auto)

    def review_selection(self, check, auto=False):
        count, missing, changed, failed = check
        def apply():
            self.b.approve()
            self.scope = "chosen"
            self.page = 0
            self.info(f"{count}개를 수신 목록에 추가했습니다.")
        if auto and count and not any(check[1:]) and len(self.b.records) == count:
            apply()
            self.start()
            return
        message = (f"일치 {count}개   ·   미조회 {len(missing)}개   ·   변경 {len(changed)}개   ·   조회 실패 {len(failed)}개\n"
                   + ("확인할 태그  " + ", ".join((missing + changed)[:6]) if missing or changed
                      else "주소와 경로가 일치하는 태그만 수신 목록에 추가합니다."))
        if not count:
            self.info(message, True)
        else:
            self.confirm("수신할 태그 목록 확인", message, apply, "목록에 추가")

    async def disconnect(self):
        if self.result_tool:
            self.result_tool.stop()
        await self.b.disconnect()
        self.tab = self.page = 0
        self.focus = self.frozen = self.draft = None
        self.set("password")
        self.set("key_password")
        self.manual = self.extra = self.stats = False
        self.draw_times.clear()
        self.info("연결을 해제했습니다. 태그 목록과 매핑은 유지됩니다.")

    def start(self):
        self.b.start()
        self.manual = self.extra = self.stats = False
        self.tab, self.page = (3 if self.b.rules else 2), 0
        self.filters[3] = "매핑 완료"
        self.info("변환 결과에서 값과 단위를 확인하세요." if self.b.rules else "태그를 선택하거나 매핑 Excel을 불러오세요.")

    def stop(self):
        if self.result_tool:
            self.result_tool.stop()
        if self.has_draft():
            self.tab = 2
            self.frozen = self.b.rx.frame or self.drawn
            self.info("수신 중지 · 마지막 수신값입니다. 편집 중인 매핑을 적용하거나 취소하세요.")
        else:
            self.focus = self.draft = None
            self.manual = self.extra = False
            self.tab = 1
            self.info("수신을 중지했습니다.")
        self.b.stop()

    def switch(self, i):
        if self.tab == 2 and i != 2 and self.has_draft():
            raise ValueError("작성 중인 매핑을 적용하거나 입력을 취소하세요.")
        self.tab, self.page, self.extra, self.stats = i, 0, False, False
        self.info()

    def filter(self, name):
        self.filters[self.tab] = name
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
        meta = (rx.state, rx.connections, b.active, busy, self.small, self.tab)
        if self.changed or meta != self.version:
            self.version, self.changed = meta, False
            self.window.frame.rebuild()
            return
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
        self.footer.text = (b.progress if busy and b.progress else self.notice)
        if rx.state == "Reconnecting":
            self.footer.text = b.log.failure or "서버에 다시 연결하고 있습니다."
        current = self.frozen or rx.frame
        if current and current.error:
            self.footer.text = current.error
        self.banner.text = reception_banner(b)
        if self.tab and self.list_area:
            s = self.value("search" + str(self.tab))
            if self.query[self.tab] != s:
                self.page = 0
                self.query[self.tab] = s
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

    def build(self):
        if self.closed:
            return
        b, rx = self.b, self.b.rx
        busy = bool(self.task and not self.task.done())
        self.list_area = self.list_scroll = None
        self.cells.clear()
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
                path = b.project_path.name if b.project_path else "새 프로젝트"
                text(path + ("   ·   변경됨" if self.dirty() else ""), tooltip=b.project_path or path)
                if self.result_tool:
                    self.result_tool.build_header()
                self.banner = text(reception_banner(b), 200)
                if busy:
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
                self.action("프로젝트 열기", lambda: self.leave(lambda: self.pick("Open project (.json)", self.load)),
                            114, not busy and not rx.worker)
                self.action("저장" if self.small else "프로젝트 저장",
                            lambda: self.pick("Save project (.json)", self.save, ".json"), 60 if self.small else 114,
                            b.endpoint and not busy)
            ui.Line(height=1)
            with ui.ZStack(enabled=not busy):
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
        idle = not b.rx.worker
        with ui.ScrollingFrame(), ui.VStack(height=0, spacing=8):
            with row():
                text("서버 주소", 85)
                self.field("endpoint", enabled=idle)
                if idle:
                    self.action("연결", self.connect, 88, True, "primary")
                    self.action("새 프로젝트", lambda: self.leave(self.reset), 104)
                else:
                    self.action("연결 해제", self.disconnect)
            text("opc.tcp://서버주소:포트    서버에서 지정한 경로가 있으면 포트 뒤에 입력하세요.", name="muted")
            ui.Line(height=1)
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
                            self.action("찾아보기", lambda k=key: self.pick("Select certificate or key", lambda p: self.set(k, str(p))), 85, idle)
            ui.Line(height=1)
            with row():
                self.action("구독 정보 닫기" if self.stats else "구독 정보", lambda: self.toggle("stats"), 130)
                self.action("진단 기록 저장", lambda: self.pick("Save diagnostics", b.diagnostics, ".txt"), 129)
                ui.Spacer()
            if self.stats:
                self.subs = b.rx.subscription_info
                for i, title in enumerate(("샘플링 주기", "발행 주기", "큐 크기")):
                    with row():
                        text(title, 132)
                        text("요청   " + ("200 ms", "250 ms", "1")[i], 155)
                        text("서버 적용   " + (self.subs.summary()[i] if self.subs else "—"))
                self.action("태그별 적용값", self.subscription_table, 137, self.subs)
            ui.Line(height=1)
            text("Kit 시작 시", name="muted")
            with row():
                checked("최근 프로젝트 열기", self.restore)
                checked("일치하는 경우 자동 연결 및 수신", self.auto)
                self.action("시작 설정 저장", self.update_options, 133)
            text(self.options.get("recent", "프로젝트를 열거나 저장하면 최근 경로가 기록됩니다."), name="muted")
            if self.options.get("recent"):
                self.action("최근 프로젝트 열기", lambda: self.leave(lambda: self.load(Path(self.options["recent"]))), 160, idle)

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
                self.action("하위 태그 조회", lambda: self.scan(self.scope, True), 123, not b.active and self.scope not in ("chosen","all"))
                self.action("새로고침", lambda: self.scan(self.scope, True, True), 86, not b.active and self.scope not in ("chosen","all"))
                self.action("직접 등록", lambda: self.toggle("manual"), 93, not b.active)
                self.action("목록 관리", lambda: self.toggle("extra"), 93)
                ui.Spacer()
                text(f"수신 선택 {len(b.chosen)}개", 124)
            if self.extra:
                with row():
                    self.action("목록 저장", self.save_selection, 100, b.chosen)
                    self.action("목록 불러오기", lambda: self.pick("Load selection (.json)", self.import_selection), 125, not b.active)
                    self.action("조회 목록 Excel", self.export_catalog, 135)
                    self.action("프로젝트 다시 대조", self.recheck, 156, b.records and not b.active)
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
        elif self.tab == 2:
            with row():
                self.action("매핑 Excel 만들기", self.write_excel, 148, not self.frozen)
                self.action("매핑 Excel 불러오기", lambda: self.pick("Import mapping (.xlsx)", self.import_excel), 156, not self.frozen)
                self.action("매핑 비교", lambda: self.pick("Compare project or mapping", self.compare), 96)
                self.action("매핑 관리", lambda: self.toggle("extra"), 97)
                ui.Spacer()
            if self.extra:
                with row():
                    self.action("JSON 가져오기", lambda: self.pick("Import mapping (.json)", self.import_json), 133, not self.frozen)
                    self.action("JSON 내보내기", lambda: self.pick("Export mapping (.json)", b.export_rules, ".json"), 136)
                    self.action("실행 취소", self.undo, 96, b.undo_stack and not self.frozen)
                    self.action("다시 실행", lambda: self.undo(True), 96, b.redo_stack and not self.frozen)
        with row():
            text("검색", 44)
            self.field("search" + str(self.tab))
            self.action("초기화", lambda: self.filter(""), 76)
            if self.tab == 3:
                self.action("변환 결과 내보내기 (Excel)", self.results, 213, not self.frozen)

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
            info = f"이 경로의 태그 {count}개 · 하위 경로 {len(catalog.groups[key])}개"
            if not self.b.active:
                info += "    하위 설비의 태그까지 보려면 ‘하위 태그 조회’를 누르세요."
        self.info(info +
                  (f" · 조회 실패 {bad}개" if bad else "") + (" · 조회 한도 도달" if catalog.truncated else ""),
                  bool(bad or catalog.truncated))

    async def add_tag(self):
        await self.b.add(*(self.value(k) for k in ("uri", "node", "alias", "manual_unit")))
        self.scope_only("chosen")
        for k in ("uri", "node", "alias", "manual_unit"):
            self.set(k)
        self.info("수신 목록에 추가했습니다.")

    def save_selection(self):
        b = self.b
        tags = [t for t in b.rx.tags if t["identifier"] in b.chosen]
        self.pick("Save selection", lambda p: tag_files.save_selection(p, b.endpoint, tags, b.overrides), ".json", False)

    async def import_selection(self, path):
        self.review_selection(await self.b.review(tag_files.load_selection(path, self.b.endpoint)))

    async def recheck(self):
        self.review_selection(await self.b.review(self.b.records))

    def export_catalog(self):
        rows = self.visible_tags()
        self.pick("Export tag list", lambda p: tag_files.export_catalog(p, self.b.endpoint, rows), ".xlsx", False)

    @staticmethod
    def status_key(frame):
        return tuple((k, m.status) for k, m in by_key(frame).items())

    def table(self):
        self.cells.clear()
        self.drawn = frame = self.frozen or self.b.rx.frame
        self.detail = self.timing = None
        self.layout_id = self.status_key(frame) if frame and frame.snapshot else None
        if self.tab == 1:
            with ui.HStack(spacing=6):
                self.tree()
                with ui.VStack(spacing=4):
                    tags = self.visible_tags()
                    keys = {t["identifier"] for t in tags}
                    def pick(on):
                        self.b.choose(keys, on)
                    with row():
                        scope = "검색 결과" if self.query[1] else "현재 목록"
                        suffix = " (모든 페이지)" if len(tags) > PAGE else ""
                        text(f"{scope} {len(tags):,}개" + ("에 적용" if not self.b.active else "") + suffix)
                        self.action("전체 선택", lambda: pick(True), 90, keys and not self.b.active)
                        self.action("전체 선택 해제", lambda: pick(False), 121, keys and not self.b.active)
                    items = self.page_items(tags)
                    with row():
                        text("선택", 46)
                        for h in self.headings():
                            text(h, name="muted")
                    self.list_scroll = ui.ScrollingFrame()
                    with self.list_scroll, ui.VStack(height=0, spacing=2):
                        for t in items:
                            k = t["identifier"]
                            full = (self.b.endpoint, t["namespace_uri"], t["node_id"])
                            with row(26):
                                check = ui.SimpleBoolModel(k in self.b.chosen)
                                ui.CheckBox(model=check, width=46, enabled=not self.b.active)
                                check.add_value_changed_fn(lambda model, key=k: self.set_checked(key, model.as_bool))
                                self.cells[full] = [text("", tooltip=t.get("path_text", "") + "\n" + t["namespace_uri"]
                                                         + "   " + t["node_id"]) for _ in self.headings()]
                    if not items:
                        text("검색 결과가 없습니다." if self.query[1] else "설비를 선택하고 하위 태그를 조회하세요.")
            self.refresh(frame)
            return
        if not frame or not frame.snapshot:
            text("변환 대기 중" if self.b.active else "수신을 시작하세요.")
            return
        with ui.VStack(spacing=4):
            result, counts, hidden = search_rows(frame, self.query[self.tab], self.filters[self.tab])
            data = by_key(frame)
            if self.tab == 3:
                result.sort(key=lambda k: (natural_key(data[k].target), natural_key(data[k].quantity)))
            else:
                result.sort(key=lambda k: natural_key(frame.snapshot.tags[k].path_text))
            with row():
                for s in STATES:
                    name = s if s != STATES[0] else ""
                    n = counts[s] if name else len(data)
                    self.action(f"{name or '전체'} {n}", lambda v=name: self.filter(v),
                                ui.Fraction(1), True, "current" if self.filters[self.tab] == name else "")
            if self.query[self.tab] or hidden:
                with row():
                    text(f"검색 결과 {len(result)}개" if self.query[self.tab] else f"표시 {len(result)}개")
                    if hidden:
                        self.action(f"필터로 숨긴 {hidden}개도 보기", self.unfilter, 230)
            def width(column):
                return ui.Fraction(1.75 if column == "서버 경로" else 1)
            with row():
                for title in self.headings():
                    text(title, width(title), name="muted")
            items = self.page_items(result)
            self.list_scroll = ui.ScrollingFrame()
            with self.list_scroll, ui.VStack(height=0, spacing=2):
                for k in items:
                    s = frame.snapshot.tags[k]
                    with row(28):
                        first = (s.browse_name or s.display_name) if self.tab == 2 else (data[k].target or "—")
                        self.action(first, lambda key=k: self.select_row(key), ui.Fraction(1), True,
                                    "current" if self.focus == k else "")
                        self.cells[k] = [text("", width(title), tooltip=s.path_text + "\n" + k[1] + "   " + k[2])
                                         for title in self.headings()[1:]]
                if not items:
                    text("해당하는 태그가 없습니다. 전체 목록에서 매핑 상태를 확인하세요.")
            if self.tab == 2 and self.focus and self.focus in data and self.draft is not None:
                self.edit_fields()
            if self.tab == 3 and self.result_tool:
                self.result_tool.build_result(data.get(self.focus) if self.focus in items else None)
            if self.focus and (self.focus in items or (self.tab == 2 and self.focus in data)):
                self.detail = text("")
                self.timing = text("", name="muted")
            else:
                if self.tab == 2:
                    text("원본 태그를 선택하고 측정 대상과 항목을 입력하세요.", name="muted")
                elif not self.result_tool:
                    text("측정 대상을 선택하면 원본 태그와 수신 시각이 표시됩니다.", name="muted")
        self.refresh(frame)

    def unfilter(self):
        self.filters[self.tab] = ""
        self.page = 0

    def set_checked(self, key, on):
        try:
            self.b.choose([key], on)
            if self.list_scroll and self.scope != "chosen":
                self.scroll_restore = self.list_scroll.scroll_y
            self.changed = True
        except ValueError as exc:
            self.info(exc, True)

    def page_items(self, rows):
        last = max(0, (len(rows) - 1) // PAGE)
        self.page = min(last, max(self.page, 0))
        start = self.page * PAGE
        if last:
            def turn(n):
                self.page += n
            with row():
                text(f"{start + 1}–{min(start + PAGE, len(rows))} / {len(rows)}개")
                self.action("이전", lambda: turn(-1), 64, self.page)
                self.action("다음", lambda: turn(1), 64, self.page < last)
        return rows[start:start + PAGE]

    def headings(self):
        if self.tab == 1:
            return ("태그", "서버 경로", "NodeId", "수신값", "단위", "품질") + (() if self.small else ("시각 (KST)",))
        if self.tab == 2:
            return ("원본 태그", "서버 경로", "매핑 상태", "측정 대상", "측정 항목", "출력 단위") + (
                () if self.small else ("NodeId", "원본값", "원본 단위"))
        return ("측정 대상", "측정 항목", "값", "단위", "상태") + (
            () if self.small else ("시각 (KST)", "원본 태그", "서버 경로"))

    def refresh(self, frame):
        self.drawn = frame
        rows = by_key(frame)
        tags = self.b.tags if self.tab == 1 else {}
        now = time.perf_counter()
        for key, cells in self.cells.items():
            m = rows.get(key)
            sample = frame.snapshot.tags[key] if m else None
            stamp = korea_time(m.received_at)[11:23] if m else ""
            if self.tab == 1:
                t = tags.get(address_key(key[1], key[2]))
                if not t:
                    continue
                alias = self.b.overrides.get(t["identifier"], {}).get("metric")
                values = (alias or t.get("browse_name") or t["metric"], path_label(t, query=self.query[1]),
                          key[2], number(sample.value) if sample else "", sample.unit if sample else t.get("unit", ""),
                          (sample.quality if sample.state == "Current" else label(sample.state)) if sample else "", stamp)
            elif not m:
                continue
            elif self.tab == 2:
                rule = frame.rules.get(key)
                values = (parent_label(sample, self.query[self.tab]), category(m), m.target, m.quantity, m.unit, key[2],
                          number(sample.value), sample.unit or (rule.input_unit if rule else ""))
            else:
                values = (m.quantity, number(m.value), m.unit, label(m.status), stamp,
                          sample.browse_name or sample.display_name, parent_label(sample, self.query[self.tab]))
                t = frame.timings.get(key)
                if t and self.draw_times.get(key, (None,))[0] is not t:
                    self.draw_times[key] = (t, t.from_send(now))
            for cell, v in zip(cells, values):
                if cell.text != str(v):
                    cell.text = str(v)
        if self.tab in (2, 3) and self.detail and self.focus in rows:
            key = self.focus
            s = frame.snapshot.tags[key]
            stamp = korea_time(rows[key].received_at)[11:23]
            self.detail.text = (f"수신 {stamp or '—'} KST    {s.path_text or s.display_name}   ·   {key[2]}   ·   "
                                f"{number(s.value)} {s.unit}   ·   {s.quality}")
            self.detail.tooltip = self.detail.text + "\n" + key[1] + "   " + korea_time(s.received_at)
            timing = frame.timings.get(key)
            if self.frozen:
                self.timing.text = "수신 중지 · 마지막 수신값"
            elif timing:
                def fmt(v):
                    return f"{v:.1f} ms" if v is not None else "—"
                self.timing.text = (f"송신 > 수신 {fmt(timing.from_send(timing.accepted))}    "
                                    f"수신 > 변환 {fmt(timing.process_ms)}    송신 > 변환 {fmt(timing.from_send(timing.converted))}")
                if self.tab == 3:
                    self.timing.text += "    송신 > 표 갱신 " + fmt(self.draw_times.get(key, (None, None))[1])
            else:
                self.timing.text = label(rows[key].status)

    fields = ("target", "quantity", "input_unit", "unit", "description")

    def values(self):
        return tuple(self.value(k) for k in self.fields) + (self.unitless.as_bool,)

    def has_draft(self):
        return self.draft is not None and self.values() != self.draft

    def select_row(self, key, discard=False):
        if self.has_draft() and not discard:
            self.confirm("매핑 편집", "적용하지 않은 입력을 버리고 다른 태그를 선택하시겠습니까?",
                         lambda: self.select_row(key, True), "입력 버리기")
            return
        if self.list_scroll:
            self.scroll_restore = self.list_scroll.scroll_y
        self.focus = key
        self.draft = None
        if self.tab != 2:
            return
        f = self.frozen or self.b.frame()
        r = self.b.rules.get(key)
        sample = f.snapshot.tags[key]
        for k in self.fields:
            self.set(k, sample.unit if k == "input_unit" and sample.unit else getattr(r, k, ""))
        self.unitless = ui.SimpleBoolModel(bool(r and r.unitless))
        self.draft = self.values()

    def edit_fields(self):
        with row():
            for k, title in zip(self.fields, ("측정 대상", "측정 항목", "원본 단위", "출력 단위")):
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

    def edit(self, kind):
        s = (self.frozen or self.b.frame()).snapshot.tags[self.focus]
        target, quantity, source, unit, desc, unitless = self.values()
        rule = None
        if kind == "map":
            rule = mapping.make_rule(s, target, quantity, unit, desc, unitless=unitless, input_unit=source)
        elif kind == "exclude":
            rule = mapping.make_exclusion(s, desc)
        self.b.set_rule(self.focus, rule)
        self.info("매핑 설정을 변경했습니다.")
        self.end_edit()

    def end_edit(self):
        self.focus = self.draft = None
        if self.frozen:
            self.tab = 1
            self.frozen = None
        self.changed = True

    def guard_draft(self):
        if self.has_draft():
            raise ValueError("먼저 편집하던 태그에 매핑을 적용하거나 입력을 취소하세요.")

    def undo(self, redo=False):
        self.guard_draft()
        self.end_edit()
        self.b.history(redo)
        self.info("매핑 변경을 다시 적용했습니다." if redo else "마지막 매핑 변경을 취소했습니다.")

    def write_excel(self):
        self.guard_draft()
        f = self.b.frame()
        async def write(path):
            await asyncio.to_thread(workbook.template, path, f.snapshot, f.rules)
            self.info(f"{path.name}에 매핑 양식을 저장했습니다.")
        self.pick("Save mapping (.xlsx)", write, ".xlsx", False)

    def results(self):
        f = self.b.frame()
        async def write(path):
            await asyncio.to_thread(workbook.export_results, path, f.snapshot, f.rules, by_key(f))
            self.info(f"{path.name}에 변환 결과 {len(f.measurements)}개를 저장했습니다.")
        self.pick("Save results (.xlsx)", write, ".xlsx", False)

    def inspect_rows(self, lines):
        with ui.ScrollingFrame(height=344), ui.VStack(height=0, spacing=2):
            for line in lines:
                text(line)

    def compare(self, path):
        try:
            rules = mapping.read_rules(path)[1]
        except ValueError:
            rules = project.load_project(path).rules
        current = {k: r for k, r in self.b.rules.items() if k in self.b.frame().snapshot.tags}
        diffs = output_changes(rules, current)
        def lines():
            self.inspect_rows([f"{kind}     {describe(old)}   >   {describe(new)}" for kind, old, new in diffs])
        self.confirm("매핑 비교", f"{path.name} > 현재 수신 목록의 매핑\n{summary(diffs)}", None, "닫기", build=lines)

    async def import_excel(self, path):
        self.guard_draft()
        f = self.b.frame()
        report = await asyncio.to_thread(workbook.inspect_template, path, f.snapshot, f.rules)
        self.review_import(path, report.entries, len(report.missing), len(report.changed), report.skipped,
                           report.source)

    def import_json(self, path):
        self.guard_draft()
        try:
            endpoint, rules = mapping.read_rules(path)
        except ValueError as original_error:
            try:
                data = project.load_project(path)
            except ValueError:
                raise original_error
            endpoint, rules = data.endpoint, data.rules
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
                    with row(26):
                        choices[k].add_value_changed_fn(lambda model, key=k: toggle(key, model.as_bool))
                        ui.CheckBox(model=choices[k], width=25)
                        text(kinds[k], 48, "muted" if kinds[k] == "동일" else "")
                        route = tags[k].path_text
                        short = route.split("\n")[0].removeprefix("Objects › ") if route else tags[k].display_name
                        text(f"{short}  {k[2]}", 244, tooltip=f"{route}\n{k[1]}   {k[2]}")
                        text("제외" if k in prior and prior[k].excluded else describe(prior.get(k)))
                        text(">", 20)
                        text("제외" if rule.excluded else describe(rule))
            return bind

        hint = ("서버 주소가 다릅니다. 같은 설비인지 확인한 뒤 행을 직접 선택하세요." if other else
                "신규·변경 행만 체크했습니다. 선택하지 않은 행은 기존 설정이 유지됩니다.")
        message = f"{path.name}     미조회 {missing}개    원본 변경 {changed}개    미입력 {skipped}개"
        self.confirm("매핑 확인", note + message + "\n" + hint, apply, "선택 적용", build=rows)

    async def shutdown(self):
        self.closed = True
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        await self.b.shutdown()

    def dispose(self):
        self.closed = True
        if self.result_tool:
            self.result_tool.stop()
        if self.picker:
            self.picker.hide()
            self.picker = None
        self.hide_dialog()
        if self.window:
            self.window.destroy()
            self.window = None
        self.cells.clear()
        self.models.clear()
