"""Run with Python and usd-core: python kit-tools/test_measurement_api.py"""
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

from pxr import Vt

EXT = Path(__file__).resolve().parents[1] / "exts" / "hd.usda.translator"
sys.path.insert(0, str(EXT))
from hd_usda_translator import get_latest_measurements
from hd_usda_translator.badges import BadgeField, group_measurements
from hd_usda_translator.measurements import _publish
from hd_usda_translator.mapping import make_rule, load_rules
from hd_usda_translator.overlay import ScreenBadge
from hd_usda_translator.telemetry import read_snapshot


class MeasurementApiTests(unittest.TestCase):
    def setUp(self):
        _publish(None)
        self.addCleanup(_publish, None)
        self.snapshot = read_snapshot(EXT / "docs/examples/telemetry.usda")
        self.rules = load_rules(EXT / "docs/examples/telemetry-mapping.json", self.snapshot.source)

    def test_stopped_file_retains_all_rows_and_clear_drops_them(self):
        self.assertEqual(get_latest_measurements(), ())
        _publish(self.snapshot, "Stopped", self.rules)
        rows = get_latest_measurements()
        self.assertEqual(len(rows), len(self.snapshot.tags))
        self.assertTrue(all(m.status == "Stopped" and m.value is None for m in rows))
        _publish(None)
        self.assertEqual(get_latest_measurements(), ())

    def test_all_tags_are_published_together_and_age_without_a_file_change(self):
        sample = next(iter(self.snapshot.tags.values()))
        tags = {
            (self.snapshot.source, "urn:example", f"s=Stream/{n}/Pressure"):
                replace(sample, value=n, state="Current", quality="Good")
            for n in range(100)
        }
        snapshot = replace(self.snapshot, tags=tags)
        rules = {key: make_rule(v, f"Stream {n}", "Pressure") for n, (key, v) in enumerate(tags.items())}
        _publish(snapshot, "Live", rules)
        live = get_latest_measurements()
        self.assertEqual([row.value for row in live], list(range(100)))
        _publish(snapshot, "Live", rules)
        self.assertIs(get_latest_measurements(), live)
        _publish(snapshot, "No update", rules)
        self.assertTrue(all(m.value is None and m.status == "No update" for m in get_latest_measurements()))
        self.assertEqual(live[0].value, 0)

    def test_array_values_do_not_share_mutable_storage_with_the_reader(self):
        sample = next(iter(self.snapshot.tags.values()))
        values = Vt.IntArray([3, 4])
        key = (self.snapshot.source, "urn:example", "s=Equipment/1/Array")
        snapshot = replace(self.snapshot, tags={key: replace(sample, value=values, state="Current", quality="Good")})
        _publish(snapshot, "Live", {key: make_rule(sample, "Array", "Values")})
        values[0] = 9
        self.assertEqual(get_latest_measurements()[0].value, (3, 4))

    def test_unknown_source_requires_a_mapping_even_before_loading_json(self):
        sample = next(iter(self.snapshot.tags.values()))
        key = (self.snapshot.source, "urn:plant", "i=1001")
        snapshot = replace(self.snapshot, tags={key: replace(sample, state="Current", quality="Good")})
        for rules in (None, {}):
            _publish(snapshot, "Live", rules)
            row, = get_latest_measurements()
            self.assertEqual((row.status, row.value), ("Unmapped", None))

    def test_overlay_matches_translated_fields_across_reordering_and_source_address_changes(self):
        badge = ScreenBadge.__new__(ScreenBadge)
        badge.status = SimpleNamespace(text="")
        badge.lines = [SimpleNamespace(text="") for _ in range(3)]
        selected = {0: BadgeField("Stream 1", "Temperature"), 1: BadgeField("Stream 10", "Pressure"),
                    2: BadgeField("Stream 1", "Pressure")}
        tags = {(endpoint, "urn:new", node): replace(sample, state="Current")
                for (endpoint, _, node), sample in reversed(self.snapshot.tags.items())}
        rules = {(e, "urn:new", n): rule for (e, _, n), rule in self.rules.items()}
        _publish(replace(self.snapshot, tags=tags), "Live", rules)
        badge.refresh(selected, group_measurements(get_latest_measurements()), "Live", "")
        self.assertEqual([line.text for line in badge.lines], [
            "Stream 1 Temperature: 0.57 degC", "Stream 10 Pressure: 5.25 barG", "Stream 1 Pressure: 4.575 barG"])
        _publish(self.snapshot, "Stopped", self.rules)
        badge.refresh(selected, group_measurements(get_latest_measurements()), "Stopped", "")
        self.assertEqual(badge.lines[0].text, "Stream 1 Temperature: Stopped")

    def test_overlay_reports_duplicates_and_respects_an_explicit_source(self):
        sample = next(iter(self.snapshot.tags.values()))
        node = "s=Stream/1/Pressure"
        tags = {
            (self.snapshot.source, uri, node): replace(sample, value=n, state="Current")
            for uri, n in [("urn:plant", 0), ("urn:sim", 7), ("urn:other", 4)]
        }
        rules = {k: make_rule(v, "Stream 1", "Pressure") for k, v in tags.items()}
        _publish(replace(self.snapshot, tags=tags), "Live", rules)
        self.assertEqual([(m.status, m.value) for m in get_latest_measurements()], [("Duplicate", None)] * 3)
        badge = ScreenBadge.__new__(ScreenBadge)
        badge.lines = [SimpleNamespace(text=""), SimpleNamespace(text="")]
        badge.status = SimpleNamespace(text="")
        selected = {0: BadgeField("Stream 1", "Pressure"), 1: BadgeField("Stream 1", "Pressure", ("urn:plant", node))}
        fields = group_measurements(get_latest_measurements())
        badge.refresh(selected, fields, "Live", "")
        self.assertEqual(badge.lines[0].text, "Stream 1 Pressure: 태그 중복")
        selected[0] = BadgeField("Stream 1", "Pressure", ("urn:sim", node))
        badge.refresh(selected, fields, "Live", "")
        self.assertEqual(badge.lines[0].text, "Stream 1 Pressure: 7 barG [urn:sim]")
        self.assertEqual(badge.lines[1].text, "Stream 1 Pressure: 0 barG [urn:plant]")
        self.assertEqual(len(get_latest_measurements()), 3)
        _publish(self.snapshot, "Stopped", self.rules)
        badge.refresh(selected, group_measurements(get_latest_measurements()), "Stopped", "")
        self.assertIn("No tag", badge.lines[0].text)
        _publish(None)
        badge.refresh(selected, group_measurements(get_latest_measurements()), None, "File unavailable")
        self.assertEqual(badge.status.text, "File unavailable")
        self.assertIn("—", badge.lines[1].text)


if __name__ == "__main__":
    unittest.main()
