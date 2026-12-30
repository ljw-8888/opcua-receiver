"""Run with Python and usd-core: python kit-tools/test_measurement_api.py"""
import sys
import unittest
from dataclasses import replace
from pathlib import Path

from pxr import Vt

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "shared"))
from usda_translator.measurements import _publish, get_latest_measurements
from usda_translator.mapping import make_rule, load_rules
from usda_translator.telemetry import read_snapshot


class MeasurementApiTests(unittest.TestCase):
    def setUp(self):
        _publish(None)
        self.addCleanup(_publish, None)
        self.snapshot = read_snapshot(ROOT / "kit-tools/fixtures/telemetry.usda")
        self.rules = load_rules(ROOT / "kit-tools/fixtures/telemetry-mapping.json", self.snapshot.source)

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

    def test_reordered_values_are_identified_by_target_and_quantity(self):
        tags = {k: replace(v, state="Current") for k, v in reversed(self.snapshot.tags.items())}
        _publish(replace(self.snapshot, tags=tags), "Live", self.rules)
        by_field = {(m.target, m.quantity): m.value for m in get_latest_measurements()}
        self.assertEqual(by_field[("Stream 1", "Pressure")], 4.575)
        self.assertEqual(by_field[("Stream 10", "Pressure")], 5.25)

    def test_duplicate_targets_do_not_publish_a_random_value(self):
        sample = next(iter(self.snapshot.tags.values()))
        tags = {
            (self.snapshot.source, uri, "s=Stream/1/Pressure"): replace(sample, value=n, state="Current")
            for uri, n in [("urn:plant", 0), ("urn:sim", 7)]
        }
        rules = {k: make_rule(v, "Stream 1", "Pressure") for k, v in tags.items()}
        _publish(replace(self.snapshot, tags=tags), "Live", rules)
        self.assertEqual([(m.status, m.value) for m in get_latest_measurements()], [("Duplicate", None)] * 2)


if __name__ == "__main__":
    unittest.main()
