"""Run outside Kit with the desktop receiver dependencies."""
import os
import sys
import tempfile
import unittest
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "translator"))
from openpyxl import load_workbook
from PySide6.QtWidgets import QApplication, QFileDialog

import gui
from hd_usda_translator.mapping import load_rules, make_rule, save_rules
from hd_usda_translator.telemetry import read_snapshot, publication_status
from hd_usda_translator.measurements import TEST_NAMESPACE, _publish, get_latest_measurements, translate
from workbook import TemplateErrors, export_results, read_template, template

app = QApplication.instance() or QApplication([])
gui.configure(app)


class EditorTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)
        self.data = read_snapshot(ROOT / "translator/example.usda")
        self.key = next(k for k in self.data.tags if k[2] == "i=1001")
        self.sample = self.data.tags[self.key]
        self.rule = make_rule(self.sample, "Stream 1", "Pressure", "barG", "입구 압력")
        self.rules = {self.key: self.rule}
        self.addCleanup(_publish, None)

    def test_file_round_trip_and_status(self):
        path = self.path / "매핑.json"
        save_rules(path, self.data.source, self.rules)
        rules = load_rules(path, self.data.source)
        self.assertEqual(self.rules, rules)
        with self.assertRaises(ValueError):
            load_rules(path, "opc.tcp://example.invalid:4840/other")
        _publish(self.data, "Stopped", rules)
        row = next(r for r in get_latest_measurements() if r.target)
        self.assertEqual((row.target, row.quantity, row.value, row.status), ("Stream 1", "Pressure", None, "Stopped"))
        saved = gui.preview(self.data, "Stopped", rules)[self.key]
        self.assertEqual((saved.status, saved.unit, saved.value), ("Saved", "barG", 4.575))
        changed = replace(self.sample, paths=(), state="Current")
        self.assertEqual(translate(replace(self.data, tags={self.key: changed}), "Live", rules)[0].status, "Mapping changed")
        with self.assertRaises(ValueError):
            make_rule(replace(self.sample, unit="kPa"), "S", "P", "barG")
        changed = replace(self.sample, state="Current", quality="BadNoCommunication")
        self.assertIsNone(translate(replace(self.data, tags={self.key: changed}), "Live", rules)[0].value)

    def test_timeout_accounts_for_save_interval_and_legacy_layers(self):
        now = datetime.now(timezone.utc)
        slow = replace(self.data, publishing=True, connection="Connected", period_seconds=15,
                       published_at=now - timedelta(seconds=14))
        self.assertEqual(publication_status(slow, 10), "Live")
        self.assertEqual(publication_status(replace(slow, period_seconds=0), 10), "No update")
        expired = replace(slow, published_at=now - timedelta(seconds=31))
        self.assertEqual(publication_status(expired, 10), "No update")
        self.assertEqual(publication_status(expired, 40), "Live")
        self.assertEqual(publication_status(replace(slow, publishing=False), 10), "Stopped")

    def test_unit_change_waits_for_review(self):
        key = (*self.key[:2], "s=Stream/1/Pressure")
        new = replace(self.sample, value=725.0, unit="kPa", server_unit="kPa", unit_changed=True, state="Current")
        snapshot = replace(self.data, tags={key: new})
        for rules, status in ((None, "Check unit"), ({}, "Check unit"), ({key: self.rule}, "Mapping changed")):
            m, = translate(snapshot, "Live", rules)
            self.assertEqual((m.status, m.value), (status, None))
        reviewed = make_rule(new, "Stream 1", "Pressure", "kPa")
        m, = translate(snapshot, "Live", {key: reviewed})
        self.assertEqual((m.value, m.unit), (725, "kPa"))

    def test_excel_ignores_unmapped_codes_and_rejects_actual_duplicates(self):
        tags = {self.key: self.sample}
        for uri in ("urn:simulation", "urn:field"):
            tags[self.data.source, uri, "s=Stream/1/Pressure"] = replace(self.sample, paths=())
        snap = replace(self.data, tags=tags)
        editor = gui.Translator()
        self.addCleanup(editor.pool.shutdown)
        editor.refresh(snap)
        xlsx = self.path / "area.xlsx"
        rule = make_rule(self.sample, "Tank A", "Level", self.sample.unit)
        template(xlsx, snap, {self.key: rule})
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(xlsx), "")), \
             patch.object(editor, "ask", return_value=True) as ask:
            editor.import_excel()
        self.assertEqual(editor.rules, {self.key: rule})
        for part in (self.sample.path_text, *self.key[1:], "Tank A / Level"):
            self.assertIn(part, ask.call_args.args[-1])
        editor.check_import(self.rules, self.rules)
        self.assertEqual(sum(bool(r.target) for r in editor.rows.values()), 1)
        second = next(k for k in tags if k != self.key)
        collision = self.rules | {second: make_rule(tags[second], "Stream 1", "Pressure")}
        with self.assertRaises(ValueError):
            editor.check_import(self.rules, collision)
        editor.dirty = False
        editor.close()

    def test_first_open_trial_rule_clear_and_kit_handoff(self):
        key = self.data.source, TEST_NAMESPACE, "s=Stream/1/LiquidFraction"
        other = self.data.source, "urn:plant", key[2]
        sample = replace(self.sample, unit="fraction", server_unit="fraction", value=0.125, state="Current")
        snap = replace(self.data, tags={key: sample, other: sample}, connection="Connected", publishing=True,
                       published_at=datetime.now(timezone.utc))
        w = gui.Translator()
        self.addCleanup(w.pool.shutdown)
        w.refresh(snap)
        w.table.setCurrentItem(w.items[key])
        self.assertTrue(all(not f.text() for f in w.inputs))
        self.assertFalse(w.apply_button.isEnabled())
        self.assertTrue(all(m.status == "Unmapped" and m.value is None for m in w.rows.values()))
        with patch.object(w, "ask", return_value=True):
            w.trial_button.click()
        self.assertEqual(list(w.rules), [key])
        self.assertEqual((w.items[key].text(3), w.items[key].text(8)), ("0.125", "fraction"))
        self.assertEqual((w.rows[key].value, w.rows[key].unit), (12.5, "%"))
        self.assertEqual(w.rows[other].status, "Unmapped")
        path = self.path / "applied.json"
        save_rules(path, snap.source, w.rules)
        _publish(snap, "Live", load_rules(path, snap.source))
        self.assertEqual(get_latest_measurements(), tuple(w.rows.values()))
        w.clear_button.click()
        self.assertFalse(w.rules)
        _publish(snap, "Live", w.rules)
        self.assertTrue(all(m.status == "Unmapped" and m.value is None for m in get_latest_measurements()))
        self.assertTrue(all(not f.text() for f in w.inputs))
        w.dirty = False
        w.close()

    def test_matching_path_in_form_and_table_even_during_live_update(self):
        route, = self.sample.paths
        branch = replace(route[-2], identifier="i=9999", display_name="West")
        tag = replace(self.sample, paths=(route, (*route[:-2], branch, route[-1])))
        snap = replace(self.data, tags={self.key: tag})
        w = gui.Translator()
        self.addCleanup(w.pool.shutdown)
        w.refresh(snap)
        w.table.setCurrentItem(w.items[self.key])
        w.search.setText("West")
        self.assertIn("West", w.items[self.key].text(0))
        self.assertIn("West", w.detail.text())
        w.inputs[0].setText("Test")
        w.mark_edited()
        w.refresh(replace(snap, tags={self.key: replace(tag, value=0.0)}))
        self.assertEqual(w.inputs[0].text(), "Test")
        self.assertIn("West", w.detail.text())
        self.assertTrue(w.reading.text().startswith("0 "))
        w.cancel_draft()
        w.close()

    def test_extra_routes_and_real_metadata_changes(self):
        sample = replace(self.sample, state="Current")
        route, = sample.paths
        def other(n):
            return (*route[:-2], replace(route[-2], identifier=f"i={n}", display_name=f"EQ_{n}"), route[-1])
        new = replace(sample, paths=(other(8), route))
        self.assertTrue(self.rule.matches(new))
        self.assertFalse(self.rule.matches(replace(sample, paths=(other(8),))))
        self.assertFalse(self.rule.matches(replace(new, data_type="Int32")))
        self.assertFalse(self.rule.matches(replace(new, server_unit="kPa", unit="kPa")))
        multi = make_rule(new, "Tank", "Level")
        self.assertTrue(multi.matches(replace(new, paths=(other(9), route, other(8)))))
        self.assertFalse(multi.matches(replace(new, paths=(other(9), route, other(7)))))
        path = self.path / "multi.json"
        save_rules(path, self.data.source, {self.key: multi})
        self.assertEqual(load_rules(path, self.data.source)[self.key], multi)
        xlsx = self.path / "old.xlsx"
        template(xlsx, self.data, self.rules)
        self.assertIn(self.key, read_template(xlsx, replace(self.data, tags={self.key: new}), {}))
        for rules in (None, self.rules):
            conflict = replace(new, unit="kPa", server_unit="barG")
            m, = translate(replace(self.data, tags={self.key: conflict}), "Live", rules)
            self.assertEqual((m.value, m.status), (None, "Check unit"))

    def test_unapplied_edits_and_receive_filters(self):
        w = gui.Translator()
        self.addCleanup(w.pool.shutdown)
        w.load(ROOT / "translator/example.usda")
        w.table.setCurrentItem(w.items[self.key])
        w.inputs[0].setText("Stream 1")
        w.inputs[1].setText("Pressure")
        w.mark_edited()
        self.assertFalse(w.tree.isEnabled() or w.search.isEnabled())
        w.search.setText("EQ_002")
        self.assertFalse(w.apply_button.isEnabled())
        w.apply()
        self.assertFalse(w.rules)
        w.cancel_button.click()
        w.search.clear()
        self.assertTrue(w.tree.isEnabled() and w.search.isEnabled())
        keys = sorted(self.data.tags)
        tags = {k: replace(v, state="Current") for k, v in self.data.tags.items()}
        tags[keys[0]] = replace(tags[keys[0]], quality="BadNoCommunication")
        tags[keys[1]] = replace(tags[keys[1]], state="Waiting")
        tags[keys[2]] = replace(tags[keys[2]], state="Stale")
        w.refresh(replace(self.data, tags=tags, connection="Connected", publishing=True,
                          published_at=datetime.now(timezone.utc)))
        for i, name in enumerate(("품질 불량", "수신 대기", "이전 값")):
            w.alerts[name].click()
            self.assertEqual([k for k, row in w.items.items() if not row.isHidden()], [keys[i]])
        w.tabs.setCurrentIndex(1)
        file = self.path / "filtered.xlsx"
        with patch.object(w, "save_path", return_value=file):
            w.filtered_button.click()
        with closing(load_workbook(file)) as book:
            self.assertEqual(book.active.max_row, 2)
        w.close()

    def test_many_codes_reversed_changed_and_stale(self):
        now = datetime.now(timezone.utc)
        tags, rules = {}, {}
        for n in range(500):
            key = (*self.key[:2], f"i={n}")
            tags[key] = s = replace(self.sample, paths=(), state="Current", value=n)
            rules[key] = make_rule(s, f"Stream {n}", "Pressure", "barG")
        snap = replace(self.data, tags=tags, published_at=now, publishing=True, connection="Connected")
        _publish(snap, publication_status(snap, 10), rules)
        self.assertEqual([m.value for m in get_latest_measurements()], list(range(500)))
        next_tags = {k: replace(s, value=s.value + 1) for k, s in reversed(tags.items())}
        _publish(replace(snap, tags=next_tags), "Live", rules)
        self.assertEqual({m.target: m.value for m in get_latest_measurements()},
                         {f"Stream {n}": n + 1 for n in range(500)})
        old = replace(snap, published_at=now - timedelta(seconds=15))
        _publish(old, publication_status(old, 10), rules)
        self.assertTrue(all(m.status == "No update" and m.value is None for m in get_latest_measurements()))

    def test_excel_reorder_bad_duplicates_and_original_change(self):
        path = self.path / "매핑.xlsx"
        template(path, self.data, self.rules)
        with closing(load_workbook(path)) as book:
            sheet = book.active
            sheet["D3"], sheet["E3"], sheet["F3"] = "Stream 1", "Temperature", "degC"
            # The identifier, not the row position, determines the assignment.
            for a, b in zip(sheet[2], sheet[3]):
                a.value, b.value = b.value, a.value
            book.save(path)
        got = read_template(path, self.data, {})
        self.assertEqual(got[self.key], self.rule)
        self.assertEqual(len(got), 2)
        with closing(load_workbook(path)) as book:
            sheet = book.active
            sheet["E2"] = "Pressure"
            book.save(path)
            with self.assertRaises(ValueError):
                read_template(path, self.data, {})
            sheet["E2"] = "Temperature"
            sheet["I2"] = "i=9999"
            book.save(path)
            with self.assertRaises(ValueError):
                read_template(path, self.data, {})
            for n in range(2, 20):
                sheet[f"D{n}"] = "=1+1"
            book.save(path)
            with self.assertRaises(TemplateErrors) as err:
                read_template(path, self.data, {})
            self.assertEqual(len(err.exception.issues), 18)
        rows = gui.preview(self.data, "Stopped", self.rules)
        dest = self.path / "result.xlsx"
        export_results(dest, self.data, self.rules, rows)
        with closing(load_workbook(dest)) as book:
            self.assertEqual(book.active["C2"].value, 4.575)
            self.assertEqual(book.active["F2"].value, "Saved")

    def test_desktop_controls_and_import(self):
        w = gui.Translator()
        self.addCleanup(w.pool.shutdown)
        w.load(ROOT / "translator/example.usda")
        self.assertEqual(len(w.items), 9)
        w.search.setText("EQ_001 A001")
        self.assertEqual([k for k,t in w.items.items() if not t.isHidden()], [self.key])
        w.table.setCurrentItem(w.items[self.key])
        for widget, value in zip(w.inputs, ("Stream 1", "Pressure", "barG", "입구 압력")):
            widget.setText(value)
        w.apply_button.click()
        self.assertEqual(w.rules, self.rules)
        w.tabs.setCurrentIndex(1)
        self.assertEqual(w.items[self.key].text(2), "4.575")
        w.tabs.setCurrentIndex(0)
        w.clear_button.click()
        self.assertFalse(w.rules)
        path = self.path / "test.xlsx"
        template(path, self.data, self.rules)
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")), patch.object(w, "ask", return_value=True):
            w.import_excel()
        self.assertEqual(w.rules, self.rules)
        w.dirty = False
        w.close()


class ReceiverIntegration(unittest.IsolatedAsyncioTestCase):
    async def test_live_file_and_kit_agree_after_change_and_stop(self):
        import asyncio
        import socket
        from check_tag_catalog import fixture, until
        from receiver import Receiver
        from latest_usda import UsdaOutput

        # The server and 501 subscriptions share one loop here. Tracing every
        # callback in unittest's debug mode can itself expire the subscription.
        asyncio.get_running_loop().set_debug(False)
        with closing(socket.socket()) as sock:
            sock.bind(("127.0.0.1", 0))
            endpoint = f"opc.tcp://127.0.0.1:{sock.getsockname()[1]}"
        server = await fixture(endpoint, 125)
        recv = Receiver()
        window = gui.Translator()
        window.show()
        async with server:
            try:
                recv.connect(endpoint)
                await until(lambda: recv.state == "Connected")
                await recv.browse(metadata=False)
                area = next(f for f in recv.folders if f["name"] == "공정 A")
                recv.select(await recv.browse(area["node_id"], recursive=True, metadata=False))
                self.assertEqual(len(recv.selected), 501)
                await until(lambda: len(recv.samples) == len(recv.selected))
                with tempfile.TemporaryDirectory() as tmp:
                    path = Path(tmp) / "공정.usda"
                    writer = UsdaOutput(path)
                    await asyncio.to_thread(writer.save, endpoint, "Connected", True, recv.snapshot())
                    window.load(path)
                    self.assertEqual(len(window.rows), 501)
                    rules = {}
                    for key, sample in window.snapshot.tags.items():
                        if key[2].startswith("i="):
                            n = int(key[2][2:]) - 30000
                            rules[key] = make_rule(sample, f"Stream {n // 4 + 1}", f"Reading {n % 4}", sample.unit)
                    window.replace_rules(rules)
                    window.tabs.setCurrentIndex(1)
                    addr = (endpoint, "urn:catalog:fixture", "i=30000")
                    self.assertEqual(window.items[addr].text(2), "0")
                    for t in recv.tags:
                        if t["identifier"] in recv.selected and t["node_id"].startswith("i="):
                            await server.get_node(recv._resolve_tag(t)).write_value(float(t["node_id"][2:]))
                    await until(lambda: sum((s.get("value") or 0) >= 30000 for s in recv.samples.values()) == 500)
                    await asyncio.to_thread(writer.save, endpoint, "Connected", True, recv.snapshot())
                    await until(lambda: window.items[addr].text(2) == "30000")
                    _publish(read_snapshot(path), "Live", rules)
                    self.assertEqual(sum(m.value is not None for m in get_latest_measurements()), 500)
                    for m in get_latest_measurements():
                        self.assertEqual(window.rows[endpoint, m.namespace_uri, m.identifier], m)
                    await asyncio.to_thread(writer.save, endpoint, "Connected", False, recv.snapshot())
                    await until(lambda: window.status == "Stopped")
                    self.assertEqual(window.rows[addr].status, "Saved")
                    _publish(read_snapshot(path), "Stopped", rules)
                    self.assertTrue(all(m.value is None for m in get_latest_measurements()))
            finally:
                window.dirty = False
                window.close()
                _publish(None)
                await recv.disconnect()


if __name__ == "__main__":
    unittest.main()
