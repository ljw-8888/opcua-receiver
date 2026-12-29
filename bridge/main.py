"""Windows OPC UA receiver and live mapping editor."""
import asyncio
import json
import logging
import os
from dataclasses import replace
from statistics import median
from pathlib import Path
import sys
import time
from tempfile import TemporaryDirectory

from PySide6.QtCore import Qt, QTimer, QSettings, Signal
from PySide6.QtGui import QFont, QShortcut
from PySide6.QtWidgets import (QApplication, QFileDialog, QGridLayout, QGroupBox,
    QHBoxLayout, QLabel, QMessageBox, QPushButton, QStackedWidget, QTabBar,
    QScrollArea, QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from live_session import BridgeReceiver
from subscription_view import SubscriptionView
import receiver_gui as rx
import gui as tr
from PySide6.QtWidgets import QComboBox
import source_rules as mapping
from source_view import SourceView
from project import capture_project, load_project, write_project
from output_review import ExcelReview, compare_file, describe, output_changes, summary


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
        QWidget#scrollPage { background:#f4f7f5; }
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
    changed = Signal()
    review_dialog = ExcelReview

    mapping_backend = mapping
    validate_rules = staticmethod(mapping.validate)
    read_mapping = staticmethod(mapping.read_rules)
    save_mapping = staticmethod(mapping.save_rules)

    def create_rule(self, *args, **kwargs):
        return mapping.make_rule(*args, origin=self.origin_box.currentData(), **kwargs)

    def check_import(self, entries, updated):
        # validate_rules has checked every (origin, target, quantity), including shared tags.
        pass

    def matches_origin(self, key):
        if not hasattr(self, "origin_filter"):
            return True
        name = self.origin_filter.currentData()
        return name is None or name == getattr(self.rules.get(key), "origin", "")

    @staticmethod
    def describe(rule):
        text = tr.Translator.describe(rule)
        if isinstance(rule, mapping.SourceRule):
            text = text.replace(rule.target, rule.target_text, 1)
            if rule.origin:
                text = f"[{rule.origin}] {text}"
        return text

    def show_sources(self):
        if self.source_view is None:
            self.source_view = SourceView(self)
            self.source_view.destroyed.connect(self.view_closed)
        self.update_sources()
        self.source_view.show()
        self.source_view.raise_()

    def view_closed(self):
        self.source_view = None

    def update_sources(self):
        sourced = any(getattr(r, "origin", "") for r in self.rules.values())
        self.origin_filter.setVisible(sourced)
        self.origin_filter.setEnabled(not self.form_dirty)
        if not sourced:
            self.origin_filter.setCurrentIndex(0)
        self.source_button.setVisible(sourced and bool(self.mode))
        if self.source_view:
            if not sourced or not self.snapshot or not self.mode:
                self.source_view.close()
            else:
                expanded = mapping.expand(self.rows.values(), self.rules, self.snapshot.source)
                self.source_view.render(expanded, self.precision.display, tr.LIVE)

    def set_mode(self, index):
        super().set_mode(index)
        if hasattr(self, "origin_filter"):
            self.update_sources()

    def focus_issue(self, title):
        self.origin_filter.setCurrentIndex(0)
        super().focus_issue(title)

    def __init__(self, receiver):
        self.receiver = receiver
        self.project_label = ""
        self.project_rules = None
        self.frame = None
        self.shown = {}
        self.originals = {}
        self.edit_baseline = None
        self.holding = False
        super().__init__(file_input=False)
        self.setStyleSheet(tr.STYLE)
        self.layout().setContentsMargins(0, 0, 0, 0)
        self.tabs.hide()
        self.health.setToolTip("전체 수신 태그 중 정상 품질로 값을 받은 태그 수")
        self.template_button.setToolTip("수신 태그와 현재 매핑을 Excel 양식에 채웁니다.")
        self.empty.setText("수신 태그를 선택하고 수신을 시작하세요.")
        self.live.setText("수신 대기")
        self.open_json.setText("매핑 JSON 가져오기")
        self.save_json.setToolTip("내보낼 파일을 매번 지정합니다. 프로젝트는 별도로 저장하세요.")
        self.save_json.setMenu(None)
        self.save_json.setPopupMode(QToolButton.ToolButtonPopupMode.DelayedPopup)
        self.compare = tr.button("매핑 비교", lambda: compare_file(self))
        self.compare.setToolTip("기준 JSON 또는 프로젝트의 측정 대상·항목·단위와 비교합니다. 현재 매핑은 유지됩니다.")
        self.mapping_toolbar.insertWidget(self.mapping_toolbar.indexOf(self.template_button), self.compare)
        self.summary.setTextFormat(Qt.TextFormat.RichText)
        self.summary.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse |
                                             Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
        self.summary.linkActivated.connect(self.focus_issue)
        self.found.setTextFormat(Qt.TextFormat.RichText)
        self.found.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse |
                                           Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
        self.found.linkActivated.connect(lambda _: self.filter.setCurrentIndex(0))
        self.summary.setToolTip("상태별 개수를 누르면 전체 태그에서 해당 항목을 찾습니다.")
        self.more = tr.button("", lambda: self.filter.setCurrentIndex(0))
        self.more.hide()
        self.table.viewport().layout().addWidget(self.more, 0, Qt.AlignmentFlag.AlignCenter)
        self.timing = tr.label("", "caption")
        self.timing.setWordWrap(True)
        self.timing.hide()
        self.layout().addWidget(self.timing)
        self.source_view = None
        self.output_count = tr.label("", "state")
        self.mapping_toolbar.insertWidget(1, self.output_count)
        self.source_button = tr.button("실측 · 해석 비교", self.show_sources)
        self.source_button.setToolTip("전체 매핑에서 측정 대상과 측정 항목이 같은 두 출처의 최신값을 나란히 봅니다.")
        self.mapping_toolbar.insertWidget(self.mapping_toolbar.indexOf(self.result_button), self.source_button)
        self.origin_box = QComboBox()
        self.origin_filter = QComboBox()
        self.origin_filter.addItem("전체 출처", None)
        for box in (self.origin_box, self.origin_filter):
            box.addItem("출처 미지정", "")
            box.addItem("HYCONIS  실측", "HYCONIS")
            box.addItem("HYSYS  해석", "HYSYS")
            box.setAccessibleName("데이터 출처" if box is self.origin_box else "출처 필터")
        self.search_bar.insertWidget(self.search_bar.indexOf(self.filter), self.origin_filter)
        self.origin_filter.currentIndexChanged.connect(self.filter_rows)
        self.origin_box.activated.connect(self.mark_edited)
        origin_row = QHBoxLayout()
        origin_row.addWidget(QLabel("데이터 출처"))
        origin_row.addWidget(self.origin_box)
        origin_row.addSpacing(12)
        origin_row.addWidget(tr.label("같은 값을 여러 대상에 적용하려면 측정 대상에 Stream 4; Stream 5처럼 입력하세요.", "muted"))
        origin_row.addStretch()
        self.editor.layout().addLayout(origin_row, 0, 0, 1, 8)
        self.update_sources()
        self.controls()

    def save_current(self):
        if self.save_json.isEnabled():
            self.save_json_as()

    def changes(self, updated, missing, changed):
        header, detail = super().changes(updated, missing, changed)
        diff = output_changes(self.rules, updated)
        if diff and self.rules:
            header += "\n화면 항목    " + summary(diff)
            lines = [f"[{kind}] {describe(a)}  →  {describe(b)}" for kind, a, b in diff]
            detail = "\n".join(lines) + "\n\n원본 태그별 변경 사항\n" + detail
        return header, detail

    def show_totals(self, totals):
        parts = []
        for name in ("전체 상태", "매핑 완료", "미매핑", "제외", "확인 필요", "매핑 오류"):
            count = len(self.rows) if name == "전체 상태" else totals[name]
            title = {"전체 상태": "전체", "매핑 오류": "오류"}.get(name, name)
            color = "#983310" if name in ("확인 필요", "매핑 오류") else "#16593e"
            part = f"{title} {count:,}"
            if count:
                part = f'<a style="color:{color}" href="{name}">{part}</a>'
            parts.append(part)
        self.summary.setText("&nbsp;&nbsp;&nbsp;".join(parts))
        count = sum(1 + len(getattr(rule, "extra_targets", ())) for key, rule in self.rules.items()
                    if key in self.rows and self.category(key) == "매핑 완료")
        self.output_count.setText(f"매핑 완료 {totals['매핑 완료']:,}개 태그  →  결과 {count:,}개"
                                  if count > totals["매핑 완료"] else "")

    def filter_rows(self, *_):
        super().filter_rows()
        if not hasattr(self, "more"):
            return
        hidden = self.filtered_out if self.snapshot else {}
        filtered = bool(hidden and self.search.text().strip())
        more = filtered and not self.empty.isHidden()
        self.more.setVisible(more)
        self.found.setToolTip("")
        if filtered and not more:
            self.found.setText(self.found.text() + f'   <a style="color:#985124" href="all">숨김 {sum(hidden.values())}개</a>')
            self.found.setToolTip("현재 검색어를 유지한 채 모든 상태를 표시합니다.")
        if more:
            self.empty.setText("현재 상태 필터에서 제외된 검색 결과가 있습니다.")
            labels = " · ".join(f"{title} {n}개" for title, n in hidden.items())
            self.more.setText(f"{labels} 보기")

    def rebuild(self):
        draft = self.origin_box.currentIndex() if self.form_dirty else None
        super().rebuild()
        if draft is not None and self.form_dirty:
            self.origin_box.setCurrentIndex(draft)

    def edit_values(self):
        return tuple(w.text() for w in [*self.inputs, self.input_unit]) + (
            self.unitless.isChecked(), self.origin_box.currentData() if hasattr(self, 'origin_box') else '')

    def edit_row(self):
        super().edit_row()
        if hasattr(self, "origin_box"):
            origin = getattr(self.rules.get(self.current), "origin", "")
            self.origin_box.setCurrentIndex(self.origin_box.findData(origin))
        self.inputs[0].setToolTip(getattr(self.rules.get(self.current), "target_text", self.inputs[0].text()))
        self.edit_baseline = self.edit_values()

    def mark_edited(self, *_):
        if self.edit_baseline == self.edit_values():
            self.form_dirty = False
            self.message("")
            self.controls()
        else:
            super().mark_edited()

    def hold_draft(self):
        self.holding = True
        self.frame = None
        stopped = replace(self.snapshot, connection="Stopped", publishing=False)
        self.refresh(stopped, mapping.translate(stopped, "Stopped", self.rules))
        self.message("수신을 중지했습니다. 입력 중인 매핑을 적용하거나 입력을 취소하세요.")

    def controls(self):
        super().controls()
        selected = self.current is not None and self.current in self.rows
        self.original.setVisible(selected)
        self.editor.setVisible(selected and not self.mode)
        if hasattr(self, "origin_filter"):
            self.origin_filter.setEnabled(not self.form_dirty)
        if hasattr(self, "compare"):
            self.compare.setVisible(not self.mode)
            self.compare.setEnabled(bool(self.rows and not self.form_dirty))
            self.more.setEnabled(not self.form_dirty)
            self.found.setEnabled(not self.form_dirty)
            self.summary.setEnabled(not self.form_dirty)
        self.save_json.setText("매핑 JSON 내보내기")
        names = []
        if self.project_label:
            names.append(self.project_label + (" (변경됨)" if self.rules != self.project_rules else ""))
        if self.mapping_path:
            names.append(self.mapping_path.name + (" (내보내기 전)" if self.dirty else ""))
        if not names and self.source:
            names.append("새 매핑" + (" (저장 전)" if self.dirty else ""))
        self.map_name.setText("   |   ".join(names))
        self.changed.emit()

    def original_tags(self):
        self.originals.update(super().original_tags())
        return self.originals

    def message(self, text, error=False):
        super().message(str(text).replace("설정을 보관하려면 ‘JSON 저장’을 누르세요.",
                                         "‘프로젝트 저장’으로 수신 목록과 매핑을 함께 저장할 수 있습니다."), error)

    def update_source(self):
        super().update_source()
        self.original.setVisible(self.current is not None and self.current in self.rows)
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
        self.timing.setText("      ".join(parts))
        self.timing.setToolTip(f"OPC UA (KST)    원본 {stamp(row.source_timestamp)}    서버 기록 {stamp(server)}    송신 {stamp(t.sent)}"
                               f"\nPC 기록 (KST)    수신 {stamp(row.received_at)}    변환 {stamp(self.frame.converted[key])}"
                               "\n지연은 이 값을 처음 처리했을 때의 추정치입니다."
                               "\n‘송신 → 결과 표’는 변환 결과 탭을 열어 둔 동안 측정합니다.")
        self.timing.show()

    def refresh(self, snapshot, measurements=None):
        # Edits and undo/redo take effect even if the server value stays constant.
        if measurements is None:
            self.receiver.remap(self.rules)
            status = "Live" if snapshot.connection == "Connected" else snapshot.connection
            measurements = mapping.translate(snapshot, status, self.rules)
        super().refresh(snapshot, measurements)
        self.update_sources()
        self.table.show()
        stamp = tr.korea_time(snapshot.published_at)[11:19]
        label = "수신 중지 · 마지막 수신값" if self.holding else (
            "변환 시각" if self.status == "Live" else tr.LIVE.get(self.status, self.status))
        self.live.setText(f"{label}   {stamp} KST")
        self.live.setToolTip(snapshot.source)

    def ask(self, title, text, ok, details=""):
        return super().ask(title, text.replace("USDA", "수신 목록"), ok, details)

    def clear_live(self, keep_mapping=True):
        self.holding = False
        self.more.hide()
        keep = (self.source, self.rules, self.mapping_path, self.saved_rules, self.dirty, self.recent_path)
        self.frame = None
        self.shown.clear()
        self.timing.hide()
        if keep_mapping:
            self.original_tags()
        self.reset_file()
        self.output_count.clear()
        self.origin_filter.setCurrentIndex(0)
        if self.source_view:
            self.source_view.close()
        if not keep_mapping:
            self.project_label = ""
            self.project_rules = None
            self.originals.clear()
        if keep_mapping:
            (self.source, self.rules, self.mapping_path, self.saved_rules, self.dirty, self.recent_path) = keep
        self.empty.setText("수신 태그를 선택하고 수신을 시작하세요.")
        self.live.setText("수신 대기")
        self.controls()


def scroll_page(widget):
    # Hidden forms must not dictate the minimum height of other tabs.
    widget.setObjectName("scrollPage")
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QScrollArea.Shape.NoFrame)
    scroll.setWidget(widget)
    return scroll


def transfer(source, target, rows):
    for i in reversed(range(source.count())):
        row, col, height, width = source.getItemPosition(i)
        if row in rows:
            widget = source.takeAt(i).widget()
            target.addWidget(widget, row, col, height, width)


class Bridge(rx.TagPanel):
    SERVER, TAGS, MAPPING, RESULTS = range(4)

    def __init__(self, loop):
        super().__init__(lambda log: BridgeReceiver(loop, log))
        self.loop = loop
        self.conversion_error = ""
        self.setWindowTitle("OPC UA Data Bridge")
        self.resize(1350, 810)
        self.project = None
        self.project_path = None
        self.saved_choices = {}
        self.held = None
        self.origin = ""
        self.saving = False
        self.restore_pending = False
        self.next_draw = self.next_status = 0
        self.connection_seen = None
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
        for title in ("서버 연결", "수신 태그", "태그 매핑", "변환 결과"):
            self.nav.addTab(title)
        menu = QHBoxLayout()
        menu.addWidget(self.nav)
        self.project_info = tr.label("", "caption")
        self.project_info.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.project_info.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        menu.addWidget(self.project_info, 1)
        self.open_project = QPushButton("프로젝트 열기")
        self.open_project.clicked.connect(self.choose_project)
        self.save_project = QPushButton("프로젝트 저장")
        self.save_project.clicked.connect(self.choose_save)
        QShortcut("Ctrl+S", self, activated=self.save_project.click)
        menu.addWidget(self.open_project)
        menu.addWidget(self.save_project)
        layout.insertLayout(1, menu)

        self.pages = QStackedWidget()
        layout.insertWidget(2, self.pages, 1)
        self.server_page = QWidget()
        self.pages.addWidget(scroll_page(self.server_page))
        server = QVBoxLayout(self.server_page)
        server.setContentsMargins(0, 0, 0, 0)
        connection = QGroupBox("OPC UA 서버")
        server.addWidget(connection)
        address = QGridLayout(connection)
        transfer(self.tabs.widget(0).layout(), address, {0, 1})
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
        self.update_security()
        self.subscription = SubscriptionView()
        self.subscription.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        server.addWidget(self.subscription)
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
        registration = self.tabs.widget(2)
        self.tabs.removeTab(2)
        self.tabs.addTab(scroll_page(registration), "태그 직접 등록")
        tags.addWidget(self.tabs, 1)
        self.pages.addWidget(self.editor)
        self.tabs.widget(0).layout().setRowStretch(2, 1)
        self.nav.currentChanged.connect(self.go)
        self.editor.changed.connect(self.update_controls)
        self.fields["endpoint"].textChanged.connect(self.update_controls)
        for name in ("auth", "mode"):
            self.fields[name].currentTextChanged.connect(self.update_controls)
        self.note.setText("서버 주소를 입력하고 연결하거나 저장한 프로젝트를 여세요.")
        self.note.setWordWrap(True)
        self.go(self.SERVER)
        self.update_controls()

    def update_security(self):
        super().update_security()
        self.security_help.setText(self.security_help.text().splitlines()[0])
        if hasattr(self, "security"):
            grid = self.security.layout()
            for i in range(grid.count()):
                row, col, *_ = grid.getItemPosition(i)
                if 1 <= row <= 5:
                    show = self.get("mode") != "None" if col < 4 else self.get("auth") != "Anonymous"
                    grid.itemAt(i).widget().setVisible(show)

    def show_manual(self, checked):
        self.tabs.setCurrentIndex(2 if checked else 0)
        self.manual.setText("서버 목록으로 돌아가기" if checked else "태그 직접 등록")

    def go(self, index):
        if self.editor.form_dirty and index != self.MAPPING:
            self.nav.setCurrentIndex(self.MAPPING)
            self.editor.message("변경한 항목을 적용하거나 입력을 취소하세요.", True)
            return
        mapping = index in (self.MAPPING, self.RESULTS)
        if index == self.SERVER:
            self.subscription.refresh(self.receiver.subscription_info)
        else:
            self.subscription.toggle.setChecked(False)
        self.pages.setCurrentIndex(self.MAPPING if mapping else index)
        self.note.setVisible(not mapping)
        if mapping:
            self.editor.tabs.setCurrentIndex(index - self.MAPPING)

    def update_controls(self):
        super().update_controls()
        if not hasattr(self, "nav"):
            return
        active = bool(self.receiver.selected)
        connected = self.receiver.state == "Connected"
        idle = self.controls["connect"].isEnabled()
        self.security.setEnabled(idle)
        self.nav.setTabToolTip(self.MAPPING, "" if self.editor.snapshot else "수신 시작 후 매핑할 수 있습니다.")
        self.nav.setTabToolTip(self.RESULTS, "" if self.editor.snapshot else "수신 시작 후 결과를 확인할 수 있습니다.")
        self.open_project.setEnabled(idle)
        if self.chosen:
            self.held = None
        self.update_project_info()
        self.save_project.setEnabled(bool(self.origin and (self.chosen or self.project or self.held or self.editor.rules))
                                     and not self.saving and not self.busy and not self.editor.form_dirty)
        self.run_button.setEnabled(connected and bool(self.chosen) and not active and not self.busy
                                   and not self.editor.form_dirty)
        self.run_button.setText(f"{len(self.chosen):,}개 수신 시작" if self.chosen and not active else "수신 시작")
        self.reload_branch.setEnabled(connected and not self.busy and self.groups.currentItem() is not None)
        self.nav.setTabEnabled(self.TAGS, not idle)
        for tab in (self.MAPPING, self.RESULTS):
            self.nav.setTabEnabled(tab, self.editor.snapshot is not None)
        self.controls["pause_receiving"].setEnabled(active)
        self.endpoint_label.setText(self.receiver.url or "")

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
        endpoint = self.get("endpoint").strip()
        switching = self.origin and self.origin != endpoint
        if switching and not self.confirm_leave():
            return
        super().connect()
        if switching:
            self.editor.clear_live(False)
            self.project = self.held = self.project_path = None
            self.saved_choices = {}
        self.origin = self.receiver.url
        self.restore_pending = bool(self.held and self.held.selection["tags"])
        self.update_controls()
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

    async def pause_receiving(self):
        await super().pause_receiving()
        self.conversion_error = ""
        if self.editor.form_dirty and self.editor.snapshot:
            self.editor.hold_draft()
        else:
            self.editor.clear_live()
            self.nav.setCurrentIndex(self.TAGS)
        self.next_status = 0
        self.update_controls()

    async def disconnect(self):
        held = self.held
        if not self.closed and self.origin and self.chosen:
            held = self.working_project()
        self.restore_pending = False
        await super().disconnect()
        self.held = held
        self.conversion_error = ""
        self.editor.clear_live()
        self.manual.setChecked(False)
        self.nav.setCurrentIndex(self.SERVER)
        if self.held and self.held.selection["tags"]:
            self.note.setText("연결을 해제했습니다. 수신 목록과 매핑은 유지됩니다. 다시 연결하면 태그를 대조합니다.")
        self.next_status = 0
        self.update_controls()

    def get_latest_measurements(self, origin=None):
        """Latest in-memory outputs. An absent origin never falls back to another."""
        if origin is not None and origin not in ("", *mapping.ORIGINS):
            raise ValueError("데이터 출처를 확인하세요.")
        frame = self.receiver.frame
        rows = frame.outputs if frame else ()
        return rows if origin is None else tuple(m for m in rows if getattr(m, "origin", "") == origin)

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
        if self.editor.holding and not self.editor.form_dirty:
            self.editor.clear_live()
            self.nav.setCurrentIndex(self.TAGS)
            self.note.setText("수신을 중지했습니다. 수신 목록과 적용한 매핑은 유지됩니다.")
            self.update_controls()
        now = time.monotonic()
        receiver = self.receiver
        receiver.pull()
        self.subscription.refresh(receiver.subscription_info)
        state = receiver.state
        transition = self.connection_seen != state
        self.connection_seen = state
        frame = receiver.frame
        changed = frame is not None and frame is not self.editor.frame and now >= self.next_draw
        if now >= self.next_status or transition or (changed and self.nav.currentIndex() == self.TAGS):
            self.next_status = now + .5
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
            self.state.setText("변환 오류" if self.conversion_error else f"{label}   ·   {detail}")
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

    def choices(self):
        if self.held and not self.chosen:
            return self.held.choices()
        return {key: (self.manual_selection.get(key, {}).get("metric", ""),
                      self.manual_selection.get(key, {}).get("unit_override", "")) for key in self.chosen}

    def project_changed(self):
        if self.editor.form_dirty:
            return True
        if not self.project:
            return bool(self.chosen or self.editor.rules or (self.held and self.held.selection["tags"]))
        return (self.get("mode") != self.project.mode or self.get("auth") != self.project.auth
                or self.editor.rules != self.project.rules or self.choices() != self.saved_choices)

    def update_project_info(self):
        name = self.project_path.name if self.project_path else "새 프로젝트"
        changed = self.project_changed()
        count = len(self.held.selection["tags"]) if self.held else len(self.chosen)
        suffix = (" · 변경됨" if self.project else " · 저장 전") if changed else ""
        status = f"태그 {count:,}개 · 매핑 {len(self.editor.rules):,}개"
        if self.held and count:
            status += " · 대조 전"
        tip = str(self.project_path or name) + "\n" + status
        if self.project:
            tip += f"\n저장된 태그 {len(self.saved_choices):,}개 · 매핑 {len(self.project.rules):,}개"
        self.project_info.setToolTip(tip)
        fm = self.project_info.fontMetrics()
        if self.project_info.width() > fm.horizontalAdvance(name + suffix + status) + 24:
            suffix += "   " + status
        width = self.project_info.width() - fm.horizontalAdvance(suffix) - 4
        self.project_info.setText(fm.elidedText(name, Qt.TextElideMode.ElideMiddle, max(width, 0)) + suffix)

    def working_project(self):
        mode, auth = self.get("mode"), self.get("auth")
        if self.held and not self.chosen:
            return replace(self.held, mode=mode, auth=auth, rules=self.editor.rules.copy())
        tags = [t for t in self.receiver.tags if t["identifier"] in self.chosen]
        if len(tags) != len(self.chosen):
            raise ValueError("수신 목록의 일부 태그를 확인할 수 없습니다. 서버에 다시 연결하세요.")
        return capture_project(self.origin, mode, auth, tags, self.manual_selection, self.editor.rules)

    def set_baseline(self, project, path):
        self.project = project
        self.project_path = Path(path)
        self.saved_choices = project.choices()
        self.editor.project_label = "프로젝트   " + self.project_path.name
        self.editor.project_rules = project.rules.copy()
        self.editor.controls()

    def confirm_leave(self):
        if self.saving:
            self.note.setText("프로젝트를 저장하고 있습니다. 저장 후 다시 시도하세요.")
            return False
        if not self.project_changed():
            return True
        box = QMessageBox(self)
        box.setWindowTitle("프로젝트 변경 사항")
        box.setText("변경한 프로젝트를 저장하시겠습니까?")
        detail = "수신 목록과 매핑을 함께 저장합니다."
        if self.editor.form_dirty:
            detail += " 입력 중인 매핑도 적용합니다."
        box.setInformativeText(detail)
        save = box.addButton("저장", QMessageBox.ButtonRole.AcceptRole)
        discard = box.addButton("저장 안 함", QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton("취소", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(save)
        box.setEscapeButton(cancel)
        box.exec()
        if box.clickedButton() is discard:
            return True
        if box.clickedButton() is not save:
            return False
        if self.editor.form_dirty:
            self.editor.apply()
            if self.editor.form_dirty:
                return False
        path = self.project_destination()
        if not path:
            return False
        # Close events and server switches cannot await another Qt/asyncio turn.
        try:
            self.write_settings(path)
            return True
        except Exception as exc:
            QMessageBox.warning(self, "프로젝트 저장", str(exc))
            return False

    def choose_project(self):
        path, _ = QFileDialog.getOpenFileName(self, "프로젝트 열기", "", "프로젝트 (*.json)")
        if not path:
            return
        try:
            load_project(path)
            if not self.confirm_leave():
                return
            # The save prompt may have just updated the same file.
            project = load_project(path)
            self.editor.clear_live(False)
            self.held = project
            self.origin = project.endpoint
            self.restore_pending = False
            for field in ("username", "password", "key_password", "certificate", "private_key",
                          "server_certificate", "application_uri"):
                self.set_field(field, "")
            for field in ("endpoint", "mode", "auth"):
                self.set_field(field, getattr(project, field))
            self.editor.source = project.endpoint
            self.editor.rules = project.rules.copy()
            self.editor.saved_rules = project.rules.copy()
            self.editor.originals.update(project.originals)
            self.editor.suggestions()
            self.set_baseline(project, path)
            self.nav.setCurrentIndex(self.SERVER)
            self.note.setText("인증 정보를 확인하고 연결하세요. 서버에서 태그 경로를 다시 확인합니다.")
            self.update_controls()
        except Exception as exc:
            QMessageBox.warning(self, "프로젝트 열기", str(exc))

    async def restore_selection(self):
        project, client = self.held, self.receiver.client
        if project and client and self.receiver.url == project.endpoint:
            with TemporaryDirectory() as directory:
                path = Path(directory) / "tags.json"
                path.write_text(json.dumps(project.selection), encoding="utf-8")
                await self.list_file("load", path, client)

    def project_destination(self):
        if self.origin and self.get("endpoint").strip() != self.origin:
            if not self.editor.ask("프로젝트 서버 주소",
                                   f"현재 태그를 수신한 서버 주소로 저장합니다.\n{self.origin}",
                                   "기존 주소로 저장"):
                return None
        name = str(self.project_path or "project.json")
        path, _ = QFileDialog.getSaveFileName(self, "프로젝트 저장", name, "프로젝트 (*.json)")
        if path:
            return Path(path) if Path(path).suffix else Path(path + ".json")

    def choose_save(self):
        if path := self.project_destination():
            self.saving = True
            self.update_controls()
            self.invoke(lambda: self.save_settings(path))

    async def save_settings(self, path):
        try:
            keys = self.chosen.copy()
            client = self.receiver.client
            if client and keys and self.receiver.state == "Connected":
                await self.receiver.metadata(keys)
                if self.receiver.client is not client or keys != self.chosen:
                    raise ValueError("서버 연결 또는 수신 목록이 변경되었습니다. 다시 저장하세요.")
            self.write_settings(path)
        finally:
            self.saving = False
            self.update_controls()

    def write_settings(self, path):
        if self.editor.form_dirty or not self.origin:
            raise ValueError("수신 목록과 매핑 입력을 확인하세요.")
        project = self.working_project()
        write_project(path, project)
        self.set_baseline(project, path)
        text = (f"{path.name} 저장 완료   ·   수신 태그 {len(project.selection['tags']):,}개"
                f"   ·   매핑 설정 {len(project.rules):,}개")
        self.note.setText(text)
        self.editor.message(text)
        self.update_project_info()

    def closeEvent(self, event):
        if not self.confirm_leave():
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
