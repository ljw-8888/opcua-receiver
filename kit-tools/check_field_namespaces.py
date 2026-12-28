"""Exercise ambiguous NodeIds on an isolated loopback server with two namespace URIs.

    python kit-tools/check_field_namespaces.py 복수_URI_태그_정의서.xlsx NEW_OUTPUT_DIRECTORY
"""
import argparse
import asyncio
from contextlib import closing
import logging
import os
from pathlib import Path
import socket
import tempfile
from unittest.mock import patch

from check_field_workflow import (
    QApplication, QFileDialog, QSettings, QTimer, capture, click, close_receiver,
    connect, open_file, rx, tr, until,
)
from asyncua import Server, ua

URIS = ("urn:demo:mr", "urn:demo:lng")


async def test(book, out):
    with closing(socket.socket()) as sock:
        sock.bind(("127.0.0.1", 0))
        endpoint = f"opc.tcp://127.0.0.1:{sock.getsockname()[1]}"
    server = Server()
    await server.init()
    server.set_endpoint(endpoint)
    groups = [await server.register_namespace(uri) for uri in URIS]
    parent = server.nodes.objects
    for name in ("D07", "C31", "R042"):
        parent = await parent.add_folder(ua.NodeId(name, groups[0]), name)
    for i, ns in enumerate(groups):
        for j, (code, node) in enumerate((("X17", 32041), ("X23", 32087))):
            await parent.add_variable(ua.NodeId(node, ns), ua.QualifiedName(code, ns), float(i*10+j))
    path = out / "two-namespaces.usda"

    def confirm(d):
        f = d.form
        assert f.mode.currentIndex() == 1 and f.levels == (0, 1, 2)
        layout = out / "demo.columns.json"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(layout), "")):
            f.save_layout()
        assert layout.is_file()
        f.mode.setCurrentIndex(2)
        click(d.run)
        assert not d.apply.isEnabled()
        assert [m.category for m in d.matches if m.line] == ["확인 필요"] * 4
        capture(d, out / "ambiguous.png")
        errors = []

        def choose():
            modal = QApplication.activeModalWidget()
            try:
                assert modal.tree.topLevelItemCount() == 2
                assert not modal.ok.isEnabled()
                pick = next(modal.tree.topLevelItem(j) for j in range(2)
                            if modal.tree.topLevelItem(j).text(3) == URIS[0])
                modal.tree.setCurrentItem(pick)
                capture(modal, out / "choose.png")
                click(modal.ok)
            except Exception as exc:
                errors.append(exc)
                modal.reject()

        QTimer.singleShot(100, choose)
        click(d.pick)
        if errors:
            raise errors[0]
        assert d.accept_count == 1 and d.matches[0].category == "직접 지정"
        click(d.reset_pick)
        assert not d.apply.isEnabled()
        click(d.back)
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(layout), "")):
            f.load_layout()
        assert f.mode.currentIndex() == 1
        click(d.run)
        assert d.accept_count == 4 and all(m.category == "일치" for m in d.matches)
        print("URI missing: 4 blocked, 1 selected and undone. URI column:", d.summary.text())
        capture(d, out / "namespaces.png")
        click(d.apply)

    async with server:
        panel, runner = await connect(endpoint)
        editor = None
        try:
            root = panel.groups.topLevelItem(0)
            area = next(root.child(i) for i in range(root.childCount()) if root.child(i).text(0) == "D07")
            panel.groups.setCurrentItem(area)
            await asyncio.sleep(.3)
            await until(lambda: not panel.busy)
            click(panel.scan_button)
            await asyncio.sleep(.2)
            await until(lambda: not panel.busy)
            print(panel.scope.text())
            assert len(panel.displayed_keys()) == 4
            click(panel.controls["select_visible"])
            panel.fields["format"].setCurrentText(rx.USDA)
            panel.fields[panel.file_key].setText(str(path))
            await asyncio.sleep(.3)
            click(panel.controls["start"])
            await until(lambda: path.exists() and len(panel.receiver.samples) == 4)
            await until(lambda: all(item.text(2) for item in panel.items.values() if not item.isHidden()))
            assert panel.tree.columnCount() == 8
            assert {item.text(7) for item in panel.items.values() if not item.isHidden()} == set(URIS)
            capture(panel, out / "mixed-receiver.png")
            tr.configure(QApplication.instance())
            editor = tr.Translator()
            editor.show()
            open_file(editor.open_usda, path)
            await until(lambda: editor.snapshot and editor.status == "Live")
            assert editor.table.columnCount() == 10
            assert all(item.text(9) == key[1] for key, item in editor.items.items())
            open_file(editor.definition_button, book, confirm)
            assert len(editor.rules) == len(editor.rows) == 4
            editor.tabs.setCurrentIndex(1)
            assert all(item.text(9) == key[1] for key, item in editor.items.items())
            for key, row in editor.rows.items():
                i = URIS.index(key[1])
                j = int(key[2] == "i=32087")
                print(key[1:], row.target, row.quantity, row.value, row.unit)
                assert row.value == 10*i+j and row.target == f"Stream {10*i+1}"
                assert row.quantity == ("Temperature" if j else "Pressure")
                assert row.unit == ("degC" if j else "barG")
            capture(editor, out / "mixed-results.png")
            click(panel.controls["pause_receiving"])
            await until(lambda: editor.status == "Stopped")
            print("PASS: 2 URIs, 2 repeated identifiers, four separate results including zero")
        finally:
            if editor:
                editor.hide()
                editor.pool.shutdown(wait=True)
            await close_receiver(panel, runner)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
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
        asyncio.run(test(args.definition.resolve(), args.output.resolve()))
