"""Opt-in Windows Equipment Code GUI check. Use a new output directory each time."""
import asyncio
from collections import Counter
from contextlib import closing
import json
import os
from pathlib import Path
import sys
import time
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
import main as b
from openpyxl import load_workbook

sys.path.append(str(Path(__file__).resolve().parents[1] / "kit-tools"))
from check_field_workflow import open_file, save, click, capture, NAMES
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QApplication


def check_measurements(measurements, snapshot, expected):
    assert len(measurements) == len(expected)
    assert {m.identifier for m in measurements} == set(expected)
    assert len({(m.target, m.quantity) for m in measurements}) == len(expected)
    for m in measurements:
        key = snapshot.source, m.namespace_uri, m.identifier
        tag = snapshot.tags[key]
        row = expected[m.identifier]
        assert (m.target, m.quantity, m.status, m.quality) == (row[4], NAMES[row[5]], "Live", "Good")
        assert m.unit == ("%" if row[6] == "fraction" else row[6])
        assert m.value == tag.value * (100 if row[6] == "fraction" else 1)
        assert m.received_at == tag.received_at


def check_updates(panel, expected):
    # Only compare data captured in the same publication, even while new values arrive.
    previous = None
    for _ in range(4):
        wait(lambda: panel.receiver.frame and panel.receiver.frame.measurements != previous, 8)
        frame = panel.receiver.frame
        check_measurements(frame.measurements, frame.snapshot, expected)
        assert not hasattr(frame, "raw")
        previous = frame.measurements
    print("Live updates checked", len(expected) * 4)


def pump(duration):
    deadline = time.monotonic() + duration
    while time.monotonic() < deadline:
        app.processEvents()
        loop.call_soon(loop.stop)
        loop.run_forever()
        panel.tick()
        time.sleep(.01)


def wait(condition, seconds=25):
    until = time.monotonic() + seconds
    while not condition():
        if time.monotonic() >= until:
            raise TimeoutError((panel.state.text(), panel.note.text(), panel.editor.live.text(),
                                panel.nav.currentIndex()))
        pump(.05)


def exercise(p, endpoint, book, out):
    assert [p.nav.tabText(i) for i in range(p.nav.count())] == ["서버 연결", "수신 태그", "태그 매핑", "변환 결과"]
    assert not {"format", "file", "usda_file", "seconds", "usda_seconds"}.intersection(p.fields)
    assert not {"start", "stop", "pick_file"}.intersection(p.controls)
    assert not hasattr(p, "recording") and not hasattr(p, "preview")
    assert not hasattr(p.editor, "watcher") and not hasattr(p.editor, "open_usda")
    with closing(load_workbook(book, read_only=True)) as wb:
        expected = {row[2]: row for row in list(wb["태그 정의"].values)[1:]}
    n = len(expected)
    view = p.subscription
    assert not view.toggle.isChecked() and not view.body.isVisible() and not view.details.isVisible()
    click(view.toggle)
    assert [cell.text() for cell in view.requested] == ["200 ms", "250 ms", "1"]
    assert all(cell.text() == "—" for cell in view.applied) and not view.details.isEnabled()
    p.set_field("endpoint", endpoint)
    click(p.controls["connect"])
    wait(lambda: p.groups.topLevelItemCount() and p.groups.topLevelItem(0).childCount() and not p.busy)
    root = p.groups.topLevelItem(0)
    print("Connected", p.state.text(), [root.child(i).text(0) for i in range(root.childCount())])
    assert view.info is None
    branch = next(root.child(i) for i in range(root.childCount()) if root.child(i).text(0) == "D07")
    p.groups.setCurrentItem(branch)
    wait(lambda: not p.busy)
    click(p.scan_button)
    wait(lambda: not p.busy and len(p.displayed_keys()) == n)
    click(p.scan_button)
    wait(lambda: not p.busy and p.receiver.browse_note == "기존 조회 결과 사용")
    assert len(p.displayed_keys()) == n
    click(p.reload_branch)
    wait(lambda: not p.busy and "nodes" in p.receiver.browse_note)
    assert len(p.displayed_keys()) == n
    print("Cached branch and server refresh PASS")
    click(p.controls["select_visible"])
    wait(lambda: p.run_button.isEnabled(), 3)
    # Before the first subscription the catalog has paths but may not have units.
    p.nav.setCurrentIndex(p.SERVER)
    click(p.controls["disconnect"])
    wait(lambda: p.controls["connect"].isEnabled() and p.held is not None)
    assert len(p.held.selection["tags"]) == n and p.project_changed()
    click(p.controls["connect"])
    def restore():
        return next((btn for btn in p.findChildren(b.QPushButton)
                     if btn.isVisible() and btn.text() == "목록에 추가"), None)
    wait(restore)
    click(restore())
    wait(lambda: len(p.chosen) == n and p.run_button.isEnabled())
    print("Reopened uncommitted selection before first subscription PASS")
    click(p.run_button)
    e = p.editor
    wait(lambda: len(e.rows) == n and all(s.quality == "Good" for s in e.snapshot.tags.values()))
    print("Received", p.state.text(), p.scope.text())
    assert not view.isVisible() and view.dialog is None
    capture(p, out / "tags.png")
    p.nav.setCurrentIndex(p.SERVER)
    assert not view.toggle.isChecked()
    click(view.toggle)
    wait(lambda: view.info and view.info.count == n)
    initial_info = view.info
    assert [cell.text() for cell in view.applied] == list(view.info.summary())
    assert all(i.sampling is not None and i.queue is not None for i in view.info.items)
    print("Applied", view.info.summary(), view.count.text())
    capture(p, out / "subscription.png")
    click(view.details)
    dialog = view.dialog
    assert dialog.table.topLevelItemCount() == n
    dialog.search.setText("i=32041")
    assert sum(not dialog.table.topLevelItem(i).isHidden() for i in range(n)) == 1
    dialog.search.clear()
    capture(dialog, out / "subscription-tags.png")
    click(view.toggle)
    assert not dialog.isVisible() and not view.body.isVisible()
    capture(p, out / "subscription-closed.png")
    p.nav.setCurrentIndex(p.MAPPING)
    assert not e.rules and all(m.status == "Unmapped" for m in p.get_latest_measurements())
    blank, edited = out/"blank.xlsx", out/"filled.xlsx"
    save(e, e.template_button, blank)
    with closing(load_workbook(blank)) as wb:
        sheet = wb["태그 매핑"]
        assert sheet.max_row == n+1
        for cells in list(sheet.rows)[1:]:
            row = expected[cells[8].value]
            assert cells[0].value == "/".join(row[0].split(" / ")[1:])
            assert cells[1].value == row[1]
            cells[2].value, cells[3].value, cells[4].value = row[6], row[4], NAMES[row[5]]
            if row[6] == "fraction":
                cells[5].value = "%"
        wb.save(edited)

    def approve(dialog):
        assert len(dialog.selected()) == n
        click(next(btn for btn in dialog.findChildren(b.QPushButton) if btn.text() == "매핑 적용"))

    open_file(e.import_button, edited, approve)
    assert len(e.rules) == n
    e.table.setCurrentItem(e.items[next(k for k in e.items if k[2] == "i=32041")])
    capture(p, out/"mapping.png")
    e.table.clearSelection()
    p.nav.setCurrentIndex(p.RESULTS)
    pump(.2)
    measurements = p.get_latest_measurements()
    print("Mapped", Counter(m.status for m in measurements))
    check_measurements(tuple(e.rows.values()), e.snapshot, expected)
    assert not list(out.glob("*.usda"))
    pump(1.15)
    assert "PC 수신" in e.timing.text() and "변환" in e.timing.text()
    wait(lambda: "송신 → 결과 표" in e.timing.text(), 6)
    assert p.receiver.worker.clock.current
    assert not hasattr(p, "clock_info")
    assert not any(word in e.timing.text() + e.timing.toolTip() for word in ("시계", "보정"))
    assert "송신 → PC 수신" in e.timing.text() and "PC 기록 (KST)" in e.timing.toolTip()
    print("Clock comparison", p.receiver.clock_message, e.timing.text())
    capture(p, out/"results.png")
    p.save_diagnostics(out/"diagnostics.txt")
    text = (out/"diagnostics.txt").read_text(encoding="utf-8-sig")
    assert "수신 → 변환" in text and "송신 → 변환 (보정)" in text and "송신 → 결과 표" in text
    assert "구독 요청값  샘플링 200 ms  발행 250 ms  큐 1개" in text
    assert all(line in text for line in initial_info.diagnostics())
    previous = p.get_latest_measurements()
    # Do not pump Qt or its asyncio loop. The UA thread must still publish.
    time.sleep(2.2)
    assert previous != p.get_latest_measurements()
    print("No GUI event processing, conversion live")
    pump(.2)
    save(e, e.export_all, out/"values.xlsx")
    with closing(load_workbook(out/"values.xlsx", read_only=True)) as wb:
        rows = list(wb["변환 결과"].values)[1:]
        assert len(rows) == n and {r[11] for r in rows} == set(expected)
        assert all(r[5:7] == ("Live", "Good") for r in rows)
        assert all((r[0], r[1]) == (expected[r[11]][4], NAMES[expected[r[11]][5]]) for r in rows)
    print("Results Excel PASS", n)
    with patch.object(e, "save_path", return_value=out/"mapping.json"):
        e.save_current()
    assert (out/"mapping.json").exists()
    mapped = json.loads((out/"mapping.json").read_text(encoding="utf-8"))
    assert all(row["original"]["paths"] for row in mapped["rules"])
    p.nav.setCurrentIndex(p.MAPPING)
    click(e.undo_button)
    assert not e.rules
    def approve_json(dialog):
        click(next(btn for btn in dialog.findChildren(b.QPushButton) if btn.text()=="불러오기"))
    open_file(e.open_json, out/"mapping.json", approve_json)
    assert len(e.rules) == n
    print("Re-applied saved JSON", len(e.rules))
    project = out/"project.json"
    with patch.object(b.QFileDialog, "getSaveFileName", return_value=(str(project),"")):
        click(p.save_project)
    wait(project.exists, 6)
    assert "password" not in project.read_text("utf-8").lower()
    assert e.mapping_path == (out/"mapping.json").resolve()
    key = next(k for k in e.items if k[2]=="i=32041")
    e.table.setCurrentItem(e.items[key])
    e.inputs[3].setText("확인용 설명")
    click(e.apply_button)
    assert e.dirty
    with patch.object(b.QFileDialog, "getSaveFileName", return_value=(str(out/"copy.json"),"")):
        click(p.save_project)
    wait(lambda: (out/"copy.json").exists())
    assert e.dirty and "내보내기 전" in e.map_name.text()
    assert b.load_project(out/"copy.json").rules[key].description == "확인용 설명"
    assert b.tr.read_rules(out/"mapping.json")[1][key].description != "확인용 설명"
    click(e.undo_button)
    wait(lambda: p.receiver.frame and not e.dirty)
    assert "변경됨" in e.map_name.text()
    print("Separate project and mapping baselines PASS")
    check_updates(p, expected)
    assert p.get_latest_measurements() != measurements
    assert not list(out.rglob("*.usda"))
    assert {f.name for f in out.rglob("*.xlsx")} == {"blank.xlsx", "filled.xlsx", "values.xlsx"}
    assert not {"pxr", "latest_usda", "latest_excel", "saved_preview"}.intersection(sys.modules)
    print("Memory-only reception PASS")
    click(p.controls["pause_receiving"])
    wait(lambda: not p.get_latest_measurements())
    wait(lambda: view.info is None)
    assert not view.details.isEnabled() and all(cell.text() == "—" for cell in view.applied)
    wait(lambda: p.run_button.isEnabled(), 3)
    click(p.run_button)
    wait(lambda: len(p.get_latest_measurements()) == n and all(m.status=="Live" for m in p.get_latest_measurements()))
    p.nav.setCurrentIndex(p.SERVER)
    assert view.info is not initial_info and view.info.count == n
    click(p.controls["disconnect"])
    wait(lambda: p.controls["connect"].isEnabled() and not p.get_latest_measurements())
    assert not p.receiver.clock_message
    assert view.info is None
    pump(.3)
    assert p.save_project.isEnabled() and p.project_changed()
    def discard(dialog):
        assert dialog.windowTitle() == "프로젝트 변경 사항"
        click(next(btn for btn in dialog.buttons() if btn.text() == "저장 안 함"))
    open_file(p.open_project, project, discard)
    assert p.get("endpoint") == endpoint and len(e.rules) == n
    click(p.controls["connect"])
    wait(lambda: any(btn.isVisible() and btn.text()=="목록에 추가" for btn in p.findChildren(b.QPushButton)))
    click(next(btn for btn in p.findChildren(b.QPushButton) if btn.isVisible() and btn.text()=="목록에 추가"))
    wait(lambda: len(p.chosen)==n)
    wait(lambda: p.run_button.isEnabled(), 3)
    click(p.run_button)
    wait(lambda: len(p.get_latest_measurements())==n and all(m.status=="Live" for m in p.get_latest_measurements()))
    wait(lambda: p.receiver.worker.clock.current is not None)
    print("Restart clock", p.receiver.clock_message)
    wait(lambda: view.info and view.info.count == n)
    print("Restored subscription", view.info.summary())
    print("Restart and project restore PASS", len(p.chosen), len(e.rules))
    review_workflow(p, out)


def review_workflow(p, out):
    """Regressions from the operator review. All writes go to the test folder."""
    e = p.editor
    assert not p.project_changed()
    p.resize(1093, 615)
    p.nav.setCurrentIndex(p.MAPPING)
    pump(.25)
    capture(p, out/"compact.png")
    assert not e.editor.isVisible()
    key = next(k for k in e.items if k[2] == "i=32041")

    def compare_legacy(dialog):
        counts = Counter(dialog.table.topLevelItem(i).text(0)
                         for i in range(dialog.table.topLevelItemCount()))
        assert counts["누락"] == counts["추가"] == 34, counts
        capture(dialog, out/"compare-server.png")
        dialog.kind.setCurrentText("누락")
        dialog.search.setText("MassFlow")
        assert sum(not dialog.table.topLevelItem(i).isHidden()
                   for i in range(dialog.table.topLevelItemCount())) == 13
        dialog.accept()
    old = Path(__file__).resolve().parents[1]/"translator"/"test-server"/"test-server-mapping.json"
    open_file(e.compare, old, compare_legacy)
    assert not p.project_changed()
    print("Read-only comparison against legacy server PASS")

    def enter(field, text):
        field.setFocus()
        field.selectAll()
        if text:
            field.insert(text)
        else:
            field.backspace()
        pump(.1)

    e.table.setCurrentItem(e.items[key])
    assert e.editor.isVisible()
    enter(e.inputs[1], "Pressure2")
    assert e.form_dirty and p.project_changed()
    enter(e.inputs[1], "Pressure")
    assert not e.form_dirty and not p.project_changed()
    enter(e.inputs[2], "")
    enter(e.input_unit, "")
    click(e.apply_button)
    wait(lambda: e.rows[key].status == "Unit unknown")
    p.nav.setCurrentIndex(p.RESULTS)
    e.search.setText("X17")
    pump(.25)
    assert "숨김 1개" in e.found.text()
    e.search.setText("i=32041")
    pump(.3)
    assert e.more.isVisible() and "확인 필요 1개" in e.more.text()
    capture(p, out/"hidden.png")
    click(e.more)
    assert not e.items[key].isHidden()
    e.summary.linkActivated.emit("확인 필요")
    assert e.filter.currentText() == "확인 필요" and not e.search.text()
    pump(.2)
    capture(p, out/"unit.png")
    assert e.table.columnWidth(4) >= 104
    e.summary.linkActivated.emit("전체 상태")
    p.nav.setCurrentIndex(p.MAPPING)
    click(e.undo_button)
    wait(lambda: e.rows[key].status == "Live")
    print("Draft reset, hidden matches, status links PASS", p.size().toTuple())

    e.table.setCurrentItem(e.items[key])
    enter(e.inputs[1], "Line Pressure")
    click(p.controls["pause_receiving"])
    wait(lambda: not p.get_latest_measurements() and e.holding)
    assert e.form_dirty and e.inputs[1].text() == "Line Pressure"
    capture(p, out/"draft.png")
    click(e.apply_button)
    wait(lambda: not e.holding and p.run_button.isEnabled())
    assert e.rules[key].quantity == "Line Pressure"
    click(p.run_button)
    wait(lambda: len(e.rows) == 112 and e.rows[key].status == "Live")
    p.nav.setCurrentIndex(p.MAPPING)
    pump(.2)
    assert e.rows[key].quantity == "Line Pressure"

    def show_comparison(dialog):
        assert dialog.table.topLevelItemCount() == 1
        assert dialog.table.topLevelItem(0).text(0) == "명칭 변경"
        capture(dialog, out/"compare.png")
        dialog.accept()
    open_file(e.compare, out/"project.json", show_comparison)
    assert e.rules[key].quantity == "Line Pressure"
    def inspect_excel(dialog):
        assert dialog.compare.isVisible() and "명칭 변경 1개" in dialog.compare.text()
        capture(dialog, out/"changed-excel.png")
        click(dialog.clear_visible)
        assert not dialog.compare.isVisible()
        dialog.reject()
    open_file(e.import_button, out/"filled.xlsx", inspect_excel)
    assert e.rules[key].quantity == "Line Pressure"
    with patch.object(e, "save_path", return_value=out/"revision.json"):
        click(e.save_json)
    with patch.object(e, "save_path", return_value=None) as choose_again:
        click(e.save_json)
        choose_again.assert_called_once()
    assert p.project_changed() and not e.dirty
    print("Stop during edit, comparison, explicit JSON destination PASS")

    p.nav.setCurrentIndex(p.RESULTS)
    pump(.2)
    p.receiver.loop.call_soon_threadsafe(p.receiver.worker.client.disconnect_socket)
    wait(lambda: p.receiver.state == "Reconnecting" and len(p.get_latest_measurements()) == 112)
    assert all(m.status == "Reconnecting" and m.value is None for m in p.get_latest_measurements())
    wait(lambda: p.receiver.connections >= 2 and sum(m.status == "Live" for m in p.get_latest_measurements()) == 112, 22)
    assert e.rules[key].quantity == "Line Pressure"
    print("Interrupted client, invalidated values and live recovery PASS")

    click(p.controls["pause_receiving"])
    wait(lambda: p.run_button.isEnabled())
    click(p.chosen_view)
    pump(.15)
    p.search.setText("i=32041")
    wait(lambda: len(p.displayed_keys()) == 1)
    click(p.controls["deselect_visible"])
    wait(lambda: len(p.chosen) == 111)
    p.search.clear()
    p.nav.setCurrentIndex(p.SERVER)
    p.resize(1350, 810)
    pump(.3)
    assert "변경됨" in p.project_info.text() and "태그 111개" in p.project_info.toolTip()
    click(p.controls["disconnect"])
    wait(lambda: p.controls["connect"].isEnabled())
    assert p.save_project.isEnabled() and p.project_changed()
    assert p.held and len(p.held.selection["tags"]) == 111
    capture(p, out/"offline.png")
    def answer(label):
        box = QApplication.activeModalWidget()
        click(next(btn for btn in box.buttons() if btn.text() == label))
    QTimer.singleShot(80, lambda: answer("취소"))
    assert not p.close() and not p.closed
    with patch.object(b.QFileDialog, "getSaveFileName", return_value=(str(out/"offline.json"), "")):
        click(p.save_project)
    wait(lambda: (out/"offline.json").exists())
    offline = b.load_project(out/"offline.json")
    assert len(offline.selection["tags"]) == 111 and len(offline.rules) == 112
    assert offline.rules[key].quantity == "Line Pressure"
    assert not p.project_changed()
    click(p.controls["connect"])
    def add():
        return next((btn for btn in p.findChildren(b.QPushButton) if btn.isVisible() and btn.text()=="목록에 추가"), None)
    wait(add)
    click(add())
    wait(lambda: len(p.chosen) == 111 and p.run_button.isEnabled())
    assert not p.project_changed()
    click(p.run_button)
    wait(lambda: sum(m.status == "Live" for m in p.get_latest_measurements()) == 111)
    assert not any(m.identifier == key[2] for m in p.get_latest_measurements())
    print("Offline save, cancel close, restore 111 selected / 112 rules PASS")


if __name__ == "__main__":
    endpoint, book, folder = sys.argv[1:]
    out = Path(folder).resolve()
    out.mkdir(parents=True)
    app = b.QApplication([])
    b.configure(app, out/"isolated")
    loop = asyncio.new_event_loop()
    panel = b.Bridge(loop)
    assert panel.windowTitle() == "OPC UA Data Bridge"
    panel.show()
    try:
        pump(.15)
        exercise(panel, endpoint, book, out)
    finally:
        print("Last state",panel.note.text(),len(panel.editor.rows))
        capture(panel, out/"final.png")
        loop.run_until_complete(panel.shutdown())
        loop.close()
