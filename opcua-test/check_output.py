"""Exercise the desktop format selector and reopen files across an OPC UA restart."""
import asyncio
import os
import socket
import tempfile
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from asyncua import Server, ua
from openpyxl import load_workbook
from PySide6.QtWidgets import QApplication

import receiver_gui as gui
from connection_diagnostics import AUTH, CHANNEL, HELLO, NAMESPACE, SESSION, TCP

URI = "urn:test:desktop"


async def until(check):
    async with asyncio.timeout(30):
        while not check():
            QApplication.processEvents()
            await asyncio.sleep(.04)


async def server(endpoint, unit, value):
    instance = Server()
    await instance.init()
    instance.set_endpoint(endpoint)
    if unit == "kPa":
        await instance.register_namespace("urn:test:extra")
    ns = await instance.register_namespace(URI)
    area = await instance.nodes.objects.add_folder(ua.NodeId("A", ns), "Area A")
    machine = await area.add_object(ua.NodeId("Machine", ns), "EQ_01")
    node = await machine.add_variable(ua.NodeId("Pressure", ns), "Pressure", value)
    await node.add_property(ns, "Unit", unit)
    extra = await instance.nodes.objects.add_folder(ua.NodeId("B", ns), "Area B")
    await extra.add_variable(ua.NodeId("Other", ns), "Pressure", 0.0)
    return instance


def sample(path):
    from pxr import Sdf

    if not path.is_file():
        return {}
    layer = Sdf.Layer.OpenAsAnonymous(str(path))
    root = layer.GetPrimAtPath("/Telemetry")
    tag, = root.nameChildren["Tags"].nameChildren
    assert tag.attributes["opcua:namespaceUri"].default == URI
    assert tag.attributes["opcua:identifier"].default == "s=Pressure"
    return {str(attr.name): attr.default for prim in (root, tag) for attr in prim.attributes.values()}


async def exercise(directory):
    gui.CONFIG = directory / "settings.json"
    with closing(socket.socket()) as sock:
        sock.bind(("127.0.0.1", 0))
        endpoint = f"opc.tcp://127.0.0.1:{sock.getsockname()[1]}"
    first = await server(endpoint, "bar", 2.0)
    second = await server(endpoint, "kPa", 200)
    panel = gui.Panel()
    path = directory / "pressure.usda"
    book = directory / "pressure.xlsx"
    try:
        async with first:
            panel.set_field("endpoint", endpoint)
            panel.connect()
            await until(lambda: panel.receiver.state == "Connected")
            panel.reset_browser()
            await panel.browse_task
            root = panel.groups.topLevelItem(0)
            area = next(root.child(n) for n in range(root.childCount()) if root.child(n).text(0) == "Area A")
            panel.groups.setCurrentItem(area)
            await panel.browse_task
            panel.scan_branch()
            await panel.browse_task
            panel.search.setText("EQ_01 Pressure")
            panel.chosen.add(await panel.receiver.add_node("s=Pressure", URI))
            assert panel.displayed_keys() == panel.chosen
            panel.set_field("format", gui.USDA)
            assert panel.get(panel.period_key) == "1" and panel.preview_button.isHidden()
            panel.set_field(panel.file_key, str(path))
            panel.set_field(panel.period_key, "0.25")
            panel.start()
            await until(lambda: sample(path).get("opcua:value") == 2.0)
            trace = panel.diagnostics.text()
            for stage in (TCP, HELLO, CHANNEL, SESSION, AUTH, NAMESPACE):
                assert f"{stage} 성공" in trace, trace
            assert "첫 데이터 수신" in trace
            before = sample(path)
            assert before["opcua:periodSeconds"] == 0.25
            utc = datetime.fromisoformat(before["opcua:receivedAt"])
            assert utc.utcoffset() == timedelta()
            panel.sync_tree()
            item = panel.items[next(iter(panel.chosen))]
            assert item.text(5) == utc.astimezone(gui.KST).strftime("%H:%M:%S")
            assert datetime.fromisoformat(item.toolTip(5)) == utc
            assert before["opcua:unit"] == "bar" and before["opcua:sampleState"] == "Current"
        await until(lambda: sample(path).get("opcua:connection") == "Reconnecting")
        panel.reset_browser()
        old = sample(path)
        assert old["opcua:sampleState"] == "Stale" and old["opcua:value"] == 2.0
        assert old["opcua:receivedAt"] == before["opcua:receivedAt"]
        async with second:
            await until(lambda: sample(path).get("opcua:value") == 200)
            panel.reset_browser()
            assert panel.search.text() == "EQ_01 Pressure"
            assert panel.groups.currentItem().text(0) == "Area A"
            assert panel.displayed_keys() == panel.chosen == panel.receiver.catalog.keys
            assert gui.address_key(URI, "s=Other") not in panel.receiver.catalog.keys
            assert panel.diagnostics.attempt >= 2 and not panel.diagnostics.failure
            new = sample(path)
            assert (new["opcua:unit"], new["opcua:dataType"], new["opcua:sampleState"]) == ("kPa", "Int64", "Current")
            assert new["opcua:receivedAt"] != before["opcua:receivedAt"]
            await panel.stop()
            assert not sample(path)["opcua:publishing"] and panel.receiver.selected
            panel.set_field("format", gui.EXCEL)
            assert panel.get(panel.period_key) == "5" and not panel.preview_button.isHidden()
            panel.set_field(panel.file_key, str(book))
            panel.start()
            await until(book.is_file)
            await panel.pause_receiving()
            with closing(load_workbook(book, read_only=True)) as xl:
                header, values = xl["최신값"].values
                row = dict(zip(header, values))
                assert (row["값"], row["단위"], row["연결 상태"]) == (200, "kPa", "Connected")
                for field in ("측정 시각 (KST)", "수신 시각 (KST)", "저장 시각 (KST)"):
                    assert datetime.fromisoformat(row[field]).utcoffset() == timedelta(hours=9)
                assert datetime.fromisoformat(row["수신 시각 (KST)"]) == datetime.fromisoformat(new["opcua:receivedAt"])
            panel.set_field("format", gui.USDA)
            assert panel.get(panel.file_key) == str(path)
            panel.start()
            await until(lambda: sample(path).get("opcua:sampleState") == "Current")
            await panel.disconnect()
            assert sample(path)["opcua:connection"] == "Disconnected" and not sample(path)["opcua:publishing"]
    finally:
        await panel.disconnect()
        await panel.preview.shutdown()


async def check_failures(directory):
    gui.CONFIG = directory / "settings.json"
    panel = gui.Panel()
    log = panel.diagnostics
    assert log.timeout == 15
    log.timeout = 0.5

    async def silence(reader, writer):
        try:
            await reader.read()
        finally:
            writer.close()

    async def check(endpoint, stage, code):
        panel.set_field("endpoint", endpoint + "/private-path")
        panel.connect()
        await until(lambda: log.failure)
        codes = (code,) if isinstance(code, str) else code
        assert stage in log.failure and any(c in log.failure for c in codes), log.text()
        await panel.disconnect()
        path = directory / "export.txt"
        panel.save_diagnostics(path)
        assert path.read_text(encoding="utf-8-sig") == log.text() == log.backup.read_text(encoding="utf-8-sig")
        assert "private-path" not in log.text()

    try:
        with closing(socket.socket()) as sock:
            sock.bind(("127.0.0.1", 0))
            endpoint = f"opc.tcp://127.0.0.1:{sock.getsockname()[1]}"
            with patch("asyncua.Client.connect_socket", side_effect=TimeoutError("private-message")):
                await check(endpoint, TCP, "TimeoutError")
                assert "private-message" not in log.text() and HELLO not in log.text()
        async with await asyncio.start_server(silence, "127.0.0.1", 0) as listener:
            await check(f"opc.tcp://127.0.0.1:{listener.sockets[0].getsockname()[1]}", HELLO, "TimeoutError")
            assert "TCP 연결 성공" in log.text()
        with patch("asyncua.Client.connect_socket", side_effect=ConnectionRefusedError()):
            await check(endpoint, TCP, "ConnectionRefusedError")
        # A closed port can also silently drop the connection attempt.
        await check(endpoint, TCP, ("ConnectionRefusedError", "TimeoutError"))
        log.timeout = 15
        instance = await server(endpoint + "/private-path", "bar", 1.0)
        instance.set_identity_tokens([ua.UserNameIdentityToken])
        async with instance:
            await check(endpoint, AUTH, "BadIdentityTokenRejected")
            assert "0x80210000" in log.text()
    finally:
        await panel.disconnect()
        await panel.preview.shutdown()


if __name__ == "__main__":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication([])
    with tempfile.TemporaryDirectory() as tmp:
        asyncio.run(exercise(Path(tmp)))
        asyncio.run(check_failures(Path(tmp)))
    print("Desktop connection diagnostics, USDA and Excel output passed")
