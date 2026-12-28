"""No server needed. Compare immutable readings from memory and a real USDA round trip."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from bridge_engine import memory_snapshot
from hd_usda_translator.mapping import make_rule, make_exclusion
from hd_usda_translator.telemetry import publication_status, read_snapshot
from hd_usda_translator.measurements import translate
from latest_usda import UsdaOutput

URL = "opc.tcp://example.invalid:4840"


def tag(index, **overrides):
    uri = "urn:plant:" + str(index % 3)
    identifier = f"i={1000+index//3}" if index % 6 < 3 else f"s=CODE/{index//3}"
    branch = [dict(identifier="i=" + str(k), namespace_uri=uri, kind="Object",
                   browse_name=f"층{k}", browse_uri=uri, display_name="") for k in range(index % 9)]
    branch.append(dict(namespace_uri=uri, identifier=identifier, browse_name="X17",
                       browse_uri=uri, display_name="압력", kind="Variable"))
    route = [branch]
    if index % 5 == 2 and len(branch) > 1:
        route.append(branch[1:])
    row = dict(namespace_uri=uri, identifier=identifier, metric="X17", unit="",
               data_type="Double", value_type="Double", source=URL, connection="Connected",
               value=index / 1024, dimensions=None, quality="Good", source_timestamp="",
               received_at="2026-01-01T00:00:00.012+00:00", browse_name="X17",
               browse_uri=uri, server_display_name="압력", server_unit="",
               browse_paths=json.dumps(route, ensure_ascii=False))
    row.update(overrides)
    return row


class Equivalence(unittest.TestCase):
    def pair(self, rows, rules, state="Connected", publishing=True):
        a = memory_snapshot(URL, state, rows, publishing=publishing)
        with TemporaryDirectory() as folder:
            path = Path(folder) / "comparison.usda"
            UsdaOutput(path, period=1).save(URL, state, publishing, rows)
            b = read_snapshot(path)
        self.assertEqual(a.tags.keys(), b.tags.keys())
        for k, s in a.tags.items():
            self.assertEqual(s.paths, b.tags[k].paths)
            self.assertEqual(s.prim_path, b.tags[k].prim_path)
            self.assertEqual(s.state, b.tags[k].state)
        mapped = translate(a, publication_status(a, 10), rules)
        self.assertEqual(mapped, translate(b, publication_status(b, 10), rules))
        return mapped

    def test_multiple_uris_and_depths(self):
        rows = [tag(i) for i in range(500)]
        snapshot = memory_snapshot(URL, "Connected", rows)
        self.assertEqual(len({k[1] for k in snapshot.tags}), 3)
        self.assertEqual({len(s.paths[0]) for s in snapshot.tags.values()}, set(range(1, 10)))
        rules = {key: make_rule(sample, f"Stream {i}", "Ratio", "%", input_unit="fraction")
                 for i, (key, sample) in enumerate(snapshot.tags.items())}
        results = self.pair(rows, rules)
        self.assertEqual(len(results), 500)
        self.assertEqual([m.value for m in results], [i/1024*100 for i in range(500)])
        self.assertEqual(results[0].status, "Live")

    def test_states_and_rule_changes(self):
        rows = [tag(i) for i in range(14)]
        pairs = list(memory_snapshot(URL, "Connected", rows).tags.items())
        rules = {k: make_rule(s, str(min(i, 10)), "Pressure", "barG", input_unit="barG")
                 for i, (k, s) in enumerate(pairs[:12])}
        rules[pairs[12][0]] = make_exclusion(pairs[12][1])
        rows[1].update(quality="BadOutOfService")
        rows[2].update(received_at="", value=None, quality="Missing")
        rows[3].update(unit_changed=True, server_unit="Pa", unit="barG")
        rows[4].update(browse_name="Y99")
        rows[5].update(value=None)
        rows[6].update(connection="Reconnecting")
        rows[7].update(received_at="", quality="BadNoData", value=None)
        rows[8].update(quality="Uncertain")
        rows[9].update(value=1.1)
        rules[pairs[9][0]] = make_rule(pairs[9][1], "9", "Ratio", "%", input_unit="fraction")
        readings = self.pair(rows, rules)
        self.assertEqual([m.status for m in readings], [
            "Live", "BadOutOfService", "Waiting", "Check unit", "Mapping changed",
            "Unavailable", "Stale", "Unavailable", "Uncertain", "Out of range",
            "Duplicate", "Duplicate", "Excluded", "Unmapped"])
        self.assertTrue(all(m.value is None for m in readings[1:]))
        for state, publishing in [("Disconnected", True), ("Reconnecting", True), ("Connected", False)]:
            readings = self.pair(rows, rules, state, publishing)
            self.assertTrue(all(m.value is None for m in readings))

    def test_scalar_array_and_unsupported_types(self):
        values = [("Boolean", False), ("Float", 12.345671), ("Double", 0.1),
                  ("Int32", -10), ("UInt64", 2**60), ("String", "한글"),
                  ("Double", [1., 2.]), ("Float", [0.1, 0.2]), ("ByteString", b"abc")]
        rows = [tag(i, data_type=t, value_type=t, value=v) for i, (t, v) in enumerate(values)]
        rules = {key: make_rule(sample, str(i), "Value", unitless=True)
                 for i, (key, sample) in enumerate(memory_snapshot(URL, "Connected", rows).tags.items())}
        results = self.pair(rows, rules)
        self.assertEqual(results[6].value, (1., 2.))
        self.assertEqual(results[-1].status, "Unavailable")

    def test_reject_mixed_endpoints_and_duplicate_addresses(self):
        for rows in ([tag(0), tag(0)], [tag(1, source=URL+"/other")]):
            with self.assertRaises(ValueError):
                memory_snapshot(URL, "Connected", rows)


if __name__ == "__main__":
    unittest.main(verbosity=2)
