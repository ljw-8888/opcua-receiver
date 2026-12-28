"""Headless receiver test with unrelated node IDs, repeated labels and a shared variable."""
import asyncio
import json
import os
import socket
import sys
import tempfile
from types import ModuleType
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "opcua-test"))

from asyncua import Server, ua
from openpyxl import load_workbook
from PySide6.QtWidgets import QApplication
from pxr import Sdf

import receiver_gui as gui
from check_output import until
from tag_files import check_selection, load_selection, manual_unit, save_selection
from latest_excel import save_latest
from latest_usda import UsdaOutput

# Load the real Kit session without importing omni.ui outside a running Kit app.
EXTS = Path(__file__).resolve().parents[1] / "exts"
pkg = ModuleType("receiver_test_package")
pkg.__path__ = [str(EXTS / "hd.opcua.receiver" / "hd_opcua_receiver")]
sys.modules[pkg.__name__] = pkg
from receiver_test_package.session import Session
sys.path.insert(0, str(EXTS / "hd.usda.translator"))
from hd_usda_translator.telemetry import SnapshotFile, read_snapshot

URI = "urn:catalog:fixture"


async def fixture(endpoint, count):
    server = Server()
    await server.init()
    server.set_endpoint(endpoint)
    ns = await server.register_namespace(URI)
    area = await server.nodes.objects.add_folder(ns, "공정 A")
    line = await area.add_folder(ns, "Line/01")
    for eq in range(count):
        machine = await line.add_object(ns, f"EQ_{eq+1:03}")
        for i in range(4):
            node = await machine.add_variable(ua.NodeId(30000 + eq * 4 + i, ns), f"A{i+1:03}", float(i))
            if eq == i == 0:
                shared = node
                await node.add_property(ns, "Unit", "barG")
            if eq == 0 and i == 1:
                await node.add_variable(ua.NodeId("raw/1", ns), "=A005", 100)
    alt = await area.add_folder(ns, "Group B")
    await alt.add_reference(shared, ua.ObjectIds.Organizes)
    loop = await alt.add_folder(ns, "Nested")
    await loop.add_reference(area, ua.ObjectIds.Organizes)
    return server


async def kit_session(directory, endpoint, records, expected):
    session = Session(directory / "kit.json")
    try:
        session.connect(endpoint, {})
        await until(lambda: session.receiver.state == "Connected")
        session.update_client()
        await session._scan
        assert not session.scan_error, session.scan_error
        assert expected <= session.catalog
        valid, overrides, missing, changed = await check_selection(session.receiver, records)
        assert valid == set(records) and not (missing or changed)
        session.choose(valid, True)
        session.overrides.update(overrides)
        path = directory / "kit.usda"
        await session.start(filename=str(path), seconds=.3)
        await until(lambda: path.exists() and all(s.state == "Current" for s in read_snapshot(path).tags.values()))
        assert len(read_snapshot(path).tags) == len(records)
        assert all(row["browse_paths"] != "[]" for row in session.snapshot())
        await session.pause()
        assert not session.receiver.selected
    finally:
        await session.disconnect()


def check_final_write(directory, endpoint, rows):
    path = directory / "locked.usda"
    writer = UsdaOutput(path, period=15)
    watch = SnapshotFile(path)
    writer.save(endpoint, "Connected", True, rows)
    assert watch.read().period_seconds == 15 and watch.read().publishing
    replace_file = os.replace
    attempts = 0

    def busy_once(src, dest):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise PermissionError("busy")
        replace_file(src, dest)

    with patch("latest_usda.os.replace", side_effect=busy_once):
        writer.save(endpoint, "Connected", True, rows)
    assert attempts == 2 and watch.read().publishing
    with patch("latest_usda.os.replace", side_effect=PermissionError("busy")) as locked:
        try:
            writer.save(endpoint, "Connected", True, rows)
        except PermissionError:
            assert locked.call_count == 4 and watch.read().publishing and not writer.marker.exists()
        else:
            raise AssertionError("Live writer reported success for a locked file")
    attempts = 0
    with patch("latest_usda.os.replace", side_effect=busy_once):
        writer.save(endpoint, "Connected", False, rows)
    assert attempts == 2 and not watch.read().publishing and not writer.marker.exists()
    writer.save(endpoint, "Connected", True, rows)
    assert watch.read().publishing
    with patch("latest_usda.os.replace", side_effect=PermissionError("busy")):
        try:
            writer.save(endpoint, "Connected", False, rows)
        except OSError:
            assert writer.marker.exists() and not watch.read().publishing
        else:
            raise AssertionError("Writer reported success for a locked file")
    marker = writer.marker.read_bytes()
    writer.save(endpoint, "Connected", True, rows)
    assert watch.read().publishing and not writer.marker.exists()
    writer.marker.write_bytes(marker)
    assert watch.read().publishing  # A marker from an older publication must not stop this one.

    def replaced_by_another_writer(src, dest):
        dest.write_bytes(b"external update")
        raise PermissionError("busy")

    with patch("latest_usda.os.replace", side_effect=replaced_by_another_writer) as swap:
        try:
            writer.save(endpoint, "Connected", True, rows)
        except OSError as exc:
            assert "changed during publication" in str(exc)
            assert swap.call_count == 1 and path.read_bytes() == b"external update"
        else:
            raise AssertionError("Concurrent update was lost")


async def exercise(directory, count):
    gui.CONFIG = directory / "receiver-settings.json"
    with closing(socket.socket()) as sock:
        sock.bind(("127.0.0.1", 0))
        endpoint = f"opc.tcp://127.0.0.1:{sock.getsockname()[1]}"
    server = await fixture(endpoint, count)
    panel = gui.Panel()
    panel.show()
    async with server:
        try:
            panel.set_field("endpoint", endpoint)
            panel.connect()
            await until(lambda: panel.receiver.state == "Connected")
            panel.reset_browser()
            await panel.browse_task
            direct = await panel.receiver.add_node("i=30000", URI)
            source = next(t for t in panel.receiver.tags if t["identifier"] == direct)
            assert manual_unit(source, "") == manual_unit(source, "barG") == ""
            assert manual_unit({"server_unit": ""}, "barG") == "barG"
            try:
                manual_unit(source, "kPa")
            except ValueError as exc:
                assert "barG" in str(exc)
            else:
                raise AssertionError("A manual label replaced the server unit")
            path = directory / "manual.json"
            save_selection(path, endpoint, [source], {})
            manual = load_selection(path, endpoint)
            assert (await check_selection(panel.receiver, manual))[0] == {direct}
            # An unverified cache entry alone must not authorize a file-based lookup.
            panel.receiver.direct_keys.clear()
            assert (await check_selection(panel.receiver, manual))[2] == ["i=30000"]
            assert (await check_selection(panel.receiver, manual, {direct: source}))[0] == {direct}
            root = panel.groups.topLevelItem(0)
            area = next(root.child(i) for i in range(root.childCount()) if root.child(i).text(0) == "공정 A")
            panel.groups.setCurrentItem(area)
            await panel.browse_task
            assert not panel.displayed_keys()
            panel.scan_button.click()
            await asyncio.sleep(0)
            panel.scan_button.click()
            await until(lambda: not panel.busy)
            assert not panel.chosen and panel.receiver.catalog.cancelled
            panel.scan_button.click()
            await panel.browse_task
            assert len(panel.displayed_keys()) == count * 4 + 1, panel.note.text()
            assert not panel.chosen and not panel.receiver.selected
            shared = gui.address_key(URI, "i=30000")
            raw = gui.address_key(URI, "s=raw/1")
            index = panel.receiver.catalog.by_key
            assert len(index[shared]["paths"]) == 2
            assert index[raw]["paths"][0][-2]["browse_name"] == "A002"
            alias = next(area.child(i) for i in range(area.childCount()) if area.child(i).text(0) == "Group B")
            assert panel.receiver.catalog.scope(alias.data(0, gui.Qt.ItemDataRole.UserRole), True) == {shared}
            panel.groups.setCurrentItem(alias)
            assert panel.displayed_keys() == {shared}
            assert "Group B" in panel.items[shared].text(6)
            panel.search.setText("EQ_001")
            assert not panel.displayed_keys(), "A path outside the selected branch matched"
            panel.search.clear()
            panel.all_view.click()
            assert len(panel.displayed_keys()) == count * 4 + 1
            panel.search.setText("eq_002 A001")
            assert len(panel.displayed_keys()) == 1
            panel.select_visible()
            panel.search.setText("eq_001")
            panel.select_visible()
            assert len(panel.chosen) == 6
            panel.deselect_visible()
            assert len(panel.chosen) == 1
            panel.search.setText("A001")
            panel.select_visible()
            assert len(panel.chosen) == count
            client = panel.receiver.client
            sel = directory / "selected.json"
            book = directory / "catalog.xlsx"
            await panel.list_file("save", str(sel), client)
            records = load_selection(sel, endpoint)
            valid, overrides, missing, changed = await check_selection(panel.receiver, records)
            assert valid == panel.chosen and not (overrides or missing or changed)
            assert not panel.receiver.selected
            panel.deselect_visible()
            assert not panel.chosen
            await panel.list_file("load", str(sel), client)
            dialog = panel.findChild(gui.QMessageBox)
            assert dialog is not None
            next(b for b in dialog.buttons() if b.text() == "목록에 추가").click()
            assert panel.chosen == valid and panel.chosen_view.isChecked()
            panel.all_view.click()
            try:
                load_selection(sel, endpoint + "/other")
            except ValueError as exc:
                assert "Endpoint mismatch" in str(exc)
            else:
                raise AssertionError("Foreign endpoint was accepted")
            records[shared]["server_unit"] = "kPa"
            assert (await check_selection(panel.receiver, records))[3] == ["i=30000"]
            del records[shared]
            records["unknown"] = {"node_id": "i=404"}
            assert (await check_selection(panel.receiver, records))[2] == ["i=404"]
            panel.search.setText("EQ_001")
            if os.environ.get("CATALOG_SCREEN"):
                panel.state.setText("연결됨   ·   수신 대기")
                QApplication.processEvents()
                panel.grab().save(os.environ["CATALOG_SCREEN"].replace(".png", "-selection.png"))
            await panel.list_file("export", str(book), client)
            with closing(load_workbook(book)) as xl:
                assert xl["태그 목록"].max_row == 7
                assert xl["경로 상세"].max_row > 7
                assert any(c.value == "=A005" and c.data_type == "s" for c in xl["태그 목록"]["C"])
            panel.search.clear()
            panel.select_visible()
            panel.set_field("format", gui.USDA)
            snapshot = directory / "telemetry.usda"
            panel.set_field(panel.file_key, str(snapshot))
            panel.start()
            await until(lambda: len(panel.receiver.samples) == count * 4 + 1)
            await until(lambda: snapshot.exists() and panel.receiver.subscription_count == len(panel.chosen))
            await asyncio.sleep(1.25)
            panel.sync_tree()
            panel.state.setText(f"연결됨   ·   수신 중 {len(panel.chosen)}개")
            QApplication.processEvents()
            if os.environ.get("CATALOG_SCREEN"):
                panel.grab().save(os.environ["CATALOG_SCREEN"])
            layer = Sdf.Layer.OpenAsAnonymous(str(snapshot))
            tags = layer.GetPrimAtPath("/Telemetry/Tags").nameChildren
            assert len(tags) == len(panel.chosen)
            values = {t.attributes["opcua:identifier"].default: t.attributes for t in tags}
            attrs = values["i=30000"]
            assert attrs["opcua:value"].default == 0.0 and attrs["opcua:serverUnit"].default == "barG"
            assert values["i=30001"]["opcua:serverUnit"].default == ""
            routes = json.loads(attrs["opcua:browsePaths"].default)
            assert len(routes) == 2 and routes[0][2]["browse_name"] == "Line/01"
            assert all(t["opcua:sampleState"].default == "Current" for t in values.values())
            assert len(read_snapshot(snapshot).tags) == len(values)
            ns = await server.get_namespace_index(URI)
            for i in range(count * 4):
                await server.get_node(ua.NodeId(30000 + i, ns)).write_value(1000.0 + i)

            def updated():
                latest = read_snapshot(snapshot).tags
                return all(latest[(endpoint, URI, f"i={30000+i}")].value == 1000.0 + i
                           for i in range(count * 4))

            await until(updated)
            rows = panel.receiver.snapshot(for_excel=True)
            assert save_latest(directory / "live.xlsx", rows, {})
            with closing(load_workbook(directory / "live.xlsx", read_only=True)) as xl:
                entries = iter(xl["최신값"].values)
                header, first_row = next(entries), next(entries)
                assert "공정 A" in dict(zip(header, first_row))["서버 경로"]
            await panel.pause_receiving()
            await kit_session(directory, endpoint, load_selection(sel, endpoint), panel.chosen)
            check_final_write(directory, endpoint, rows[:1])
            panel.start()
            await until(lambda: panel.receiver.samples.get(shared, {}).get("value") == 1000)
            node = server.get_node(ua.NodeId(30000, ns))
            prop, = await node.get_properties()
            await prop.write_value("kPa")
            await node.write_value(725.0)

            def correct_unit():
                s = read_snapshot(snapshot).tags[(endpoint, URI, "i=30000")]
                if s.value != 725:
                    return False
                assert s.unit == s.server_unit == "kPa" and s.unit_changed
                return True

            await until(correct_unit)
            await panel.pause_receiving()
            print(f"PASS: {len(values)} tags, {count * 4} changed, {len(routes)} paths for one shared tag,"
                  f" {snapshot.stat().st_size} bytes")
        finally:
            await panel.disconnect()
            await panel.preview.shutdown()
            panel.hide()


if __name__ == "__main__":
    app = QApplication([])
    gui.configure_display(app)
    with tempfile.TemporaryDirectory() as tmp:
        asyncio.run(exercise(Path(tmp), int(os.environ.get("CATALOG_EQUIPMENT", "5"))))
