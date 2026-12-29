"""Optional Kit viewport test. Enabling the extension alone draws nothing."""
import asyncio
import time

import omni.ext
import omni.ui as ui
from omni.kit.viewport.utility import get_active_viewport_window
import hd_opcua_bridge as bridge
from hd_opcua_bridge.panel import button, label, row, text
from .snippet import kit_example
from hd_opcua_bridge import get_latest_measurements, get_reception_state
from hd_opcua_bridge.core.display_format import korea_time


def readings(rows):
    values = {}
    for m in rows:
        if not m.target or not m.quantity:
            continue
        key = m.target, m.quantity
        stamp = korea_time(m.received_at)[11:23]
        if key in values:
            values[key] = ("태그 중복", "")
        elif m.value is None or m.status != "Live":
            values[key] = (m.status, stamp)
        else:
            value = f"{m.value:.8g}" if isinstance(m.value, float) else str(m.value)
            values[key] = (f"{value} {m.unit}".strip(), stamp)
    return values


class Example(omni.ext.IExt):
    def on_startup(self, ext_id):
        self.name = ext_id
        self.frame = self.viewport = self.task = None
        self.labels = {}
        self.fields = ()
        self.panel = bridge._owner
        self.dialog = None
        self.panel.result_tool = self
        self.panel.changed = True

    def build_header(self):
        if self.fields:
            self.panel.action(f"테스트 종료 ({len(self.fields)})", self.finish, 145)

    def finish(self):
        self.stop()
        self.panel.info("뷰포트 테스트를 종료했습니다.")

    def toggle_field(self, key):
        if key in self.fields:
            self.remove(key)
            if not self.fields:
                self.finish()
            else:
                self.panel.info(f"뷰포트에 {len(self.fields)}개 항목을 표시합니다.")
            return
        if not any((m.target, m.quantity) == key and m.status == "Live" for m in get_latest_measurements()):
            raise ValueError("선택한 항목의 매핑과 수신 상태를 다시 확인하세요.")
        self.add(key)
        self.panel.info("뷰포트에 표시 중입니다. 다른 행을 선택해 최대 5개까지 추가할 수 있습니다.")

    def build_result(self, m):
        valid = bool(m and m.target and m.quantity)
        key = (m.target, m.quantity) if valid else None
        fields = self.fields
        pinned = key in fields
        title = "표시 해제" if pinned else ("테스트에 추가" if fields else "뷰포트 테스트")
        with row():
            note = "측정 대상을 선택하면 뷰포트에서 값을 확인할 수 있습니다."
            if key:
                note = f"{key[0]}   /   {key[1]}"
                if not pinned and m.status != "Live":
                    note += "    ·    " + label(m.status)
                elif not pinned and len(fields) >= 5:
                    note += "    ·    최대 5개"
            elif m:
                note = "태그 매핑에서 측정 대상과 항목을 먼저 지정하세요."
            text(note, name="" if valid else "muted")
            self.panel.action(title, lambda: self.toggle_field(key), 134,
                        pinned or (valid and m.status == "Live" and len(fields) < 5), "primary" if not pinned else "")
            self.panel.action("Kit 연동 예제", lambda: self.tutorial(key), 125, valid or fields)

    def tutorial(self, key):
        fields = self.fields
        if key and key not in fields:
            fields = (key,)
        if not fields:
            raise ValueError("변환 결과에서 측정 대상을 선택하세요.")
        code = kit_example(fields)
        title = "   /   ".join(fields[0])
        if len(fields) > 1:
            title += f" 외 {len(fields) - 1}개"

        def build():
            def copy():
                try:
                    import omni.kit.clipboard
                    omni.kit.clipboard.copy(code)
                    feedback.text = "전체 코드를 복사했습니다."
                except Exception:
                    feedback.text = "omni.kit.clipboard 확장을 켜세요."
            with row():
                text(title)
                feedback = text("", 245, "muted")
                button("코드 복사", copy, 110, name="primary")
            with ui.ScrollingFrame(height=356, style={"background_color": 0xff252220}), ui.VStack(height=0):
                for i, line in enumerate(code.splitlines(), 1):
                    stripped = line.lstrip()
                    indent = len(line) - len(stripped)
                    color = 0xffebe6df
                    if stripped.startswith("#"):
                        color = 0xffa5d1a6
                    elif stripped.startswith(("import ", "from ", "def ", "async def ")):
                        color = 0xffefc887
                    elif "get_latest_measurements()" in stripped or "key = (m.target" in stripped:
                        color = 0xff9fe0f2
                    with ui.HStack(height=19):
                        ui.Label(str(i), width=34, height=19, alignment=ui.Alignment.RIGHT_CENTER,
                                 style={"font_size": 14, "color": 0xff90847b})
                        ui.Spacer(width=15 + indent * 7)
                        ui.Label(stripped, height=19, style={"font_size": 16, "color": color})
            text('그래픽 확장의 extension.toml 파일에는 [dependencies] 아래에 "hd.opcua.bridge" = {} 를 추가하세요.',
                 name="muted")
        self.panel.confirm("Kit 연동 예제",
                     '1. 코드 복사를 누른 뒤 Kit의 Script Editor에 붙여 넣고 실행하세요.\n'
                     '2. Bridge Readings 창에서 아래 항목의 값과 단위가 1초마다 갱신됩니다. 창을 닫으면 예제가 종료됩니다.\n'
                     '3. 기존 화면에서는 (측정 대상, 측정 항목)을 해당 라벨에 연결하세요. 전체 목록은 매초 한 번만 읽습니다.',
                     None, "닫기", build=build, height=610)
        self.dialog = self.panel.dialog

    def add(self, key):
        if key in self.fields:
            return
        if len(self.fields) >= 5:
            raise ValueError("표시할 항목은 최대 5개입니다.")
        if get_active_viewport_window() is None:
            raise ValueError("먼저 Window 메뉴에서 Viewport를 여세요.")
        self.fields += (key,)
        if self.task is None:
            self.task = asyncio.ensure_future(self.update())

    def remove(self, key):
        self.fields = tuple(k for k in self.fields if k != key)
        if not self.fields:
            self.stop()

    def detach(self):
        if self.frame is not None:
            self.frame.clear()
        self.frame = self.viewport = None
        self.labels.clear()

    def stop(self):
        self.fields = ()
        if self.task is not None:
            self.task.cancel()
            self.task = None
        self.detach()

    def draw(self, viewport):
        self.detach()
        if viewport is None:
            return
        self.viewport = viewport
        self.frame = viewport.get_frame(self.name)
        with self.frame, ui.VStack(height=0, width=410, opaque_for_mouse_events=False):
            ui.Spacer(height=48)
            with ui.ZStack(height=41 + len(self.fields) * 28, opaque_for_mouse_events=False):
                ui.Rectangle(style={"background_color": 0xee282521, "border_radius": 5})
                with ui.VStack(spacing=2):
                    with ui.HStack(height=28):
                        ui.Spacer(width=10)
                        ui.Label("Bridge   /   뷰포트 테스트", style={"color": 0xffd5dac0})
                        ui.Label("수신 시각 (KST)", width=106, style={"color": 0xffd5dac0})
                        ui.Button("X", width=24, height=23, tooltip="테스트 종료",
                                  clicked_fn=lambda: asyncio.get_event_loop().call_soon(self.finish))
                        ui.Spacer(width=6)
                    for key in self.fields:
                        with ui.HStack(height=26, spacing=4):
                            ui.Spacer(width=6)
                            name = "  /  ".join(key)
                            ui.Label(name, elided_text=True, tooltip=name)
                            value = ui.Label("", width=115, elided_text=True)
                            stamp = ui.Label("", width=106, style={"color": 0xffcdbfaa})
                            self.labels[key] = value, stamp
                            ui.Spacer(width=4)

    async def update(self):
        previous = fields = None
        next_read = 0.0
        values = {}
        while self.fields:
            current = get_active_viewport_window()
            changed = current is not self.viewport or fields != self.fields
            if changed:
                self.draw(current)
                fields = self.fields
                next_read = 0.0
            state = get_reception_state()
            if state == "Stopped":
                self.detach()
                self.fields = ()
                self.task = None
                return
            if state != previous:
                values = {}
                next_read = 0.0
                previous = state
                changed = True
            now = time.monotonic()
            if state == "Live" and now >= next_read:
                values = readings(get_latest_measurements())
                next_read = now + 1
                changed = True
            if changed:
                fallback = {"Reconnecting": "재연결 중", "Disconnected": "연결 끊김",
                            "Connecting": "연결 중", "Live": "매핑 없음"}.get(state, "수신 대기")
                for key, (value, stamp) in self.labels.items():
                    reading, received = values.get(key, (fallback, ""))
                    value.text = reading
                    value.tooltip = reading
                    stamp.text = received or "—"
            await asyncio.sleep(.1)

    def on_shutdown(self):
        self.stop()
        if self.panel.result_tool is self:
            self.panel.result_tool = None
            if self.dialog is not None and self.dialog is self.panel.dialog:
                self.panel.hide_dialog()
            self.panel.info()
        self.dialog = None
        self.panel = None
