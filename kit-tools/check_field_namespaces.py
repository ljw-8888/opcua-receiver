"""Exercise ambiguous NodeIds on an isolated loopback server with two namespace URIs.

    python kit-tools/check_field_namespaces.py NEW_OUTPUT_DIRECTORY
"""
import argparse
import asyncio
from contextlib import closing
import logging
import os
from pathlib import Path
import socket
import tempfile
from openpyxl import load_workbook

from check_field_workflow import (
    QApplication, QSettings, capture, click, close_receiver, save,
    connect, open_file, rx, tr, until,
)
from asyncua import Server, ua

URIS = ("urn:demo:mr", "urn:demo:lng")


async def test(out):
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
        assert len(d.selected()) == 4
        d.search.setText(URIS[1])
        assert sum(not i.isHidden() for i in d.items.values()) == 2
        click(d.clear_visible)
        assert {key[1] for key in d.selected()} == {URIS[0]}
        click(d.select_visible)
        d.search.clear()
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
            blank, filled = out / "blank.xlsx", out / "filled.xlsx"
            save(editor, editor.template_button, blank)
            with closing(load_workbook(blank)) as excel:
                for row in list(excel.active.rows)[1:]:
                    is_temp = row[1].value == "X23"
                    assert row[1].comment and row[9].value in row[1].comment.text
                    row[2].value = "degC" if is_temp else "barG"
                    row[3].value = f"Stream {10 * URIS.index(row[9].value) + 1}"
                    row[4].value = "Temperature" if is_temp else "Pressure"
                excel.save(filled)
            open_file(editor.import_button, filled, confirm)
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
        asyncio.run(test(args.output.resolve()))
