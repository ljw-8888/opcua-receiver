"""Check the standard Excel workflow against a live, isolated OPC UA server.

    python kit-tools/check_mapping_excel.py NEW_OUTPUT_DIRECTORY

Qt runs offscreen. The test drives the UI and fills the editable Excel cells. No server identity or mapping is patched into either app.
"""
import argparse
import asyncio
import logging
import os
import socket
import tempfile
from contextlib import closing
from pathlib import Path

from asyncua import Server, ua
from openpyxl import load_workbook
from check_field_workflow import (
    QApplication, QSettings, QPushButton, capture, click, close_receiver,
    connect, open_file, rx, save, tr, until,
)

# Path labels are deliberately independent of the Excel writer's implementation.
URI = "urn:demo:plant"
OTHER = "urn:demo:plant:second"
DATA = (
    ("D07",                  URI, 101, "X17", "Stream 1", "Pressure", "barG", 0.0),
    ("D07/C31",              URI, 102, "X17", "Stream 2", "Pressure", "barG", 1.2),
    ("D07/C31/R042",         URI, 103, "X17", "Stream 3", "Pressure", "barG", 3.5),
    ("D07/C31/R042",       OTHER, 103, "X17", "Stream 4", "Pressure", "barG", 4.5),
    ("D07/A01/P02/L09/V32", URI, 104, "X23", "Tank 1", "Temperature", "degC", -3.0),
    ("D07/A01/P02/L09/V32/S03/M04/E05", URI, 105, "X74", "Tank 1", "Level", "fraction", .25),
    ("D07/Line%2F01/Zone.1", URI, 106, "X52", "Stream 5", "Velocity", "m/s", 2.0),
    ("D07/Line/01/Zone.1",   URI, 107, "X52", "Stream 6", "Velocity", "m/s", 8.0),
)


async def create_server():
    with closing(socket.socket()) as sock:
        sock.bind(("127.0.0.1", 0))
        endpoint = f"opc.tcp://127.0.0.1:{sock.getsockname()[1]}"
    server = Server()
    await server.init()
    server.set_endpoint(endpoint)
    ns = {uri: await server.register_namespace(uri) for uri in (URI, OTHER)}
    parents = {(): server.nodes.objects}
    nodes = {}
    for path, uri, number, code, _, _, _, value in DATA:
        prefix = ()
        for segment in path.split("/"):
            name = segment.replace("%2F", "/")
            child = (*prefix, name)
            if child not in parents:
                parents[child] = await parents[prefix].add_folder(ns[URI], name)
            prefix = child
        tag = await parents[prefix].add_variable(ua.NodeId(number, ns[uri]), ua.QualifiedName(code, ns[uri]), value)
        if number == 102:
            await tag.add_property(ns[uri], "Unit", "barG")
        nodes[uri, number] = tag
    return server, endpoint, nodes


def edit_workbook(blank, filled, endpoint):
    remaining = {(data[1], f"i={data[2]}"): data for data in DATA}
    with closing(load_workbook(blank)) as workbook:
        sheet = workbook["태그 매핑"]
        assert sheet.max_row == 1 + len(DATA)
        assert sheet.column_dimensions["L"].hidden and sheet.column_dimensions["M"].hidden
        for row in list(sheet.rows)[1:]:
            path, code, source, target, quantity, output, _, kind, node, uri, address = [c.value for c in row[:11]]
            p, _, n, label, asset, measure, unit, _ = remaining.pop((uri, node))
            assert (path, code, address, kind) == (p, label, endpoint, "Double")
            assert not any((target, quantity, output))
            if n == 103:
                assert row[1].comment and uri in row[1].comment.text
            if n == 102:
                assert source == "barG" and row[2].protection.locked
            else:
                assert not source and not row[2].protection.locked
                row[2].value = unit
            row[3].value = asset
            row[4].value = measure
            if unit == "fraction":
                row[5].value = "%"
        assert not remaining
        workbook.save(filled)


def apply_dialog(dialog):
    click(next(b for b in dialog.findChildren(QPushButton) if b.text() == "매핑 적용"))


async def test(out):
    server, endpoint, nodes = await create_server()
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
            assert len(panel.displayed_keys()) == len(DATA), panel.scope.text()
            click(panel.controls["select_visible"])
            path = out / "depths.usda"
            panel.fields["format"].setCurrentText(rx.USDA)
            panel.fields[panel.file_key].setText(str(path))
            await asyncio.sleep(.3)
            click(panel.controls["start"])
            await until(lambda: path.exists() and len(panel.receiver.samples) == len(DATA))
            tr.configure(QApplication.instance())
            editor = tr.Translator()
            editor.show()
            open_file(editor.open_usda, path)
            await until(lambda: editor.snapshot and editor.status == "Live")
            assert not editor.rules and len(editor.rows) == len(DATA)
            capture(editor, out / "before.png")
            blank, filled = out / "blank.xlsx", out / "filled.xlsx"
            editor.search.setText("X74")
            await asyncio.sleep(.15)
            assert sum(not i.isHidden() for i in editor.items.values()) == 1
            save(editor, editor.template_button, blank)
            edit_workbook(blank, filled, endpoint)
            print("Excel: 1 visible,", len(DATA), "exported, 1/2/3/4/5/8 parents, two namespaces")
            open_file(editor.import_button, filled, apply_dialog)
            assert len(editor.rules) == len(DATA) and not editor.search.text()
            editor.tabs.setCurrentIndex(1)
            for path_name, uri, n, code, asset, measure, unit, value in DATA:
                item = editor.rows[endpoint, uri, f"i={n}"]
                expected = (asset, measure, value, unit) if unit != "fraction" else (asset, measure, 25.0, "%")
                assert (item.target, item.quantity, item.value, item.unit) == expected, (item, expected)
                print(path_name, code, uri, item.target, item.quantity, item.value, item.unit)
            capture(editor, out / "after.png")
            save(editor, editor.save_json, out / "mapping.json")
            await nodes[URI, 103].write_value(8.75)
            await until(lambda: editor.rows[endpoint, URI, "i=103"].value == 8.75)
            assert editor.rows[endpoint, OTHER, "i=103"].value == 4.5
            click(panel.controls["pause_receiving"])
            await until(lambda: editor.status == "Stopped")
            assert editor.close()
            editor = tr.Translator()
            editor.show()
            open_file(editor.open_usda, path)
            await until(lambda: editor.snapshot and editor.status == "Stopped")
            open_file(editor.open_json, out / "mapping.json",
                      lambda d: click(next(b for b in d.findChildren(QPushButton) if b.text() == "불러오기")))
            assert len(editor.rules) == len(DATA)
            assert editor.rows[endpoint, URI, "i=103"].value == 8.75
            print("PASS: live change isolated to one URI, stopped USDA and mapping JSON reopened")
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
