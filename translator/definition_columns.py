"""Column selection for supplier worksheets. No server or DT values are saved here."""
from dataclasses import dataclass
import json
from pathlib import Path

from openpyxl.utils import get_column_letter
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QSizePolicy, QComboBox, QDialog, QFileDialog, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from definitions import COLUMNS, SheetPlan, best_header, common_namespace, guess, guess_levels

CHECKED = Qt.CheckState.Checked
DATA = Qt.ItemDataRole.UserRole
MODE = ("공통 URI", "행별 URI 열", "수신 목록에서 확인")
SEPARATORS = ("자동   /  ›  →  >  \\", "/", "›", "→", ">", "\\", ".", "|", "단일 이름")


def label(text, style=""):
    value = QLabel(text)
    value.setTextFormat(Qt.TextFormat.PlainText)
    value.setObjectName(style)
    return value


def button(text, action, primary=False):
    b = QPushButton(text)
    b.setAutoDefault(False)
    if primary:
        b.setObjectName("primary")
    b.clicked.connect(action)
    return b


def combo(names=()):
    w = QComboBox()
    w.setMinimumContentsLength(6)
    w.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    w.addItems(names)
    return w


def names(headers):
    return [f"{get_column_letter(i+1)}열   ·   {h or '(제목 없음)'}" for i, h in enumerate(headers)]


class Levels(QDialog):
    def __init__(self, parent, headers, selected):
        super().__init__(parent)
        self.setWindowTitle("경로를 구성할 열과 순서")
        self.resize(465, 425)
        layout = QVBoxLayout(self)
        layout.addWidget(label("상위 경로부터 순서대로 선택하세요. 태그 코드는 따로 지정합니다."))
        self.list = QListWidget()
        layout.addWidget(self.list)
        choices = names(headers)
        for i in (*selected, *(j for j in range(len(headers)) if j not in selected)):
            item = QListWidgetItem(choices[i], self.list)
            item.setData(DATA, i)
            item.setCheckState(CHECKED if i in selected else Qt.CheckState.Unchecked)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        bar.addWidget(button("위로", lambda: self.move_item(-1)))
        bar.addWidget(button("아래로", lambda: self.move_item(1)))
        bar.addStretch()
        apply = button("확인", self.accept, True)
        bar.addWidget(apply)
        bar.addWidget(button("취소", self.reject))
        apply.setEnabled(bool(selected))
        self.list.itemChanged.connect(lambda: apply.setEnabled(bool(self.selected())))

    def move_item(self, offset):
        index = self.list.currentRow()
        if index >= 0 and 0 <= index + offset < self.list.count():
            self.list.insertItem(index + offset, self.list.takeItem(index))
            self.list.setCurrentRow(index + offset)

    def selected(self):
        return tuple(self.list.item(i).data(DATA) for i in range(self.list.count())
                     if self.list.item(i).checkState() == CHECKED)


@dataclass
class Layout:
    header: int
    columns: dict
    levels: tuple
    split: bool
    separator: int
    mode: int
    common: str

    @classmethod
    def detect(cls, rows, common, header=None):
        h = best_header(rows) if header is None else header
        fields = guess(rows[h])
        levels = () if "path" in fields else tuple(i for i in guess_levels(rows[h]) if i not in fields.values())
        mode = 1 if "uri" in fields else (0 if common else 2)
        return cls(h, fields, levels, bool(levels), 0, mode, common)

    def plan(self, name, rows, check=True):
        columns = self.columns.copy()
        if self.split:
            columns.pop("path", None)
        if self.mode != 1:
            columns.pop("uri", None)
        if check:
            if self.split and not self.levels:
                raise ValueError(f"{name}  ·  경로에 사용할 열을 지정하세요.")
            if self.mode == 1 and "uri" not in columns:
                raise ValueError(f"{name}  ·  Namespace URI 열을 지정하세요.")
            if self.mode == 0 and not self.common:
                raise ValueError(f"{name}  ·  공통 URI를 지정하거나 ‘수신 목록에서 확인’을 선택하세요.")
        sep = SEPARATORS[self.separator] if self.separator else ""
        return SheetPlan(name, rows, self.header, columns, self.common if self.mode == 0 else "",
                         self.levels if self.split else (), None if sep == "단일 이름" else sep)

    def export(self, headers):
        def title(i):
            h = headers[i]
            if not h or headers.count(h) != 1:
                raise ValueError("열 제목이 없거나 중복되어 설정을 저장할 수 없습니다.")
            return h

        return dict(schema="translator.columns.v1", fields={k: title(i) for k, i in self.columns.items()
                    if not (k == "uri" and self.mode != 1 or k == "path" and self.split)},
                    levels=[title(i) for i in self.levels] if self.split else [],
                    separator=self.separator, mode=self.mode)

    @classmethod
    def restore(cls, data, headers, header, common):
        def index(h):
            if not isinstance(h, str) or not h or headers.count(h) != 1:
                raise ValueError(f"열 제목을 확인하세요. {h}")
            return headers.index(h)

        if not (isinstance(data, dict) and data.get("schema") == "translator.columns.v1"
                and isinstance(data.get("fields"), dict) and data["fields"].keys() <= COLUMNS.keys()
                and isinstance(data.get("levels"), list)
                and type(data.get("mode")) is int and 0 <= data["mode"] < len(MODE)
                and type(data.get("separator")) is int and 0 <= data["separator"] < len(SEPARATORS)):
            raise ValueError("Excel 열 설정 파일을 선택하세요.")
        fields = {k: index(h) for k, h in data["fields"].items()}
        levels = tuple(index(h) for h in data["levels"])
        if len(levels) != len(set(levels)):
            raise ValueError("경로에 중복된 열이 있습니다.")
        return cls(header, fields, levels, bool(levels), data["separator"], data["mode"], common)


class Columns(QWidget):
    def __init__(self, sheets, snapshot):
        super().__init__()
        self.sheets = sheets
        shared = common_namespace(sheets)
        self.uris = {name: common_namespace({name: rows}) or shared for name, rows in sheets.items()}
        self.layouts = {s: Layout.detect(rows, self.uris[s]) for s, rows in sheets.items()}
        self.active = ""
        self.loading = True
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(20)
        side = QVBoxLayout()
        box.addLayout(side)
        side.setSpacing(8)
        self.selection_title = label("대조할 시트", "section")
        side.addWidget(self.selection_title)
        self.sheet = QListWidget()
        self.sheet.setFixedWidth(192)
        self.sheet.setAlternatingRowColors(True)
        side.addWidget(self.sheet, 1)
        best = max(self.layouts, key=lambda n: len(self.layouts[n].columns))
        for name in sheets:
            item = QListWidgetItem(name, self.sheet)
            item.setToolTip(name)
            item.setCheckState(CHECKED if name == best else Qt.CheckState.Unchecked)
        side.addWidget(label("현재 시트의 열 설정", "section"))
        side.addWidget(button("열 설정 열기…", self.load_layout))
        side.addWidget(button("열 설정 저장…", self.save_layout))
        side.addWidget(button("제목으로 다시 찾기", self.detect))
        main = QVBoxLayout()
        box.addLayout(main, 1)
        bar = QHBoxLayout()
        main.setSpacing(8)
        main.addLayout(bar)
        self.name = label("", "section")
        self.name.setWordWrap(True)
        bar.addWidget(self.name, 1)
        bar.addWidget(label("열 제목 행"))
        self.header = QSpinBox()
        self.header.setMinimumWidth(80)
        bar.addWidget(self.header)
        form = QGridLayout()
        main.addLayout(form)
        form.setVerticalSpacing(6)
        form.setHorizontalSpacing(12)
        form.setColumnMinimumWidth(0, 136)
        form.setColumnStretch(1, 4)
        form.setColumnStretch(2, 5)
        for j, text in enumerate(("Translator 항목", "Excel 열", "첫 데이터 행")):
            form.addWidget(label(text, "section"), 0, j)
        self.columns, self.preview = {}, {}
        self.mode = combo(MODE)
        self.common = combo(["", *sorted({k[1] for k in snapshot.tags})])
        self.common.setEditable(True)
        self.common.lineEdit().setPlaceholderText("공통 Namespace URI 선택 또는 입력")
        self.path_type = combo(["한 열", "계층별 열"])
        self.separator = combo(SEPARATORS)
        self.level_button = button("경로 열 선택…", self.edit_levels)
        self.level_button.setMinimumWidth(110)
        self.path_type.setAccessibleName("서버 경로 구성")
        self.separator.setAccessibleName("경로 구분 기호")
        self.mode.setAccessibleName("Namespace URI 지정 방법")
        self.common.setAccessibleName("공통 URI")
        form.addWidget(label("수신 태그 식별", "section"), 1, 0)
        form.addWidget(label("NodeId나 서버 경로로 찾습니다. 태그 코드만 있으면 직접 확인합니다.", "muted"), 1, 1, 1, 2)
        form.addWidget(label("경로 구성"), 2, 0)
        form.addWidget(self.path_type, 2, 1)
        opt = QHBoxLayout()
        form.addLayout(opt, 2, 2)
        self.sep_label = label("구분 기호")
        opt.addWidget(self.sep_label)
        opt.addWidget(self.separator, 1)
        opt.addWidget(self.level_button, 1)
        form.addWidget(label("URI 지정 방법"), 6, 0)
        form.addWidget(self.mode, 6, 1)
        self.uri_hint = label("", "muted")
        self.uri_hint.setWordWrap(True)
        form.addWidget(self.uri_hint, 6, 2)
        form.addWidget(label("변환 정보", "section"), 9, 0)
        form.addWidget(label("측정 대상과 항목은 필수입니다. 수신값에 단위가 없으면 원본 단위도 지정하세요.", "muted"), 9, 1, 1, 2)
        for r, k in enumerate(("path", "code", "node", None, "uri", "dtype", None,
                               "target", "quantity", "unit", "desc"), 3):
            if not k:
                continue
            key = COLUMNS[k][0]
            form.addWidget(label(key), r, 0)
            field = self.columns[k] = combo()
            field.setAccessibleName(key)
            form.addWidget(field, r, 1)
            sample = self.preview[k] = QLineEdit()
            sample.setReadOnly(True)
            sample.setObjectName("source")
            sample.setAccessibleName(key + " 첫 데이터")
            form.addWidget(sample, r, 2)
            field.currentIndexChanged.connect(self.refresh)
        self.level_names = label("", "muted")
        self.level_names.setMinimumWidth(0)
        self.level_names.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        form.addWidget(self.level_names, 3, 1)
        form.addWidget(self.common, 7, 1)
        main.addStretch()
        self.note = label("", "error")
        self.note.setWordWrap(True)
        main.addWidget(self.note)
        for c in (self.mode, self.path_type, self.separator):
            c.currentIndexChanged.connect(self.refresh)
        self.common.currentTextChanged.connect(self.refresh)
        self.header.valueChanged.connect(self.detect)
        self.sheet.currentTextChanged.connect(self.switch)
        self.sheet.itemChanged.connect(self.tick)
        self.sheet.setCurrentRow(list(sheets).index(best))

    def switch(self, name):
        if not name:
            return
        self.active = name
        self.fill(self.layouts[name])

    def tick(self, item):
        if item.checkState() == CHECKED:
            self.sheet.setCurrentItem(item)
        self.refresh()

    def detect(self):
        if not self.loading:
            self.fill(Layout.detect(self.sheets[self.active], self.uris[self.active], self.header.value()-1))

    def fill(self, spec):
        self.loading = True
        self.note.clear()
        rows = self.sheets[self.active]
        self.header.setRange(1, len(rows))
        self.header.setValue(spec.header+1)
        self.headers = rows[spec.header]
        titles = names(self.headers)
        for k, field in self.columns.items():
            field.clear()
            field.addItem("지정 안 함")
            field.addItems(titles)
            field.setCurrentIndex(spec.columns.get(k, -1) + 1)
            field.view().setMinimumWidth(min(480, max(245, max(
                (field.fontMetrics().horizontalAdvance(t)+40 for t in titles), default=0))))
        self.mode.setCurrentIndex(spec.mode)
        self.common.setCurrentText(spec.common)
        self.path_type.setCurrentIndex(int(spec.split))
        self.levels = spec.levels
        self.separator.setCurrentIndex(spec.separator)
        self.loading = False
        self.refresh()

    def edit_levels(self):
        dlg = Levels(self, self.headers, self.levels)
        if dlg.exec():
            self.levels = dlg.selected()
            self.refresh()
        dlg.deleteLater()

    def refresh(self, *_):
        if self.loading:
            return
        self.note.clear()
        active = self.active
        fields = {k: c.currentIndex()-1 for k, c in self.columns.items() if c.currentIndex() > 0}
        split = self.path_type.currentIndex() == 1
        mode = self.mode.currentIndex()
        spec = self.layouts[active] = Layout(self.header.value()-1, fields, self.levels, split,
                                             self.separator.currentIndex(), mode, self.common.currentText().strip())
        self.columns["uri"].setVisible(mode == 1)
        self.common.setVisible(mode == 0)
        self.uri_hint.setText(("시트의 모든 태그에 적용", "행마다 해당 열의 URI 사용", "일치하는 주소를 확인한 뒤 적용")[mode])
        self.level_names.setVisible(split)
        self.level_button.setVisible(split)
        self.columns["path"].setVisible(not split)
        self.separator.setVisible(not split)
        self.sep_label.setVisible(not split)
        letters = " › ".join(get_column_letter(i+1) for i in self.levels)
        self.level_names.setText(letters or "경로 열을 선택하세요")
        self.level_names.setToolTip(" › ".join(self.headers[i] for i in self.levels))
        plan = spec.plan(active, self.sheets[active], False)
        first = next(plan.entries(), None)
        values = first[1] if first else {}
        for k, field in self.preview.items():
            value = values.get(k) or "—"
            field.setText(value)
            field.setCursorPosition(0)
            field.setToolTip(value)
        row = f"{first[0]}행 미리보기" if first else "데이터 없음"
        state = "" if self.sheet.currentItem().checkState() == CHECKED else "    ·    대조 제외"
        count = sum(self.sheet.item(i).checkState() == CHECKED for i in range(self.sheet.count()))
        self.name.setText(f"{active}    ·    {row}{state}")
        self.selection_title.setText(f"대조할 시트  ({count}/{self.sheet.count()})")
        if mode == 2:
            self.preview["uri"].setText("미지정")
        elif mode == 0 and spec.common and spec.common == self.uris[self.active]:
            self.preview["uri"].setText("정의서에서 읽은 공통 URI")

    def plans(self):
        plans = []
        for i, name in enumerate(self.sheets):
            if self.sheet.item(i).checkState() == CHECKED:
                plans.append(self.layouts[name].plan(name, self.sheets[name]))
        if not plans:
            raise ValueError("대조할 시트를 하나 이상 체크하세요.")
        return plans

    def save_layout(self):
        try:
            spec = self.layouts[self.active]
            spec.plan(self.active, self.sheets[self.active]).validate()
            data = spec.export(self.headers)
            path, _ = QFileDialog.getSaveFileName(self, "현재 시트의 열 설정 저장", "태그정의서.columns.json", "열 설정 (*.columns.json)")
            if path:
                Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
        except (OSError, ValueError) as exc:
            self.note.setText(str(exc))

    def load_layout(self):
        path, _ = QFileDialog.getOpenFileName(self, "현재 시트에 적용할 열 설정", "", "열 설정 (*.columns.json)")
        if not path:
            return
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
            spec = Layout.restore(data, self.headers, self.header.value()-1, self.uris[self.active])
            spec.plan(self.active, self.sheets[self.active], False).validate()
            self.fill(spec)
        except (OSError, ValueError, RecursionError) as exc:
            self.note.setText(str(exc))
