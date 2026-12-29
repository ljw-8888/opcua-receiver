"""Use synthetic identifiers only. No field register or server is needed."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from dataclasses import replace

from openpyxl import load_workbook

from bridge_engine import memory_snapshot
from test_equivalence import tag, URL
import source_rules as mapping
from mapping_diff import output_changes
from workbook import template, inspect_template, export_results


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = memory_snapshot(URL, "Connected", [tag(0), tag(1), tag(2)])
        self.a, self.b, self.c = self.snapshot.tags
        self.rules = {
            self.a: self.make(self.a, "HYCONIS", "Line A; Line B"),
            self.b: self.make(self.b, "HYSYS", "Line A"),
        }

    def make(self, key, origin, target):
        return mapping.make_rule(self.snapshot.tags[key], target, "Flow", "kg/hr",
                                 input_unit="kg/h", origin=origin)

    def test_qualified_outputs_and_missing_origin(self):
        mapping.validate(URL, self.rules)
        rows = mapping.translate(self.snapshot, "Live", self.rules)
        expanded = mapping.expand(rows, self.rules, URL)
        self.assertEqual(len(rows), 3)
        self.assertEqual(len(expanded), 4)
        self.assertEqual([(m.origin, m.target) for m in expanded if m.target],
                         [("HYCONIS", "Line A"), ("HYCONIS", "Line B"), ("HYSYS", "Line A")])
        self.assertEqual(expanded[0].value, 0)
        self.assertEqual(expanded[0].value, expanded[1].value)
        self.assertEqual(expanded[0].received_at, expanded[1].received_at)
        self.assertTrue(all(m.value is None for m in mapping.translate(self.snapshot, "Reconnecting", self.rules)))

    def test_duplicate_shared_target_and_partial_assignment(self):
        for origin in ("HYCONIS", ""):
            with self.assertRaises(ValueError):
                mapping.validate(URL, {**self.rules, self.c: self.make(self.c, origin, "Line B")})
        for names in ("; Line A", "Line A;Line A", "Line A;"):
            with self.assertRaises(ValueError):
                self.make(self.a, "HYSYS", names)
        with self.assertRaises(ValueError):
            self.make(self.a, "invalid", "Line B")
        other = {**self.rules, self.c: self.make(self.c, "HYSYS", "Line B")}
        mapping.validate(URL, other)
        self.assertEqual(len(output_changes(self.rules, other)), 1)

    def test_fraction_scale_and_changed_units(self):
        s = self.snapshot.tags[self.b]
        rule = mapping.make_rule(s, "A", "Fraction", "%", input_unit="fract.", origin="HYSYS")
        m = mapping.translate(self.snapshot, "Live", {self.b: rule})[1]
        self.assertEqual((m.value, m.unit), (100 * s.value, "%"))
        for value, status in ((1.1, "Out of range"), (None, "Unavailable")):
            snap = replace(self.snapshot, tags={self.b: replace(s, value=value)})
            row = mapping.translate(snap, "Live", {self.b: rule})[0]
            self.assertIsNone(row.value)
            self.assertEqual(row.status, status)
        self.assertFalse(rule.matches(replace(s, unit="%")))
        with self.assertRaises(ValueError):
            mapping.make_rule(s, "A", "Pressure", "barG", input_unit="barA")
        with self.assertRaises(ValueError):
            mapping.make_rule(s, "A", "Flow", "kg/h", input_unit="kg/s")

    def test_source_json_and_old_readers(self):
        with TemporaryDirectory() as tmp:
            filename = Path(tmp) / "rules.json"
            mapping.save_rules(filename, URL, self.rules)
            self.assertEqual(mapping.read_rules(filename), (URL, self.rules))
            with self.assertRaises(ValueError):
                mapping.base.read_rules(filename)
            data = json.loads(filename.read_text("utf-8"))
            data["rules"].append(data["rules"][0])
            filename.write_text(json.dumps(data), "utf-8")
            with self.assertRaises(ValueError):
                mapping.read_rules(filename)

    def test_workbook_roundtrip(self):
        with TemporaryDirectory() as tmp:
            filename = Path(tmp) / "template.xlsx"
            template(filename, self.snapshot, self.rules, backend=mapping)
            report = inspect_template(filename, self.snapshot, {}, backend=mapping)
            self.assertEqual(report.entries, self.rules)
            with self.assertRaises(ValueError):
                inspect_template(filename, self.snapshot, {})
            rows = mapping.translate(self.snapshot, "Live", self.rules)
            results = Path(tmp) / "results.xlsx"
            export_results(results, self.snapshot, self.rules, dict(zip(self.snapshot.tags, rows)), backend=mapping)
            book = load_workbook(results, read_only=True)
            try:
                values = list(book.active.values)
                self.assertEqual(len(values), 5)
                self.assertEqual([r[-1] for r in values[1:]], ["HYCONIS", "HYCONIS", "HYSYS", None])
            finally:
                book.close()

    def test_old_rules_remain_portable(self):
        sample = self.snapshot.tags[self.a]
        legacy = {self.a: mapping.make_rule(sample, "Line A", "Pressure", input_unit="barG")}
        with TemporaryDirectory() as tmp:
            filename = Path(tmp) / "legacy.json"
            mapping.save_rules(filename, URL, legacy)
            self.assertEqual(mapping.base.read_rules(filename), (URL, legacy))
