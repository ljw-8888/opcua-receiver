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
from hd_usda_translator.telemetry import read_snapshot
from hd_usda_translator.measurements import translate
from receiver import address_key
from tag_files import apply_override
from openpyxl import load_workbook

sys.path.append(str(Path(__file__).resolve().parents[1] / "kit-tools"))
from check_field_workflow import open_file, save, click, capture, NAMES


def compare(panel, path, cycles):
    editor = panel.editor
    writer = b.rx.UsdaOutput(path, period=1)
    count = Counter()
    for _ in range(cycles):
        frame = panel.receiver.frame
        memory = frame.measurements
        rows = [row.copy() for row in frame.raw]
        for row in rows:
            apply_override(row, panel.active_manual.get(address_key(row["namespace_uri"], row["identifier"])))
        writer.save(panel.receiver.url, "Connected", True, rows)
        snapshot = read_snapshot(path)
        file_rows = translate(snapshot, "Live", editor.rules)
        assert memory == file_rows, [(a,b) for a,b in zip(memory,file_rows) if a != b][:2]
        assert all(snapshot.tags[key].paths == sample.paths for key, sample in frame.snapshot.tags.items())
        count.update(m.status for m in memory)
        pump(1.05)
    print("Equal", count)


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
                                panel.save_status.text(), panel.nav.currentIndex()))
        pump(.05)


def exercise(p, endpoint, book, out):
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
    print("Mapped", e.summary.text(), Counter(m.status for m in measurements))
    assert len(measurements) == n and len({(m.target,m.quantity) for m in measurements}) == n
    for key, m in e.rows.items():
        row = expected[key[2]]
        assert (m.target,m.quantity,m.status,m.quality) == (row[4],NAMES[row[5]],"Live","Good")
        assert m.unit == ("%" if row[6]=="fraction" else row[6])
        assert m.value == e.snapshot.tags[key].value * (100 if row[6]=="fraction" else 1)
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
    compare(p, out/"compare.usda", 4)
    assert p.get_latest_measurements() != measurements
    p.nav.setCurrentIndex(p.SAVE)
    p.set_field("format", b.rx.USDA)
    raw = out/"output.usda"
    p.set_field("usda_file", str(raw))
    click(p.controls["start"])
    wait(raw.exists)
    capture(p, out/"save.png")
    assert len(read_snapshot(raw).tags) == n
    stamp = raw.stat().st_mtime_ns
    wait(lambda: raw.stat().st_mtime_ns != stamp)
    click(p.controls["stop"])
    wait(lambda: not p.recording)
    assert not read_snapshot(raw).publishing
    before = p.get_latest_measurements()
    wait(lambda: before != p.get_latest_measurements())
    assert all(m.status == "Live" for m in p.get_latest_measurements())
    print("File stopped, conversion live")
    xlsx = out / "raw.xlsx"
    p.set_field("format", b.rx.EXCEL)
    p.set_field("seconds", "1")
    p.set_field("file", str(xlsx))
    click(p.controls["start"])
    wait(xlsx.exists, 8)
    stamp = xlsx.stat().st_mtime_ns
    wait(lambda: xlsx.stat().st_mtime_ns != stamp, 8)
    click(p.controls["stop"])
    wait(lambda: not p.recording)
    print("Excel periodic save PASS")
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
    open_file(p.open_project, project)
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
        print("Last state",panel.note.text(),panel.editor.summary.text())
        capture(panel, out/"final.png")
        loop.run_until_complete(panel.shutdown())
        loop.close()
