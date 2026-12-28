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
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QFileDialog

import gui
from hd_usda_translator.mapping import load_rules, make_rule, make_exclusion, read_rules, save_rules
from hd_usda_translator.telemetry import read_snapshot, publication_status
from hd_usda_translator.measurements import _publish, get_latest_measurements, translate
from workbook import (HEADERS, OLD_HEADERS, V1_HEADERS, V2_HEADERS, TemplateErrors, export_results,
                      inspect_template, original, read_template, row_digest, template)

settings = tempfile.TemporaryDirectory()
QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, settings.name)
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

    def test_legacy_reference_roundtrip_and_manual_override(self):
        sample = replace(self.sample, state="Current", value=0.125)
        snap = replace(self.data, tags={self.key: sample})
        ref = ("Stream 1", "Liquid Fraction", "fraction")
        rule = make_rule(sample, *ref[:2], "%", input_unit=ref[-1], reference=ref)
        rules = {self.key: rule}
        self.assertEqual(gui.percent_preview(sample, "fraction", "%"), "0.125 fraction → 12.5 %")
        for raw, unit, value in ((.125, "fraction", 12.5), (12.5, "%", 12.5), (0, "fraction", 0),
                                 (1.01, "fraction", None), (-1, "%", None), (.125, "", None)):
            s = replace(snap, tags={self.key: replace(sample, value=raw)})
            item, = translate(s, "Live", {self.key: replace(rule, input_unit=unit)})
            self.assertEqual(item.value, value)
        with self.assertRaises(ValueError):
            make_rule(sample, *ref[:2], "%")
        with self.assertRaises(ValueError):
            make_rule(replace(sample, unit="kPa"), *ref[:2], "barG", input_unit="barG")
        path = self.path / "definition.json"
        save_rules(path, snap.source, rules)
        self.assertEqual(load_rules(path, snap.source), rules)
        sheet = self.path / "mapped.xlsx"
        template(sheet, snap, rules)
        self.assertEqual(read_template(sheet, snap, {})[self.key], replace(rule, reference=()))
        w = gui.Translator()
        self.addCleanup(w.pool.shutdown)
        w.refresh(snap)
        w.replace_rules(rules)
        w.table.setCurrentItem(w.items[self.key])
        w.inputs[0].setText("Stream 2")
        with patch.object(w, "ask") as dialog:
            w.apply_button.click()
            dialog.assert_not_called()
        self.assertFalse(w.rules[self.key].reference)
        self.assertEqual(w.rules[self.key].target, "Stream 2")

    def test_kst_results_precision_and_source(self):
        utc = "2026-12-31T15:05:06.789+00:00"
        kst = "2027-01-01 00:05:06.789+09:00"
        self.assertEqual(gui.korea_time(utc), kst)
        self.assertEqual(gui.korea_time(kst), kst)
        self.assertEqual(gui.korea_time(None), "")
        self.assertEqual(gui.korea_time("invalid"), "")
        w = gui.Translator()
        self.addCleanup(w.pool.shutdown)
        self.addCleanup(w.close)
        self.addCleanup(w.precision.setCurrentIndex, 0)
        snap = replace(self.data, tags={**self.data.tags, self.key: replace(self.sample, received_at=utc)})
        w.rules = self.rules
        w.refresh(snap)
        w.table.setCurrentItem(w.items[self.key])
        w.tabs.setCurrentIndex(1)
        self.assertEqual(w.filter.currentText(), "매핑 완료")
        self.assertEqual(sum(not t.isHidden() for t in w.items.values()), 1)
        self.assertEqual(w.items[self.key].text(8), "00:05:06")
        self.assertFalse(w.original.isHidden())
        self.assertEqual(w.node.text(), "i=1001")
        self.assertIn("A001", w.detail.text())
        self.assertIn("4.575", w.reading.text())
        w.precision.setCurrentIndex(3)
        self.assertEqual(w.items[self.key].text(2), "4.58")
        self.assertEqual(w.snapshot.tags[self.key].received_at, utc)
        self.assertFalse(w.health.text())  # Stopped publications are saved values.
        out = self.path / "values.xlsx"
        with patch.object(w, "save_path", return_value=out):
            w.export_mapped.trigger()
        with closing(load_workbook(out, read_only=True)) as book:
            header, row = list(book.active.values)
            self.assertEqual(header[:4], ("측정 대상", "측정 항목", "값", "단위"))
            self.assertEqual(row[:4], ("Stream 1", "Pressure", 4.575, "barG"))
            self.assertEqual(row[-1], kst)
        w.filter.setCurrentText("전체 상태")
        self.assertEqual(sum(not t.isHidden() for t in w.items.values()), 9)
        w.tabs.setCurrentIndex(0)
        self.assertEqual(w.filter.currentText(), "전체 상태")

    def test_review_filter_only_changes_visible_checks_and_shows_hidden_count(self):
        pairs = list(self.data.tags.items())[:2]
        incoming = {k: make_rule(sample, name, "Pressure", "barG")
                    for (k, sample), name in zip(pairs, ("Stream 1", "Stream 10"))}
        file = self.path / "selection.xlsx"
        template(file, self.data, incoming)
        w = gui.Translator()
        self.addCleanup(w.pool.shutdown)
        w.refresh(self.data)
        review = gui.MappingReview(w, file.name, inspect_template(file, self.data, {}))
        self.assertEqual(len(review.selected()), 2)
        review.search.setText("Stream 1")
        self.assertFalse(review.items[pairs[0][0]].isHidden())
        self.assertTrue(review.items[pairs[1][0]].isHidden())
        review.clear_visible.click()
        self.assertEqual(set(review.selected()), {pairs[1][0]})
        self.assertIn("보이지 않는 1개", review.status.text())
        review.search.clear()
        review.clear_visible.click()
        self.assertFalse(review.apply.isEnabled())
        review.cancel.click()
        self.assertFalse(w.rules)

    def test_excel_apply_only_checked_and_reject_layout_change(self):
        keys = list(self.data.tags)[:2]
        existing = {k: make_rule(self.data.tags[k], f"Before {i}", "Pressure", "barG")
                    for i, k in enumerate(keys)}
        incoming = {k: replace(rule, target=f"After {i}") for i, (k, rule) in enumerate(existing.items())}
        file = self.path / "changed.xlsx"
        template(file, self.data, incoming)
        w = gui.Translator()
        self.addCleanup(w.pool.shutdown)
        w.refresh(self.data)
        w.replace_rules(existing)
        def partial(dialog):
            self.assertIn("Before 0", dialog.items[keys[0]].text(8))
            dialog.search.setText("Before 0")
            dialog.clear_visible.click()
            return 1
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(file), "")):
            with patch.object(gui.MappingReview, "exec", partial):
                w.import_excel()
            self.assertEqual(w.rules, {keys[0]: existing[keys[0]], keys[1]: incoming[keys[1]]})
            w.history(False)
            self.assertEqual(w.rules, existing)
            def switch_source(dialog):
                w.refresh(replace(self.data, tags={self.key: self.sample}))
                dialog.update_selection()
                return 1
            with patch.object(gui.MappingReview, "exec", switch_source):
                w.import_excel()
            self.assertEqual(w.rules, existing)

    def test_partial_swap_blocks_duplicate_labels(self):
        a, b = list(self.data.tags)[:2]
        rules = {a: make_rule(self.data.tags[a], "Stream 1", "Pressure"),
                 b: make_rule(self.data.tags[b], "Stream 2", "Pressure")}
        new = {a: replace(rules[a], target="Stream 2"), b: replace(rules[b], target="Stream 1")}
        file = self.path / "swap.xlsx"
        template(file, self.data, new)
        w = gui.Translator()
        self.addCleanup(w.pool.shutdown)
        w.refresh(self.data)
        w.replace_rules(rules)
        d = gui.MappingReview(w, file.name, inspect_template(file, self.data, rules))
        self.assertTrue(d.apply.isEnabled())
        d.items[a].setCheckState(0, gui.Qt.CheckState.Unchecked)
        self.assertFalse(d.apply.isEnabled())
        d.select_visible.click()
        self.assertTrue(d.apply.isEnabled())

    def test_standard_workbook_required_and_original_usda_untouched(self):
        w = gui.Translator()
        self.addCleanup(w.pool.shutdown)
        self.assertFalse(hasattr(w, "definition_button"))
        with self.assertRaisesRegex(ValueError, "매핑 Excel 만들기"):
            inspect_template(ROOT / "translator/test-server/OPCUA_태그_정의서.xlsx", self.data, {})
        source = self.path / "읽기전용.usda"
        source.write_bytes((ROOT / "translator/example.usda").read_bytes())
        original = source.read_bytes(), source.stat().st_mtime_ns
        w.load(source)
        excel = self.path / "mapping.xlsx"
        template(excel, self.data, self.rules)
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(excel), "")), \
             patch.object(gui.MappingReview, "exec", return_value=1):
            w.import_excel()
        w.write_json(self.path / "rules.json")
        export_results(self.path / "results.xlsx", w.snapshot, w.rules, w.rows)
        self.assertEqual(original, (source.read_bytes(), source.stat().st_mtime_ns))
        self.assertEqual(w.rules, self.rules)
        w.close()

    def test_guide_example_excel_and_json_have_the_same_units(self):
        folder = ROOT / "translator"
        excel = read_template(folder / "example-mapping.xlsx", self.data, {})
        self.assertEqual(excel, load_rules(folder / "example-mapping.json", self.data.source))
        rows = gui.preview(self.data, "Stopped", excel)
        self.assertEqual(len(rows), 9)
        level = next(m for m in rows.values() if m.quantity == "Level")
        self.assertEqual((level.value, level.unit), (68.4, "%"))

    def test_order_and_previous_template(self):
        targets = ["Stream 1", "Stream 2", "Stream 2-1", "Stream 10"]
        self.assertEqual(sorted(reversed(targets), key=gui.natural_key), targets)
        path = self.path / "old.xlsx"
        template(path, self.data, self.rules)
        with closing(load_workbook(path)) as book:
            sheet = book.active
            self.assertEqual(tuple(c.value for c in sheet[1]), HEADERS)
            self.assertFalse(sheet["D2"].protection.locked)
            self.assertFalse(sheet["C2"].protection.locked)  # No engineering unit on this source.
            self.assertTrue(sheet["B2"].protection.locked)
            # Earlier workbooks stored the full breadcrumb including the leaf.
            for row in list(sheet.rows)[1:]:
                key = row[10].value, row[9].value, row[8].value
                src = original(key, self.data.tags[key], standard=False)
                row[0].value, row[1].value, row[12].value = src[0], src[1], row_digest(src)
            for headers in (OLD_HEADERS, V1_HEADERS, V2_HEADERS):
                for i, title in enumerate(headers, 1):
                    sheet.cell(1, i).value = title
                book.save(path)
                self.assertEqual(read_template(path, self.data, {}), self.rules)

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
        report = inspect_template(xlsx, snap, {})
        review = gui.MappingReview(editor, xlsx.name, report)
        self.assertEqual(review.selected(), {self.key: rule})
        self.assertEqual(report.skipped, 2)
        for part in (self.sample.path_text, *self.key[1:]):
            self.assertIn(part, review.address.text())
        self.assertIn("Tank A / Level", review.detail.text())
        editor.replace_rules(review.selected())
        editor.check_import(self.rules, self.rules)
        self.assertEqual(sum(bool(r.target) for r in editor.rows.values()), 1)
        second = next(k for k in tags if k != self.key)
        collision = self.rules | {second: make_rule(tags[second], "Stream 1", "Pressure")}
        with self.assertRaises(ValueError):
            editor.check_import(self.rules, collision)
        editor.dirty = False
        editor.close()

    def test_first_open_explicit_rule_clear_and_kit_handoff(self):
        key = self.data.source, "urn:hd:opcua:test:v1", "s=Stream/1/LiquidFraction"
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
        self.assertFalse(hasattr(w, "trial_button"))
        for field, value in zip(w.inputs, ("Stream 1", "Liquid Fraction", "%")):
            field.setText(value)
        w.apply_button.click()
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

    def test_exclude_and_explicit_unitless_round_trip(self):
        w = gui.Translator()
        self.addCleanup(w.pool.shutdown)
        w.load(ROOT / "translator/example.usda")
        w.table.setCurrentItem(w.items[self.key])
        for field, value in zip(w.inputs, ("S", "Count")):
            field.setText(value)
        w.apply_button.click()
        self.assertEqual(w.category(self.key), "확인 필요")
        self.assertEqual((w.rows[self.key].value, w.rows[self.key].status), (None, "Unit unknown"))
        w.unitless.click()
        w.apply_button.click()
        self.assertEqual(w.rows[self.key].value, 4.575)
        self.assertTrue(w.rules[self.key].unitless)
        w.exclude_button.click()
        self.assertEqual(w.rows[self.key].status, "Excluded")
        w.undo_button.click()
        self.assertEqual(w.category(self.key), "매핑 완료")
        w.redo_button.click()
        self.assertEqual(w.category(self.key), "제외")
        w.clear_button.click()
        self.assertEqual(w.category(self.key), "미매핑")
        other = sorted(self.data.tags)[1:]
        rules = {self.key: make_rule(self.sample, "Stream 1", "Count", unitless=True)}
        rules.update({k: make_exclusion(self.data.tags[k]) for k in other})
        xlsx, config = self.path / "map.xlsx", self.path / "map.json"
        template(xlsx, self.data, rules)
        save_rules(config, self.data.source, rules)
        self.assertEqual(read_template(xlsx, self.data, {}), rules)
        self.assertEqual(load_rules(config, self.data.source), rules)
        w.dirty = False
        w.close()

    def test_pause_close_and_recent_file_is_opt_in(self):
        w = gui.Translator()
        self.addCleanup(w.pool.shutdown)
        file = ROOT / "translator/example.usda"
        w.load(file)
        w.pause_button.click()
        w.poll()
        self.assertIsNone(w.future)
        self.assertFalse(w.timer.isActive() or w.watcher.files())
        w.replace_rules(self.rules)
        self.assertIn("일시정지", w.live.text())
        w.write_json(self.path / "settings.json")
        w.pause_button.click()
        self.assertTrue(w.timer.isActive())
        w.close_file.click()
        self.assertFalse(w.timer.isActive() or w.rows or w.rules or w.items or w.undo_stack)
        w.load(file)
        self.assertFalse(w.rules or w.recent.isHidden())
        with patch.object(w, "ask", return_value=True):
            w.recent.click()
        self.assertEqual(w.rules, self.rules)
        w.close()

    def test_only_verified_subset_can_cross_servers_with_confirmation(self):
        source = "opc.tcp://other.invalid:4840"
        new_key = (source, *self.key[1:])
        old_key = next(k for k in self.data.tags if k != self.key)
        second = (source, *old_key[1:])
        rules = dict(self.rules)
        for n, (k, sample) in enumerate(self.data.tags.items()):
            if k not in rules:
                rules[k] = make_rule(sample, f"Other {n}", "Pressure", "barG")
        tags = {new_key: self.sample, second: replace(self.data.tags[old_key], data_type="Int16")}
        snap = replace(self.data, source=source, tags=tags)
        config = self.path / "old.json"
        xlsx = self.path / "old.xlsx"
        save_rules(config, self.data.source, rules)
        template(xlsx, self.data, rules)
        report = inspect_template(xlsx, snap, {})
        self.assertEqual(report.entries, {new_key: self.rule})
        self.assertEqual(report.changed, [second])
        window = gui.Translator()
        self.addCleanup(window.pool.shutdown)
        window.refresh(snap)
        review = gui.MappingReview(window, "old.xlsx", report)
        self.assertEqual(set(review.selected()), {new_key})
        self.assertEqual(review.items[second].text(2), "원본 변경")
        self.assertEqual(review.items[report.missing[0]].text(2), "수신 없음")
        self.assertFalse(review.apply.isEnabled())
        review.cross.click()
        self.assertTrue(review.apply.isEnabled())
        self.assertEqual(len(report.missing), 7)
        with self.assertRaises(ValueError):
            read_template(xlsx, snap, {})
        with self.assertRaises(ValueError):
            load_rules(config, source)
        w = gui.Translator()
        self.addCleanup(w.pool.shutdown)
        w.source = source
        w.refresh(snap)
        with patch.object(w, "ask", return_value=False) as ask:
            w.load_json(config)
        self.assertIn(source, ask.call_args.args[1])
        self.assertFalse(w.rules)
        with patch.object(w, "ask", return_value=True):
            w.load_json(config)
        self.assertEqual(w.rules, {new_key: self.rule})
        self.assertTrue(w.dirty)
        self.assertIsNone(w.mapping_path)
        w.write_json(config)
        self.assertEqual(load_rules(config, self.data.source), rules)
        w.dirty = False
        w.close()

    def test_packaged_test_server_mapping_pair(self):
        from receiver_gui import matches
        base = ROOT / "translator/test-server"
        endpoint, rules = read_rules(base / "test-server-mapping.json")
        self.assertEqual(len(rules), 113)
        self.assertEqual([k[-1] for k, r in rules.items() if r.excluded], ["s=System/Heartbeat"])
        found = [node for (_, uri, node) in rules
                 if matches(dict(metric=node[2:], node_id=node, namespace_uri=uri), "Stream 1 Pressure")]
        self.assertEqual(found, ["s=Stream/1/Pressure"])
        with closing(load_workbook(base / "test-server-mapping.xlsx", read_only=True)) as book:
            raw = list(book.active.values)[1:]
            self.assertEqual(len(raw), len(rules))
            self.assertEqual({(r[10], r[9], r[8]) for r in raw}, set(rules))
            for row in raw:
                self.assertEqual(row[10], endpoint)
                rule = rules[endpoint, row[9], row[8]]
                fields = tuple(v or "" for v in row[3:7])
                self.assertEqual(fields, ("제외" if rule.excluded else rule.target,
                                          rule.quantity, rule.unit, rule.description))

    def test_exact_stream_number_and_unrelated_json(self):
        w = gui.Translator()
        self.addCleanup(w.pool.shutdown)
        examples = ROOT / "exts/hd.usda.translator/docs/examples"
        w.load(examples / "telemetry.usda")
        with patch.object(w, "ask", return_value=True):
            w.load_json(examples / "telemetry-mapping.json")
        w.search.setText("Stream 1 Pressure")
        self.assertEqual([k[2] for k, item in w.items.items() if not item.isHidden()], ["s=Stream/1/Pressure"])
        unrelated = self.path / "receiver-tags.json"
        unrelated.write_text('{"version": 1, "tags": []}')
        w.write_json(unrelated)
        self.assertEqual(unrelated.read_text(), '{"version": 1, "tags": []}')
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

    def test_standard_excel_multiple_paths_do_not_duplicate_rows(self):
        route, = self.sample.paths
        other = (route[0], replace(route[-2], identifier="i=908", display_name="Line/01"), route[-1])
        xlsx = self.path / "routes.xlsx"
        joined = replace(self.sample, paths=(route, other))
        snap = replace(self.data, tags={self.key: joined})
        template(xlsx, snap, {})
        with closing(load_workbook(xlsx)) as book:
            sheet = book.active
            self.assertEqual(sheet.max_row, 2)
            self.assertEqual(sheet["A2"].value, "Line%2F01\n공정 A/배관/EQ_001")
            self.assertEqual(sheet["B2"].value, "A001")
            sheet["D2"], sheet["E2"] = "Stream 1", "Pressure"
            book.save(xlsx)
        reordered = replace(joined, paths=(other, route))
        report = inspect_template(xlsx, replace(snap, tags={self.key: reordered}), {})
        self.assertEqual(report.entries[self.key].target, "Stream 1")
        self.assertEqual(report.changed, [])
        fewer = replace(snap, tags={self.key: self.sample})
        self.assertEqual(inspect_template(xlsx, fewer, {}).changed, [self.key])

    def test_standard_excel_partial_edit_preserves_unfilled_rows(self):
        xlsx = self.path / "partial.xlsx"
        template(xlsx, self.data, {})
        with closing(load_workbook(xlsx)) as book:
            sheet = book.active
            self.assertEqual(sheet["I2"].value, self.key[2])
            sheet["D3"], sheet["E3"] = "Stream 1", "Temperature"
            book.save(xlsx)
        report = inspect_template(xlsx, self.data, self.rules)
        self.assertEqual(report.skipped, len(self.data.tags) - 1)
        self.assertEqual(len(report.entries), 1)
        self.assertNotIn(self.key, report.entries)
        self.assertEqual((self.rules | report.entries)[self.key], self.rule)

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
        self.assertEqual(w.filter.currentText(), "매핑 완료")
        self.assertIn("수신 정상 6 / 9", w.health.text())
        w.alerts["이전 값"].click()
        file = self.path / "filtered.xlsx"
        with patch.object(w, "save_path", return_value=file):
            w.filtered_button.trigger()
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
        self.assertFalse(w.rules)
        w.input_unit.setText("barG")
        w.apply_button.click()
        self.assertEqual(w.rules, {self.key: replace(self.rule, input_unit="barG")})
        w.tabs.setCurrentIndex(1)
        self.assertEqual(w.items[self.key].text(2), "4.575")
        w.tabs.setCurrentIndex(0)
        w.clear_button.click()
        self.assertFalse(w.rules)
        path = self.path / "test.xlsx"
        template(path, self.data, self.rules)
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")), patch.object(gui.MappingReview, "exec", return_value=1):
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
                            rules[key] = make_rule(sample, f"Stream {n // 4 + 1}", f"Reading {n % 4}", sample.unit, unitless=not sample.unit)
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
