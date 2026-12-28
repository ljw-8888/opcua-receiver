"""Opt-in Equipment Code acceptance check using only the two desktop GUIs.

    python kit-tools/check_field_workflow.py ENDPOINT DEFINITION.xlsx NEW_OUTPUT_DIRECTORY

No native desktop interaction. Supply file chooser answers in process, then
exercise regular app actions. Read the independent supplier sheet for assertions
only. Neither the input USDA nor either JSON is built by this test.
"""
import argparse
import asyncio
import logging
import math
import os
import sys
import tempfile
from collections import Counter
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from openpyxl import load_workbook
from PySide6.QtCore import QSettings, QTimer, Qt
from PySide6.QtWidgets import QApplication, QFileDialog, QLabel, QPushButton

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "translator"), str(ROOT / "opcua-test")]
from check_output import until
import receiver_gui as rx
import gui as tr

NAMES = {"압력": "Pressure", "온도": "Temperature", "질량 유량": "Mass Flow",
         "체적 유량": "Volume Flow", "유속": "Velocity", "밀도": "Density",
         "액상 비율": "Liquid Fraction", "기상 비율": "Vapor Fraction",
         "수위 비율": "Level Percent", "수위 높이": "Level Height"}


def click(button):
    assert button.isVisible() and button.isEnabled(), button.text()
    button.click()


def capture(widget, path):
    QApplication.processEvents()
    assert widget.grab().save(str(path))


def open_file(button, path, review=None):
    # Do not send input to the OS or invoke a native file dialog.
    errors = []

    def respond():
        modal = QApplication.activeModalWidget()
        try:
            assert modal
            review(modal)
        except Exception as exc:
            errors.append(exc)
            if modal:
                modal.reject()

    with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
        if review:
            QTimer.singleShot(150, respond)
        click(button)
    if errors:
        raise errors[0]


async def list_action(panel, action, path):
    def choose(dialog):
        dialog.fileSelected.emit(str(path))
        dialog.deleteLater()

    assert action.isEnabled()
    with patch.object(QFileDialog, "open", choose):
        action.trigger()
    await asyncio.sleep(.25)
    await until(lambda: not panel.busy)
    print(panel.note.text())


def save(editor, action, path):
    assert action.isEnabled()
    with patch.object(editor, "save_path", return_value=path):
        action.trigger() if hasattr(action, "trigger") else click(action)
    assert path.is_file(), path


async def connect(endpoint):
    panel = rx.Panel()
    panel.show()
    runner = asyncio.create_task(panel.run())
    try:
        panel.fields["endpoint"].setText(endpoint)
        await asyncio.sleep(.2)
        click(panel.controls["connect"])
        await until(lambda: panel.receiver.state == "Connected" and not panel.busy
                    and panel.groups.topLevelItemCount() and panel.groups.topLevelItem(0).childCount())
        print("Connected", panel.state.text())
        return panel, runner
    except BaseException:
        print(panel.note.text())
        panel.closed = True
        await runner
        raise


async def close_receiver(panel, runner):
    panel.closed = True
    await runner
    panel.hide()


async def test(endpoint, book, out):
    with closing(load_workbook(book, read_only=True)) as wb:
        guide = {r[1]: r[2] for r in wb["접속 및 단위"].values if len(r) >= 3}
        rows = list(wb["태그 정의"].values)[1:]
    expected = {r[2]: r for r in rows}
    assert len(expected) == len(rows)
    uri = guide["Namespace URI"]
    branch = guide["조회 시작 위치"].split("/")[-1].strip()
    selection = out / "receiver-tags.json"
    path = out / "telemetry.usda"
    mapping = out / "translator-mapping.json"
    pictures = out / "screens"
    pictures.mkdir()
    tests = {"R042 X17": 2, "D07/C31/R042/X17": 1,
             "Objects › D07 › C86 › R042 › X17": 1, "i=32041": 1}
    tests["Objects / D07 / C31 / R042"] = sum(r[0] == "Objects / D07 / C31 / R042" for r in rows)
    p, runner = await connect(endpoint)
    try:
        root = p.groups.topLevelItem(0)
        p.groups.setCurrentItem(root)
        click(p.scan_button)
        await asyncio.sleep(.2)
        async with asyncio.timeout(90):
            while p.busy:
                await asyncio.sleep(.1)
        total = len(p.displayed_keys())
        print("Objects", p.all_view.text(), p.scope.text())
        assert total >= len(rows)
        root = p.groups.topLevelItem(0)
        item = next(root.child(i) for i in range(root.childCount()) if root.child(i).text(0) == branch)
        p.groups.setCurrentItem(item)
        await asyncio.sleep(.3)
        await until(lambda: not p.busy)
        click(p.scan_button)
        await asyncio.sleep(.2)
        await until(lambda: not p.busy)
        print("Browse", p.scope.text(), p.note.text())
        assert f"({total:,})" in p.all_view.text()
        assert p.scope.text().startswith(f"현재 목록 {len(rows)}개")
        capture(p, pictures / "branch.png")
        assert len(p.displayed_keys()) == len(rows)
        for text, count in tests.items():
            p.search.setText(text)
            await asyncio.sleep(.15)
            print("Receiver search", text, len(p.displayed_keys()))
            assert len(p.displayed_keys()) == count
        p.search.clear()
        await asyncio.sleep(.2)
        click(p.controls["select_visible"])
        await until(lambda: len(p.chosen) == len(rows))
        await list_action(p, p.save_action, selection)
        assert selection.exists()
    finally:
        await close_receiver(p, runner)

    p, runner = await connect(endpoint)
    editor = None
    try:
        assert not p.chosen
        await list_action(p, p.load_action, selection)
        await until(QApplication.activeModalWidget)
        modal = QApplication.activeModalWidget()
        print("Restore", modal.text(), modal.informativeText())
        capture(modal, pictures / "restore.png")
        click(next(b for b in modal.buttons() if b.text() == "목록에 추가"))
        await until(lambda: len(p.chosen) == len(rows))
        p.fields["format"].setCurrentText(rx.USDA)
        p.fields[p.file_key].setText(str(path))
        await asyncio.sleep(.3)
        click(p.controls["start"])
        await until(lambda: p.receiver.subscription_count == len(rows) and path.exists()
                    and len(p.receiver.samples) == len(rows))
        await asyncio.sleep(1.5)
        print("Subscription", p.state.text(), p.note.text())
        p.search.setText("R042 X17")
        await asyncio.sleep(.3)
        capture(p, pictures / "receiver.png")
        p.search.clear()

        def confirm(d):
            form = d.form
            assert form.common.currentText() == uri
            assert form.sheet.currentItem().text() == "태그 정의"
            form.sheet.setCurrentRow(1)
            assert not d.apply.isEnabled()
            form.sheet.setCurrentRow(0)
            capture(d, pictures / "columns.png")
            node = form.columns["node"]
            old_index = node.currentIndex()
            node.setCurrentIndex(0)
            assert not d.apply.isEnabled()
            click(d.run)
            assert not d.apply.isEnabled() and all(m.category == "후보" for m in d.matches)
            click(d.back)
            node.setCurrentIndex(old_index)
            click(d.percent)
            click(d.run)
            assert d.apply.isEnabled()
            print("Percent", d.summary.text(), d.apply.text())
            assert Counter(m.category for m in d.matches) == {"일치": len(rows)}, [
                (m.line, m.reason) for m in d.matches if m.category != "일치"][:3]
            d.table.setCurrentItem(d.table.topLevelItem(next(i for i, r in enumerate(rows) if r[6] == "fraction")))
            capture(d, pictures / "definition.png")
            click(d.apply)

        def verify():
            assert len(editor.rules) == len(editor.rows) == len(expected)
            assert len({(m.target, m.quantity) for m in editor.rows.values()}) == len(rows)
            for address, m in editor.rows.items():
                assert address[:2] == (endpoint, uri)
                r = expected[address[2]]
                raw = editor.snapshot.tags[address]
                assert (m.target, m.quantity) == (r[4], NAMES[r[5]]), (m, r)
                assert not raw.unit and not raw.server_unit
                assert editor.rules[address].input_unit == r[6]
                assert [n.browse_name for n in raw.paths[0]] == r[0].split(" / ") + [r[1]]
                assert raw.data_type == r[7]
                assert m.status == "Live" and m.quality == "Good", (m, raw)
                assert m.unit == ("%" if r[6] == "fraction" else r[6])
                assert math.isclose(m.value, raw.value * (100 if r[6] == "fraction" else 1))
            return editor.snapshot.published_at

        tr.configure(QApplication.instance())
        editor = tr.Translator()
        editor.show()
        open_file(editor.open_usda, path)
        await until(lambda: editor.snapshot and editor.status == "Live")
        assert not editor.rules and len(editor.rows) == len(rows)
        print("USDA", Counter(m.status for m in editor.rows.values()))
        # Start with only the received USDA. The supplier file supplies meaning and
        # units, never a replacement for the addresses written by the receiver.
        capture(editor, pictures / "unmapped.png")
        blank, edited = out / "from-usda.xlsx", out / "edited.xlsx"
        save(editor, editor.template_button, blank)
        with closing(load_workbook(blank)) as wb:
            sheet = wb["태그 매핑"]
            assert sheet.max_row == len(rows) + 1
            for cells in list(sheet.rows)[1:]:
                address = cells[8].value
                row = expected[address]
                assert cells[0].value == "/".join(row[0].split(" / ")[1:])
                assert cells[1].value == row[1]
                assert cells[9].value == uri
                assert all(c.value is None for c in cells[2:7])
                cells[2].value, cells[3].value, cells[4].value = row[6], row[4], NAMES[row[5]]
                if row[6] == "fraction":
                    cells[5].value = "%"
            wb.save(edited)

        def approve_excel(dialog):
            capture(dialog, pictures / "standard-review.png")
            click(next(b for b in dialog.findChildren(QPushButton) if b.text() == "매핑 적용"))

        open_file(editor.import_button, edited, approve_excel)
        verify()
        editor.tabs.setCurrentIndex(1)
        capture(editor, pictures / "standard-results.png")
        editor.tabs.setCurrentIndex(0)
        print("PASS: USDA to standard Excel and back", len(editor.rules))
        click(editor.undo_button)
        assert not editor.rules
        split = book.with_name("계층별_태그_정의서.xlsx")
        if split.exists():
            def check_split(d):
                f = d.form
                for i in range(f.sheet.count()):
                    f.sheet.item(i).setCheckState(Qt.CheckState.Checked)
                f.sheet.setCurrentRow(1)
                assert f.header.value() == 3 and f.path_type.currentIndex() == f.mode.currentIndex() == 1
                capture(d, pictures / "split.png")
                click(d.percent)
                click(d.run)
                print("Multi-sheet", d.summary.text(), f.note.text())
                assert d.accept_count == len(rows) and all(m.category == "일치" for m in d.matches)
                capture(d, pictures / "joined.png")
                click(d.apply)
            open_file(editor.definition_button, split, check_split)
            verify()
            click(editor.undo_button)
            assert not editor.rules
        open_file(editor.definition_button, book, confirm)
        if not editor.rules:
            print([label.text() for label in editor.findChildren(QLabel) if label.isVisible()])
        verify()
        for text, count in tests.items():
            editor.search.setText(text)
            await asyncio.sleep(.15)
            hits = sum(not item.isHidden() for item in editor.items.values())
            print("Translator search", text, hits)
            assert hits == count
        editor.search.clear()
        await asyncio.sleep(.2)
        click(editor.undo_button)
        assert not editor.rules
        click(editor.redo_button)
        verify()
        save(editor, editor.save_json, mapping)
        save(editor, editor.template_button, out / "tag-mapping.xlsx")
        editor.table.setCurrentItem(editor.items[next(k for k in editor.items if k[2] == "i=32041")])
        capture(editor, pictures / "mapping.png")
        editor.tabs.setCurrentIndex(1)
        changed = set()
        last = verify()
        before = dict(editor.rows)
        # Measure the publication interval, not the age of a constant tag.
        writes, intervals, failures = [], [], []

        def advanced():
            status = p.save_status.text()
            if "실패" in status and (not failures or failures[-1] != status):
                failures.append(status)
                print("Writer", status)
            modified = path.stat().st_mtime_ns
            if not writes or writes[-1] != modified:
                writes.append(modified)
            return editor.snapshot and editor.snapshot.published_at > last

        for _ in range(30):
            await until(advanced)
            previous, last = last, verify()
            intervals.append(round((last - previous).total_seconds(), 3))
            changed.update(k for k, m in editor.rows.items() if m.value != before[k].value)
            print("Update", last, len(changed), "changed", Counter(m.status for m in editor.rows.values()))
        print("USDA file changes (s)", [round((b-a) / 1e9, 3) for a, b in zip(writes, writes[1:])])
        print("Observed publish intervals (s)", intervals)
        assert changed and not failures, failures
        editor.search.setText("R042 X17")
        await asyncio.sleep(.15)
        capture(editor, pictures / "branches.png")
        editor.search.clear()
        await asyncio.sleep(.15)
        verify()
        capture(editor, pictures / "converted.png")
        save(editor, editor.export_all, out / "measurements.xlsx")
        with closing(load_workbook(out / "measurements.xlsx", read_only=True)) as wb:
            values = list(wb.active.values)[1:]
            assert len(values) == len(rows)
            result = {(r[0], r[1]): r[2:4] for r in values}
            for m in editor.rows.values():
                value, unit = result[m.target, m.quantity]
                assert unit == m.unit and math.isclose(value, m.value)
        print("Excel", len(values), "rows", Counter(r[6] for r in rows))
        assert editor.close()
        editor = tr.Translator()
        editor.show()
        open_file(editor.open_usda, path)
        await until(lambda: editor.snapshot and editor.status == "Live")
        assert not editor.rules
        open_file(editor.open_json, mapping,
                  lambda d: click(next(b for b in d.findChildren(QPushButton) if b.text() == "불러오기")))
        verify()
        click(editor.pause_button)
        last = verify()
        await asyncio.sleep(1.6)
        assert editor.paused and last == editor.snapshot.published_at
        click(editor.pause_button)
        await until(lambda: editor.snapshot.published_at > last)
        verify()
        click(p.controls["pause_receiving"])
        await until(lambda: editor.status == "Stopped")
        assert "마지막 저장값" in editor.live.text()
        assert all(m.value is not None and m.status == "Saved" for m in editor.rows.values())
        assert all(m.value is None and m.status == "Stopped"
                   for m in tr.translate(editor.snapshot, editor.status, editor.rules))
        print("PASS: both JSON restores, fresh results, pause/resume, receiver stop", len(rows))
    finally:
        if editor:
            editor.hide()
            editor.pool.shutdown(wait=True)
        await close_receiver(p, runner)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("endpoint")
    parser.add_argument("definition", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    logging.basicConfig(level=logging.ERROR)
    args.output.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["LOCALAPPDATA"] = tmp
        QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, tmp)
        rx.CONFIG = Path(tmp) / "session.json"
        app = QApplication([])
        assert app.platformName() == "offscreen"
        app.setQuitOnLastWindowClosed(False)
        rx.configure_display(app)
        asyncio.run(test(args.endpoint, args.definition.resolve(), args.output.resolve()))
