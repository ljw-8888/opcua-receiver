"""Windows OPC UA receiver and live mapping editor."""
import asyncio
import json
import logging
import os
from statistics import median
from pathlib import Path
import sys
import time
from tempfile import TemporaryDirectory

from PySide6.QtCore import Qt, QTimer, QSettings
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QApplication, QFileDialog, QGridLayout, QGroupBox,
    QHBoxLayout, QLabel, QMessageBox, QPushButton, QStackedWidget, QTabBar,
    QVBoxLayout, QWidget)

from live_session import BridgeReceiver
import receiver_gui as rx
import gui as tr
from project import load_project, save_project


def configure(app, directory=None):
    directory = directory or Path(os.environ.get("LOCALAPPDATA", Path.home())) / "OPC UA Data Bridge"
    directory.mkdir(parents=True, exist_ok=True)
    rx.CONFIG = directory / "settings.json"
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(directory))
    rx.configure_display(app)
    app.setApplicationName("OPCUA-Data-Bridge")
    app.setApplicationDisplayName("OPC UA Data Bridge")
    app.setFont(QFont("Noto Sans CJK KR", 11))
    app.setStyleSheet(app.styleSheet() + """
        QTabWidget#browser::pane { border: none; background: #f4f7f5; }
        QTabBar#nav::tab { padding: 9px 20px; color: #40594f; background:#f4f7f5;
            border-bottom:2px solid #d4e0db; }
        QTabBar#nav::tab:selected { font-weight:bold; color:#13563e;
            border-bottom:3px solid #176349; background:#fff; }
        QTabBar#nav::tab:hover { background:#e6efeb; }
        QLabel#caption { color:#51685f; }
        QLabel#state { color:#16593e; font-weight:bold; }
        QPushButton:checked { background:#d8ecdf; }
        QGroupBox { padding:12px 8px 7px; }
        QPushButton, QComboBox, QLineEdit { min-height:23px; }
    """)


class LiveEditor(tr.Translator):
    """Reuse the editor and its exact mapping/review/export logic without a file watcher."""
    def __init__(self, receiver):
        self.receiver = receiver
        self.project_label = ""
        self.project_rules = None
        self.frame = None
        self.shown = {}
        self.originals = {}
        super().__init__()
        self.setStyleSheet(tr.STYLE)
        self.layout().setContentsMargins(0, 0, 0, 0)
        top, files = (self.layout().itemAt(i).layout() for i in (0, 1))
        top.itemAt(0).widget().hide()
        for i in range(files.columnCount()):
            item = files.itemAtPosition(0, i)
            if item:
                item.widget().hide()
        self.tabs.hide()
        self.health.setToolTip("전체 수신 태그 중 정상 품질로 값을 받은 태그 수")
        self.template_button.setToolTip("수신 태그와 현재 매핑을 Excel 양식에 채웁니다.")
        self.empty.setText("수신 태그를 선택하고 수신을 시작하세요.")
        self.live.setText("수신 대기")
        self.open_json.setText("매핑 JSON 가져오기")
        self.save_json.setToolTip("현재 매핑만 별도 JSON 파일로 내보냅니다. 프로젝트는 변경되지 않습니다.")
        self.save_json.menu().actions()[0].setText("다른 이름으로 내보내기…")
        self.timing = tr.label("", "caption")
        self.timing.setWordWrap(True)
        self.timing.hide()
        self.layout().addWidget(self.timing)
        self.controls()

    def controls(self):
        super().controls()
        self.save_json.setText("매핑 JSON 내보내기")
        names = []
        if self.project_label:
            names.append(self.project_label + (" (변경됨)" if self.rules != self.project_rules else ""))
        if self.mapping_path:
            names.append(self.mapping_path.name + (" (내보내기 전)" if self.dirty else ""))
        if not names and self.source:
            names.append("새 매핑" + (" (저장 전)" if self.dirty else ""))
        self.map_name.setText("   |   ".join(names))

    def discard(self):
        if not self.form_dirty and self.project_rules == self.rules:
            return True
        return super().discard()

    def original_tags(self):
        self.originals.update(super().original_tags())
        return self.originals

    def message(self, text, error=False):
        super().message(str(text).replace("설정을 보관하려면 ‘JSON 저장’을 누르세요.",
                                         "‘프로젝트 저장’으로 수신 목록과 매핑을 함께 저장할 수 있습니다."), error)

    def update_source(self):
        super().update_source()
        if not hasattr(self, "timing"):
            return
        self.show_timing()

    def show_timing(self):
        key = self.current
        t = self.frame.timings.get(key) if self.frame else None
        if not t:
            self.timing.hide()
            return

        def stamp(value):
            return (tr.korea_time(value)[11:23] if value else "") or "—"

        row = self.frame.snapshot.tags[key]
        server = self.frame.samples[rx.address_key(*key[1:])].get("server_timestamp")
        shown = self.shown.get(key)
        parts = [f"PC 수신 → 변환  {t.process_ms:.1f} ms"]
        if t.from_send(t.accepted) is not None:
            parts.insert(0, f"송신 → PC 수신  {t.from_send(t.accepted):.1f} ms")
            parts.append(f"송신 → 변환  {t.from_send(t.converted):.1f} ms")
            if self.mode and shown and shown[0] is t:
                parts.append(f"송신 → 결과 표  {t.from_send(shown[1]):.1f} ms")
            parts.append(f"시계 차이 보정  {t.clock.offset:+.3f}초")
        elif not t.sent:
            parts.append("서버 송신 시각 미제공")
        elif not t.clock:
            parts.append("수신 당시 시계 차이 미확인")
        else:
            parts.append("송신 지연 추정 불가")
        times = (f"KST     원본 {stamp(row.source_timestamp)}     서버 기록 {stamp(server)}"
                 f"     송신 {stamp(t.sent)}     PC 수신 {stamp(row.received_at)}"
                 f"     변환 {stamp(self.frame.converted[key])}")
        self.timing.setText(times + "\n" + "      ".join(parts))
        self.timing.setToolTip("시각은 각 장비의 기록입니다. 송신 시각에 시계 차이(PC − 서버)를 더해 지연을 추정합니다."
                               "\n지연은 해당 값을 처음 처리한 기준입니다. 매핑을 수정해도 지연이 늘어나지 않습니다."
                               "\n결과 표는 변환 결과 탭을 열어 둔 동안 표 데이터를 갱신한 시점입니다.")
        self.timing.show()

    def refresh(self, snapshot, measurements=None):
        # Edits and undo/redo take effect even if the server value stays constant.
        if measurements is None:
            self.receiver.remap(self.rules)
        super().refresh(snapshot, measurements)
        self.table.show()
        stamp = tr.korea_time(snapshot.published_at)[11:19]
        label = "변환 시각" if self.status == "Live" else tr.LIVE.get(self.status, self.status)
        self.live.setText(f"{label}   {stamp} KST")
        self.live.setToolTip(snapshot.source)

    def ask(self, title, text, ok, details=""):
        return super().ask(title, text.replace("USDA", "수신 목록"), ok, details)

    def clear_live(self, keep_mapping=True):
        keep = (self.source, self.rules, self.mapping_path, self.saved_rules, self.dirty, self.recent_path)
        self.frame = None
        self.shown.clear()
        self.timing.hide()
        if keep_mapping:
            self.original_tags()
        self.reset_file()
        if not keep_mapping:
            self.project_label = ""
            self.project_rules = None
            self.originals.clear()
        if keep_mapping:
            (self.source, self.rules, self.mapping_path, self.saved_rules, self.dirty, self.recent_path) = keep
        self.empty.setText("수신 태그를 선택하고 수신을 시작하세요.")
        self.live.setText("수신 대기")
        self.controls()


def transfer(source, target, rows):
    for i in reversed(range(source.count())):
        row, col, height, width = source.getItemPosition(i)
        if row in rows:
            widget = source.takeAt(i).widget()
            target.addWidget(widget, row, col, height, width)


class Bridge(rx.Panel):
    SERVER, TAGS, MAPPING, RESULTS, SAVE = range(5)

    def __init__(self, loop):
        super().__init__()
        self.loop = loop
        self.conversion_error = ""
        self.setWindowTitle("OPC UA Data Bridge")
        self.resize(1350, 810)
        self.project = None
        self.restore_pending = False
        self.next_draw = self.next_status = 0
        self.connection_seen = None
        self.receiver = BridgeReceiver(loop, self.diagnostics, self._wake_writer.set)
        self.editor = LiveEditor(self.receiver)
        layout = self.layout()
        layout.setSpacing(10)
        header = layout.itemAt(0).layout()
        header.itemAt(0).widget().setText("OPC UA Data Bridge")
        self.state.setObjectName("state")
        header.addSpacing(10)
        self.run_button = self.button("수신 시작", self.start_live, True)
        header.addWidget(self.run_button)
        header.addWidget(self.controls["pause_receiving"])
        self.nav = QTabBar()
        self.nav.setObjectName("nav")
        self.nav.setExpanding(False)
        self.nav.setDrawBase(False)
        for title in ("서버 연결", "수신 태그", "태그 매핑", "변환 결과", "파일 저장"):
            self.nav.addTab(title)
        menu = QHBoxLayout()
        menu.addWidget(self.nav)
        menu.addStretch()
        self.open_project = QPushButton("프로젝트 열기")
        self.open_project.clicked.connect(self.choose_project)
        self.save_project = QPushButton("프로젝트 저장")
        self.save_project.clicked.connect(self.choose_save)
        menu.addWidget(self.open_project)
        menu.addWidget(self.save_project)
        layout.insertLayout(1, menu)

        self.pages = QStackedWidget()
        layout.insertWidget(2, self.pages, 1)
        self.server_page = QWidget()
        self.pages.addWidget(self.server_page)
        server = QVBoxLayout(self.server_page)
        server.setContentsMargins(0, 0, 0, 0)
        connection = QGroupBox("OPC UA 서버")
        server.addWidget(connection)
        address = QGridLayout(connection)
        transfer(self.tabs.widget(0).layout(), address, {0, 1})
        self.clock_info = tr.label("", "caption")
        self.clock_info.setToolTip("서버 응답으로 시계 차이를 추정해 송신 지연 계산에만 반영합니다.")
        address.addWidget(self.clock_info, 2, 0, 1, address.columnCount())
        address.setColumnStretch(1, 1)
        self.fields["endpoint"].returnPressed.connect(self.controls["connect"].click)
        self.security = QGroupBox("보안 및 인증")
        server.addWidget(self.security)
        grid = QGridLayout(self.security)
        transfer(self.tabs.widget(1).layout(), grid, set(range(7)))
        grid.setColumnStretch(1, 2)
        grid.setColumnStretch(5, 1)
        grid.setColumnMinimumWidth(3, 28)
        grid.setVerticalSpacing(10)
        self.project_info = tr.label("", "caption")
        self.project_info.setWordWrap(True)
        server.addWidget(self.project_info)
        server.addStretch()
        self.open_project.setToolTip("연결 전에 서버 주소와 수신 목록, 매핑 설정을 불러옵니다.")
        self.save_project.setToolTip("서버 주소, 보안 방식, 선택 태그와 매핑을 함께 저장합니다. 비밀번호는 저장하지 않습니다.")

        tags_page = QWidget()
        self.pages.addWidget(tags_page)
        tags = QVBoxLayout(tags_page)
        tags.setContentsMargins(0, 0, 0, 0)
        tools = QHBoxLayout()
        self.endpoint_label = tr.label("", "caption")
        tools.addWidget(self.endpoint_label, 1)
        self.reload_branch = QPushButton("하위 태그 새로고침")
        self.reload_branch.setToolTip("선택한 경로를 서버에서 다시 조회합니다.")
        self.reload_branch.clicked.connect(self.rescan)
        tools.addWidget(self.reload_branch)
        self.manual = QPushButton("태그 직접 등록")
        self.manual.setCheckable(True)
        self.manual.toggled.connect(self.show_manual)
        tools.addWidget(self.manual)
        tags.addLayout(tools)
        self.tabs.tabBar().hide()
        self.tabs.setObjectName("browser")
        tags.addWidget(self.tabs, 1)
        self.pages.addWidget(self.editor)
        self.save_page = QWidget()
        self.pages.addWidget(self.save_page)
        files = QVBoxLayout(self.save_page)
        files.setContentsMargins(0, 0, 0, 0)
        group = self.save_options.parentWidget()
        group.setTitle("수신 원본 저장")
        files.addWidget(group)
        self.fold.hide()
        self.preview_button.hide()
        files.addWidget(tr.label("파일 저장을 중지해도 수신과 변환은 계속됩니다. 변환한 값은 ‘변환 결과’에서 Excel로 내보낼 수 있습니다.", "caption"))
        files.addStretch()
        self.tabs.widget(0).layout().setRowStretch(2, 1)
        self.nav.currentChanged.connect(self.go)
        self.fields["endpoint"].textEdited.connect(self.drop_pending)
        self.note.setText("서버 주소를 입력하고 연결하거나 저장한 프로젝트를 여세요.")
        self.note.setWordWrap(True)
        self.go(self.SERVER)
        self.update_controls()

    def update_security(self):
        super().update_security()
        self.security_help.setText(self.security_help.text().splitlines()[0])

    def update_format(self):
        super().update_format()
        self.preview_button.hide()

    def show_manual(self, checked):
        self.tabs.setCurrentIndex(2 if checked else 0)
        self.manual.setText("서버 목록으로 돌아가기" if checked else "태그 직접 등록")

    def go(self, index):
        if self.editor.form_dirty and index != self.MAPPING:
            self.nav.setCurrentIndex(self.MAPPING)
            self.editor.message("변경한 항목을 적용하거나 입력을 취소하세요.", True)
            return
        mapping = index in (self.MAPPING, self.RESULTS)
        self.pages.setCurrentIndex((0, 1, 2, 2, 3)[index])
        self.note.setVisible(not mapping)
        if mapping:
            self.editor.tabs.setCurrentIndex(index - self.MAPPING)

    def update_controls(self):
        super().update_controls()
        if not hasattr(self, "save_page"):
            return
        active = bool(self.receiver.selected)
        connected = self.receiver.state == "Connected"
        idle = self.controls["connect"].isEnabled()
        self.security.setEnabled(idle)
        self.nav.setTabToolTip(self.MAPPING, "" if self.editor.snapshot else "수신 시작 후 매핑할 수 있습니다.")
        self.nav.setTabToolTip(self.RESULTS, "" if self.editor.snapshot else "수신 시작 후 결과를 확인할 수 있습니다.")
        self.open_project.setEnabled(idle)
        self.save_project.setEnabled(connected and bool(self.chosen) and not self.busy and not self.editor.form_dirty)
        self.run_button.setEnabled(connected and bool(self.chosen) and not active and not self.busy)
        self.run_button.setText(f"{len(self.chosen):,}개 수신 시작" if self.chosen and not active else "수신 시작")
        self.controls["start"].setEnabled(active and connected and not self.recording and bool(self.receiver.frame))
        self.reload_branch.setEnabled(connected and not self.busy and self.groups.currentItem() is not None)
        self.controls["start"].setText("파일 저장 시작")
        self.fold.hide()
        self.preview_button.hide()
        self.nav.setTabEnabled(self.TAGS, not idle)
        for tab in (self.MAPPING, self.RESULTS):
            self.nav.setTabEnabled(tab, self.editor.snapshot is not None)
        self.controls["pause_receiving"].setEnabled(active and not self.editor.form_dirty)
        self.endpoint_label.setText(self.receiver.url or "")
        if "수신·저장" in self.note.text() and not active:
            self.note.setText("수신할 태그를 확인한 뒤 ‘수신 시작’을 누르세요.")

    def invoke(self, fn):
        async def work():
            try:
                action = fn()
                if asyncio.iscoroutine(action):
                    await action
            except Exception as exc:
                self.note.setText(str(exc))
                if self.pages.currentWidget() is self.editor:
                    self.editor.message(str(exc), True)
                logging.exception("Receiver action")
        task = self.loop.create_task(work())
        self.pending.add(task)
        task.add_done_callback(self.pending.discard)
        return task

    def connect(self):
        if self.editor.source and self.editor.source != self.get("endpoint").strip():
            if not self.editor.discard():
                return
            self.editor.clear_live(False)
        super().connect()
        self.restore_pending = bool(self.project and self.project.endpoint == self.receiver.url)
        self.next_status = 0

    def rescan(self):
        if not self.busy and self.groups.currentItem() is not None:
            self.receiver.force_scan = True
            self.begin_browse(self.groups.currentItem(), True)

    async def verify_list(self, records, progress):
        return await self.receiver.verify(records, self.registrations.get(self.receiver.url), progress)

    def reset_browser(self):
        super().reset_browser()
        if self.browser_client and not self.receiver.selected and self.nav.currentIndex() == self.SERVER:
            self.nav.setCurrentIndex(self.TAGS)

    def start_live(self):
        if self.receiver.state != "Connected" or not self.chosen or self.busy or self.receiver.selected:
            return
        self.active_manual = self.manual_selection.copy()
        self.paused_samples = None
        self.receiver.select(self.chosen, self.active_manual, self.editor.rules)
        self.editor.source = self.receiver.url
        if self.editor.rules:
            self.note.setText("저장된 매핑을 대조합니다. ‘변환 결과’에서 측정값과 상태를 확인하세요.")
        else:
            self.note.setText("‘태그 매핑’에서 매핑 Excel을 만들거나 저장한 JSON을 불러오세요.")
        self.next_status = self.next_draw = 0
        self.sync_tree()

    def start(self):
        if not self.receiver.selected or self.receiver.selected != self.chosen:
            raise ValueError("수신 태그를 확인하고 수신을 먼저 시작하세요.")
        super().start()
        self.note.setText("수신 원본을 저장합니다.")

    async def pause_receiving(self):
        await super().pause_receiving()
        self.conversion_error = ""
        self.editor.clear_live()
        self.nav.setCurrentIndex(self.TAGS)
        self.next_status = 0
        self.update_controls()

    async def disconnect(self):
        await super().disconnect()
        self.conversion_error = ""
        self.editor.clear_live()
        self.manual.setChecked(False)
        self.nav.setCurrentIndex(self.SERVER)
        self.next_status = 0
        self.update_controls()

    def get_latest_measurements(self):
        frame = self.receiver.frame
        return frame.measurements if frame else ()

    def save_diagnostics(self, path):
        frame = self.receiver.frame
        if frame and frame.timings:
            self.diagnostics.record(f"태그별 최신값 지연 추정  {self.receiver.clock_message}")
            def log_times(label, values):
                times = [v for v in values if v is not None]
                if times:
                    self.diagnostics.record(f"{label}  {len(times)}개  중앙값 {median(times):.1f} ms  최대 {max(times):.1f} ms")
            timings = frame.timings.values()
            log_times("PC 수신 → 변환", (t.process_ms for t in timings))
            log_times("송신 → PC 수신 (보정)", (t.from_send(t.accepted) for t in timings))
            log_times("송신 → 변환 (보정)", (t.from_send(t.converted) for t in timings))
            log_times("송신 → 결과 표 (보정, 마지막 표시)", (t.from_send(at) for t, at in self.editor.shown.values()))
        super().save_diagnostics(path)

    def draw(self, frame):
        if frame.error:
            raise ValueError(frame.error)
        if frame is self.editor.frame:
            return
        first = self.editor.snapshot is None
        previous = self.editor.frame.timings if self.editor.frame else {}
        self.editor.frame = frame
        self.editor.refresh(frame.snapshot, frame.measurements)
        # Count only new values while the results table is open. Opening the tab
        # later or reapplying a mapping must not add operator wait time.
        if self.nav.currentIndex() == self.RESULTS and self.editor.isVisible():
            now = time.perf_counter()
            shown = self.editor.shown
            self.editor.shown = {
                k: shown[k] if k in shown and shown[k][0] is t else (t, now)
                for k, t in frame.timings.items()
                if (previous.get(k) is not t or k in shown) and self.editor.rows[k].status == "Live"
                and not self.editor.items[k].isHidden()
            }
            self.editor.show_timing()
        else:
            self.editor.shown.clear()
        if first:
            if not self.editor.rules:
                self.editor.message("‘매핑 Excel 만들기’로 양식을 받거나 작성한 Excel 또는 매핑 JSON을 가져오세요.")
            self.update_controls()

    def tick(self):
        if self.closed:
            return
        now = time.monotonic()
        receiver = self.receiver
        receiver.pull()
        state = receiver.state
        transition = self.connection_seen != state
        self.connection_seen = state
        frame = receiver.frame
        changed = frame is not None and frame is not self.editor.frame and now >= self.next_draw
        if now >= self.next_status or transition or (changed and self.nav.currentIndex() == self.TAGS):
            self.next_status = now + .5
            self.clock_info.setText(receiver.clock_message)
            self.clock_info.setVisible(state == "Connected")
            if self.browser_client is not receiver.client:
                self.reset_browser()
            self.sync_tree()
            if self.restore_pending and self.browser_client and not self.busy and state == "Connected":
                self.restore_pending = False
                self.invoke(self.restore_selection)
            retry = state in ("Connecting", "Reconnecting") and bool(self.diagnostics.failure)
            self.connection_error.setVisible(retry)
            if retry:
                self.connection_error.setText(f"최근 오류  {self.diagnostics.failure}")
            label = {"Connected": "연결됨", "Connecting": "연결 중", "Reconnecting": "재연결 중",
                     "Disconnected": "연결 안 됨"}.get(state, state)
            if state in ("Connecting", "Reconnecting"):
                detail = f"{self.diagnostics.stage} · {self.diagnostics.attempt}번째 시도"
            elif receiver.selected:
                detail = f"수신 중 {receiver.subscription_count:,}개" if receiver.subscription_count else "구독 대기"
            else:
                detail = "수신 중지" if self.paused_samples is not None else "수신 대기"
            recording = "   ·   원본 저장 중" if self.recording else ""
            if self.save_status.text().startswith(("저장 실패", "파일 저장 중지:", "다른 수신기")):
                recording = "   ·   저장 오류"
            self.state.setText("변환 오류" if self.conversion_error else f"{label}   ·   {detail}" + recording)
        if frame and (changed or transition):
            self.next_draw = now + .12
            try:
                self.draw(frame)
                if self.conversion_error:
                    self.conversion_error = ""
                    self.editor.message("변환을 재개했습니다.")
                    self.note.setText("변환을 재개했습니다.")
            except Exception as exc:
                logging.exception("Conversion")
                self.conversion_error = str(exc)
                self.editor.frame = None
                self.editor.table.hide()
                self.editor.message(f"변환 중지   {exc}", True)
                self.note.setText(f"변환 중지   {exc}")
                self.state.setText("변환 오류")

    def drop_pending(self):
        self.project = None
        self.restore_pending = False
        self.project_info.clear()
        self.set_field("file", "")
        self.set_field("usda_file", "")

    def choose_project(self):
        path, _ = QFileDialog.getOpenFileName(self, "프로젝트 열기", "", "프로젝트 (*.json)")
        if not path:
            return
        try:
            project = load_project(path)
            if not self.editor.discard():
                return
            self.editor.clear_live(False)
            self.drop_pending()
            self.project = project
            for field in ("username", "password", "key_password", "certificate", "private_key",
                          "server_certificate", "application_uri"):
                self.set_field(field, "")
            for field in ("endpoint", "mode", "auth"):
                self.set_field(field, getattr(project, field))
            self.editor.source = project.endpoint
            self.editor.project_label = "프로젝트   " + Path(path).name
            self.editor.project_rules = project.rules.copy()
            self.editor.rules = project.rules
            self.editor.saved_rules = project.rules.copy()
            self.editor.suggestions()
            self.nav.setCurrentIndex(self.SERVER)
            self.project_info.setText(f"{Path(path).name}   ·   수신 태그 {len(project.selection['tags']):,}개   ·   매핑 설정 {len(project.rules):,}개")
            self.note.setText("인증 정보를 확인하고 연결하세요. 서버에서 태그 경로를 다시 확인합니다.")
        except Exception as exc:
            QMessageBox.warning(self, "프로젝트 열기", str(exc))

    async def restore_selection(self):
        project, client = self.project, self.receiver.client
        if project and client and self.receiver.url == project.endpoint:
            with TemporaryDirectory() as directory:
                path = Path(directory) / "tags.json"
                path.write_text(json.dumps(project.selection), encoding="utf-8")
                await self.list_file("load", path, client)

    def choose_save(self):
        path, _ = QFileDialog.getSaveFileName(self, "프로젝트 저장", "project.json", "프로젝트 (*.json)")
        if path:
            self.invoke(lambda: self.save_settings(Path(path) if Path(path).suffix else Path(path + ".json")))

    async def save_settings(self, path):
        keys = self.chosen.copy()
        client = self.receiver.client
        if not client or not keys or self.editor.form_dirty:
            raise ValueError("수신 목록과 매핑 입력을 확인하세요.")
        await self.receiver.metadata(keys)
        if self.receiver.client is not client or keys != self.chosen:
            raise ValueError("서버 연결 또는 수신 목록이 변경되었습니다. 다시 저장하세요.")
        tags = [t.copy() for t in self.receiver.tags if t["identifier"] in keys]
        save_project(path, self.receiver.url, self.get("mode"), self.get("auth"),
                     tags, self.manual_selection, self.editor.rules)
        self.project = load_project(path)
        self.editor.project_label = "프로젝트   " + path.name
        self.editor.project_rules = self.editor.rules.copy()
        self.editor.controls()
        self.project_info.setText(f"{path.name}   ·   수신 태그 {len(tags):,}개   ·   매핑 설정 {len(self.editor.rules):,}개")
        text = f"{path.name} 저장 완료   ·   서버 설정, 수신 태그 {len(tags):,}개, 매핑 설정 {len(self.editor.rules):,}개"
        self.note.setText(text)
        self.editor.message(text)

    def closeEvent(self, event):
        if not self.editor.discard():
            event.ignore()
            return
        self.closed = True
        event.accept()

    async def shutdown(self):
        self.closed = True
        for task in list(self.pending):
            task.cancel()
        await asyncio.gather(*list(self.pending), return_exceptions=True)
        try:
            await self.disconnect()
        finally:
            self.receiver.close()
        await self.preview.shutdown()
        self.editor.pool.shutdown(wait=True, cancel_futures=True)


def run():
    if sys.platform == "win32":
        from ctypes import windll
        windll.shell32.SetCurrentProcessExplicitAppUserModelID("OPCUA.DataBridge")
    app = QApplication([])
    configure(app)
    with asyncio.Runner() as runner:
        loop = runner.get_loop()
        panel = Bridge(loop)
        panel.show()
        timer = QTimer()
        def step():
            if not loop.is_running():
                loop.call_soon(loop.stop)
                loop.run_forever()
                panel.tick()
        timer.timeout.connect(step)
        timer.start(15)
        try:
            app.exec()
        finally:
            timer.stop()
            runner.run(panel.shutdown())


if __name__ == "__main__":
    run()
