"""Exercise the same Bridge core as the extension with no Omniverse or OPC UA host."""
import asyncio
import json
from dataclasses import asdict, replace
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "exts/opcua.bridge"))
sys.path.append(str(ROOT / "bridge"))

import opcua_bridge as api
from opcua_bridge.controller import Bridge, category, parent_label, search_rows, compare_sources, by_key, review_detail
from opcua_bridge.integration import change_kind, import_summary, match_import, mapping_report, rule_usage
from opcua_bridge.core.telemetry import Segment
from opcua_bridge.core.bridge_engine import memory_snapshot
from opcua_bridge.core.live_session import Frame
from opcua_bridge.core.mapping import make_rule
from opcua_bridge.core.measurements import translate
from opcua_bridge.core.project import load_project
from opcua_bridge.core.tag_catalog import address_key
from opcua_bridge.core import workbook, source_rules as sources
from test_equivalence import tag, URL
from bridge_engine import memory_snapshot as desktop_snapshot
from usda_translator.measurements import translate as desktop_translate
from usda_translator.mapping import make_rule as desktop_rule


def mapped(snapshot, fn):
    return {key: fn(s, f"Stream {index}", "Ratio", "%", input_unit="fraction")
            for index, (key, s) in enumerate(snapshot.tags.items())}


class BridgeChecks(unittest.TestCase):
    def test_shared_sensor_filter_and_export_match_api(self):
        from openpyxl import load_workbook
        snap = memory_snapshot(URL, "Connected", [tag(0), tag(1), tag(2)])
        a, b, c = snap.tags
        rules = {a: sources.make_rule(snap.tags[a], "Stream 4; Stream 5; Stream 6; Stream 7", "Mass Flow",
                                      "kg/hr", origin="HYCONIS"),
                 b: sources.make_rule(snap.tags[b], "Stream 7", "Mass Flow", "kg/hr", origin="HYSYS")}
        rows = sources.translate(snap, "Live", rules)
        frame = Frame(None, rules, snap, rows, {}, {}, outputs=sources.expand(rows, rules, URL))
        data = by_key(frame, outputs=True)
        self.assertEqual(tuple(data.values()), frame.outputs)
        self.assertEqual(len(data), 6)
        self.assertEqual(search_rows(frame, "Stream 7", origin="HYCONIS")[0], [a])
        keys, counts, _ = search_rows(frame, "Stream 7 Mass Flow", origin="HYCONIS", outputs=True)
        self.assertEqual(keys, [(*a, "Stream 7")])
        self.assertEqual(counts["매핑 완료"], 4)
        self.assertEqual(len(compare_sources(frame, "Stream 7")["Stream 7", "Mass Flow"]), 2)
        self.assertEqual(search_rows(frame, state="미매핑", outputs=True)[0], [(*c, "")])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "filtered.xlsx"
            self.assertEqual(workbook.export_outputs(path, snap, rules, [data[k] for k in keys]), 1)
            book = load_workbook(path, read_only=True)
            try:
                header, item = book.active.values
                self.assertEqual(item[:3], ("Stream 7", "Mass Flow", 0))
                self.assertEqual(item[-1], "HYCONIS")
                self.assertEqual(item[11], a[2])
            finally:
                book.close()

    def test_saved_rules_and_subscription_are_independent(self):
        snap = memory_snapshot(URL, "Connected", [tag(1), tag(2)])
        rules = mapped(snap, make_rule)
        a, b = rules
        partial = memory_snapshot(URL, "Connected", [tag(1)])
        frame = Frame(None, rules, partial, (), {}, {})
        self.assertIn("미사용 1개", rule_usage(rules, {address_key(*a[1:])}))
        note, lines = mapping_report(URL, rules, frame)
        self.assertIn("변경 없음", note)
        self.assertIn("미사용 규칙 1개", note)
        self.assertNotIn("누락", note)
        alt = "opc.tcp://another.example:4840"
        other = {(alt, *k[1:]): v for k, v in rules.items()}
        note, lines = mapping_report(alt, other, frame)
        self.assertIn("서버 주소 다름", note)
        self.assertIn("변경 없음", note)
        self.assertTrue(all(k[0] == alt for k in other))
        note, lines = mapping_report(URL, {(URL, "urn:changed", "s=new"): rules[a], b: rules[b]}, frame)
        self.assertIn("원본 변경 1개", note)
        self.assertTrue(any("Namespace URI" in line and "urn:changed" in line for line in lines))
        self.assertTrue(any("NodeId" in line and "s=new" in line for line in lines))
        note, _ = mapping_report(URL, {a: replace(rules[a], signature="other"), b: rules[b]}, frame)
        self.assertIn("원본 정보 변경 1개", note)

    def test_review_shows_changes_against_server(self):
        saved = dict(browse_name="A", server_unit="kPa", unit_override="", data_type="Double",
                     namespace_uri="urn:test", node_id="i=14", routes=[])
        current = dict(saved, server_unit="Pa", data_type="Float", browse_name="B")
        lines = review_detail(saved, current)
        for name, before, after in (("서버 단위", "kPa", "Pa"), ("자료형", "Double", "Float"), ("태그명", "A", "B")):
            self.assertTrue(any(name in line and before in line and after in line for line in lines))
        self.assertIn("미조회", review_detail(saved, None)[0])
        prior = [["urn:test", "s=old", "urn:test", "Area"], ["urn:test", "i=14", "urn:test", "A"]]
        current = dict(saved, paths=[[dict(namespace_uri="urn:test", identifier="s=new", browse_uri="urn:test",
                                          browse_name="Area"),
                                    dict(namespace_uri="urn:test", identifier="i=14", browse_uri="urn:test",
                                         browse_name="A")]])
        lines = review_detail(dict(saved, routes=[prior]), current)
        self.assertTrue(any("s=old" in line and "s=new" in line for line in lines))

    def test_one_sensor_many_targets_and_independent_sources(self):
        from unittest.mock import patch
        snap = memory_snapshot(URL, "Connected", [tag(0), tag(1), tag(2)])
        a, b, c = snap.tags
        rules = {
            a: sources.make_rule(snap.tags[a], "Stream 1; Stream 10", "Pressure", "barG", origin="HYCONIS"),
            b: sources.make_rule(snap.tags[b], "Stream 1", "Pressure", "barG", origin="HYSYS"),
            c: sources.make_rule(snap.tags[c], "Stream 1", "Ratio", "%", origin="HYSYS", input_unit="fract."),
        }
        sources.validate(URL, rules)
        rows = sources.translate(snap, "Live", rules)
        outputs = sources.expand(rows, rules, URL)
        frame = Frame(None, rules, snap, rows, {}, {}, outputs=outputs)
        owner = Bridge.__new__(Bridge)
        owner.rx, owner.closed = SimpleNamespace(frame=frame), False
        with patch.object(api, "_owner", owner):
            self.assertEqual(len(api.get_latest_measurements()), 4)
            self.assertEqual([m.value for m in api.get_latest_measurements("HYCONIS")], [0, 0])
            self.assertEqual([m.value for m in api.get_latest_measurements("HYSYS")], [1/1024, 200/1024])
            self.assertEqual(api.get_latest_measurements(""), ())
            with self.assertRaises(ValueError):
                api.get_latest_measurements("other")
            self.assertEqual(search_rows(frame, "Stream 10")[0], [a])
            self.assertEqual(search_rows(frame, "Stream 1", origin="HYSYS")[0], [b, c])
            self.assertEqual(len(compare_sources(frame, "Stream 1")), 2)
            self.assertEqual(set(compare_sources(frame)["Stream 10", "Pressure"]), {"HYCONIS"})
            self.assertEqual(len(compare_sources(frame)["Stream 1", "Pressure"]), 2)
            owner.closed = True
            self.assertFalse(api.get_latest_measurements("HYCONIS"))

    def test_recheck_other_endpoint(self):
        before = memory_snapshot(URL, "Connected", [tag(i) for i in range(1, 6)])
        rules = mapped(before, make_rule)
        dest = "opc.tcp://internal.example:4840"
        rows = [tag(1), tag(2, browse_paths="[]"), tag(3, data_type="Float"),
                tag(4, namespace_uri="urn:different", browse_paths="[]"), tag(5, unit="kPa")]
        now = memory_snapshot(dest, "Connected", [dict(r, source=dest) for r in rows])
        entries, missing, changed = match_import(URL, rules, now)
        self.assertEqual((len(entries), missing, changed), (1, 1, 3))
        self.assertEqual(next(iter(entries)), (dest, tag(1)["namespace_uri"], tag(1)["identifier"]))
        self.assertTrue(all(key[0] == URL for key in rules))

    def test_selected_counts_ignore_unchecked_rows(self):
        rules = mapped(memory_snapshot(URL, "Connected", [tag(1), tag(2), tag(3)]), make_rule)
        a, b, c = rules
        prior = {b: replace(rules[b], target="before"), c: rules[c]}
        kinds = {k: change_kind(prior, k, r) for k, r in rules.items()}
        self.assertEqual(list(kinds.values()), ["신규", "변경", "동일"])
        self.assertIn("신규 1    변경 1    동일 0", import_summary(kinds, {a, b}))
        self.assertIn("선택 0개", import_summary(kinds, set()))

    def test_guide_reads_once_and_replaces_removed_changed_or_invalid_rows(self):
        from unittest.mock import patch
        guide = (ROOT / "exts/opcua.bridge/docs/graphics.md").read_text(encoding="utf8")
        snippets = [block.split("```", 1)[0] for block in guide.split("```python\n")[1:]]
        scope = {}
        for code in snippets:
            if "def read_values(" in code or "def on_readings(" in code:
                exec(compile(code, "graphics.md", "exec"), scope)
        obj = SimpleNamespace()
        row = SimpleNamespace(target="Stream 1", quantity="Pressure", value=0, unit="barG", status="Live")
        other = SimpleNamespace(**(vars(row) | {"target": "Stream 10", "value": 5}))
        cases = [
            ((other, row), 0), ((row, row), None), ((), None),
            ((SimpleNamespace(**(vars(row) | {"unit": "Pa"})),), None),
            ((SimpleNamespace(**(vars(row) | {"status": "Bad"})),), None),
            ((SimpleNamespace(**(vars(row) | {"value": None})),), None),
            ((row, other), 0), ((other,), None),
        ]
        with patch.object(api, "get_latest_measurements") as read:
            with self.assertRaises(TypeError):
                scope["read_values"]()
            read.assert_not_called()
            for rows, expected in cases:
                read.return_value = rows
                scope["on_readings"](obj, "Connected", "Live", scope["read_values"]("HYCONIS"))
                read.assert_called_with("HYCONIS")
                self.assertEqual(obj.pressure, expected)
            self.assertEqual(read.call_count, len(cases))
            scope["read_values"]("HYSYS")
            read.assert_called_with("HYSYS")
            read.return_value = (row, row)
            self.assertEqual(scope["read_values"]("")[("Stream 1", "Pressure")][2], "Duplicate")
            read.assert_called_with("")

    def test_public_calls_do_not_open_settings_for_disconnect(self):
        from unittest.mock import Mock, patch
        owner = Mock()
        owner.request_disconnect.return_value = True
        owner.connection_state.return_value = "Connected"
        owner.reception_state.return_value = "Stopped"
        with patch.object(api, "_owner", owner):
            self.assertEqual(api.get_connection_state(), "Connected")
            self.assertEqual(api.get_reception_state(), "Stopped")
            self.assertTrue(api.request_disconnect())
            owner.request_disconnect.assert_called_once_with()
            owner.show.assert_not_called()
            api.show_settings()
            owner.show.assert_called_once_with()

    def test_show_the_parent_of_each_tag_and_keep_full_paths(self):
        def route(*names):
            return tuple(Segment("urn:test", "s=" + n, n, "", "", "") for n in names)
        sample = next(iter(memory_snapshot(URL, "Connected", [tag(1)]).tags.values()))
        a = route("Objects", "Plant", "A", "Tank", "X1")
        b = route("Objects", "Plant", "B", "Tank", "X1")
        dual = replace(sample, paths=(a, b))
        self.assertEqual(parent_label(dual), "Plant › A › Tank")
        self.assertEqual(parent_label(dual, "Plant B Tank X1"), "Plant › B › Tank")
        self.assertEqual(dual.paths, (a, b))
        self.assertEqual(parent_label(replace(sample, paths=(route("Objects", "X1"),))), "Objects")
        self.assertEqual(parent_label(replace(sample, paths=())), "")

    def test_memory_matches_windows(self):
        tags = [tag(i) for i in range(500)]
        snapshot = memory_snapshot(URL, "Connected", tags)
        desktop = desktop_snapshot(URL, "Connected", tags)
        rules = mapped(snapshot, make_rule)
        rows = translate(snapshot, "Live", rules)
        expected = desktop_translate(desktop, "Live", mapped(desktop, desktop_rule))
        self.assertEqual([asdict(m) for m in rows], [asdict(m) for m in expected])
        self.assertEqual(rows[0].value, 0)
        self.assertEqual(len({m.namespace_uri for m in rows}), 3)
        self.assertEqual(len({len(s.paths[0]) for s in snapshot.tags.values()}), 9)
        frame = Frame(None, rules, snapshot, rows, {}, {})
        result, counts, hidden = search_rows(frame, "Stream 1 Ratio")
        self.assertEqual(len(result), 1)
        self.assertEqual(counts["매핑 완료"], 500)
        self.assertEqual(hidden, 0)
        self.assertTrue(all(m.value is None for m in translate(snapshot, "Reconnecting", rules)))
        with tempfile.TemporaryDirectory() as temp:
            file = Path(temp) / "sample.xlsx"
            workbook.template(file, snapshot, rules)
            self.assertEqual(workbook.read_template(file, snapshot, {}), rules)

    def test_duplicate_and_stale(self):
        snapshot = memory_snapshot(URL, "Connected", [tag(1), tag(2)])
        rules = mapped(snapshot, make_rule)
        a, b = rules
        rules[b] = replace(rules[b], target=rules[a].target)
        self.assertTrue(all(m.value is None and category(m) == "오류"
                            for m in translate(snapshot, "Live", rules)))
        rules[b] = replace(rules[b], target="Other", signature="0"*64, route_signatures=())
        m = translate(snapshot, "Live", rules)[1]
        self.assertIsNone(m.value)
        self.assertEqual(category(m), "확인 필요")

    def test_no_stale_provider(self):
        self.assertEqual(api.get_latest_measurements(), ())
        self.assertFalse(api.request_disconnect())
        self.assertEqual(api.get_connection_state(), "Disconnected")
        self.assertEqual(api.get_reception_state(), "Stopped")

    def test_reconnection_never_advertises_old_values_as_live(self):
        rx = SimpleNamespace(state="Connected", selected=["X17"], frame=None)
        b = Bridge.__new__(Bridge)
        b.rx, b.closed = rx, False
        self.assertEqual(b.reception_state(), "Waiting")
        rx.frame = SimpleNamespace(snapshot=SimpleNamespace(connection="Connected"))
        self.assertEqual(b.reception_state(), "Live")
        rx.state = "Reconnecting"
        self.assertEqual(b.reception_state(), "Reconnecting")
        rx.frame.snapshot.connection = "Reconnecting"
        rx.state = "Connected"
        self.assertEqual(b.reception_state(), "Waiting")
        rx.selected.clear()
        self.assertEqual(b.reception_state(), "Stopped")


class ConnectionScreen(unittest.IsolatedAsyncioTestCase):
    """Exercise connection entry points without a Kit window or network."""

    async def asyncSetUp(self):
        from unittest.mock import patch

        class StringModel:
            def __init__(self, value):
                self.as_string = value

            def set_value(self, value):
                self.as_string = value

        ui = SimpleNamespace(SimpleStringModel=StringModel)
        with patch.dict(sys.modules, {"omni": SimpleNamespace(ui=ui), "omni.ui": ui}):
            from opcua_bridge.panel import Panel, comparison_summary
        self.comparison_summary = comparison_summary
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name) / "plant.project.json"
        self.prefs = Path(tmp.name) / "preferences.json"
        self.prefs.write_text(json.dumps(dict(recent=str(self.project), start=True,
                                              restore=True, approved="old")), encoding="utf-8")
        self.panel = Panel(asyncio.get_running_loop(), self.prefs)
        self.addAsyncCleanup(self.panel.b.shutdown)

    async def test_export_before_subscription_uses_refreshed_tag_metadata(self):
        from unittest.mock import AsyncMock, patch
        p = self.panel
        p.b.endpoint = URL
        key = address_key("urn:example", "i=1")
        tag = dict(identifier=key, namespace_uri="urn:example", node_id="i=1",
                   browse_name="A", server_unit="", data_type="")
        p.b.rx.tags = [tag]
        p.b.chosen.add(key)
        async def lookup(_):
            p.b.rx.tags = [dict(tag, data_type="Double", server_unit="bar")]
        with patch.object(p.b.rx, "metadata", AsyncMock(side_effect=lookup)) as read, patch.object(p, "pick") as pick:
            p.save_selection()
            await pick.call_args.args[1](self.project)
            row = json.loads(self.project.read_text(encoding="utf-8"))["tags"][0]
            self.assertEqual((row["data_type"], row["server_unit"]), ("Double", "bar"))
            await p.export_tags({key})
            read.assert_awaited_once_with({key})
        self.assertEqual(p.b.progress, "")

    async def test_file_errors_point_to_the_correct_menu(self):
        p = self.panel
        p.b.endpoint = URL
        p.b.save(self.project)
        with self.assertRaisesRegex(ValueError, "기존 설정 불러오기"):
            await p.import_selection(self.project)
        self.assertEqual(p.read_mapping(self.project), (URL, {}))
        self.project.write_text(json.dumps(dict(version=1, tags=[], endpoint=URL)), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "목록 관리"):
            p.read_mapping(self.project)
        p.b.endpoint = URL + "/other"
        with self.assertRaisesRegex(ValueError, "서버 주소"):
            await p.import_selection(self.project)
        self.project.write_text(json.dumps(dict(rules=[])), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "태그 매핑"):
            await p.import_selection(self.project)

    async def test_selection_legacy_metadata_and_known_type_are_distinct(self):
        from unittest.mock import AsyncMock, patch
        p = self.panel
        p.b.endpoint = URL
        rows = [dict(namespace_uri="urn:example", node_id=f"i={i}", routes=[], browse_name="A",
                     server_unit="", data_type=t, alias="", unit_override="") for i, t in enumerate(("", "Float"))]
        self.project.write_text(json.dumps(dict(version=1, tags=rows, endpoint=URL)), encoding="utf-8")
        with patch.object(p.b, "review", AsyncMock(return_value=(0, [], [], []))) as review:
            await p.import_selection(self.project)
        records = review.await_args.args[0]
        self.assertTrue(records[address_key("urn:example", "i=0")]["metadata_pending"])
        self.assertNotIn("metadata_pending", records[address_key("urn:example", "i=1")])

    async def test_comparison_counts_mapped_sources_not_available_values(self):
        groups = {
            ("Stream 1", "Pressure"): {"HYCONIS": None, "HYSYS": 0},
            ("Stream 1", "Temperature"): {"HYCONIS": 10},
            ("Stream 2", "Pressure"): {"HYSYS": 20},
            ("Stream 3", "Pressure"): {"HYSYS": 15},
        }
        summary = self.comparison_summary(groups)
        for count in ("측정 항목 4개", "실측과 해석 모두 매핑 1개", "실측만 매핑 1개", "해석만 매핑 2개"):
            self.assertIn(count, summary)
        self.assertIn("측정 항목 0개", self.comparison_summary({}))

    async def test_before_and_during_subscription_columns(self):
        p = self.panel
        p.tab = 1
        self.assertEqual(p.headings(), ("태그", "서버 경로", "NodeId", "단위"))
        p.b.rx.selected = {"tag"}
        self.assertIn("시각 (KST)", p.headings())
        p.small = True
        self.assertIn("수신값", p.headings())
        self.assertNotIn("시각 (KST)", p.headings())
        p.narrow = True
        self.assertEqual(p.headings(), ("태그", "서버 경로", "수신값", "단위", "품질"))
        self.assertGreaterEqual(p.tag_width("수신값"), 100)
        p.b.rx.selected = set()
        self.assertIn("NodeId", p.headings())

    async def test_legacy_preferences_only_restore_the_shortcut(self):
        p = self.panel
        self.assertTrue(p.home)
        self.assertIsNone(p.b.rx.worker)
        self.assertIsNone(p.b.project_path)
        self.assertEqual(p.recent, self.project)
        p.b.endpoint = URL
        p.b.save(self.project)
        p.remember()
        self.assertEqual(json.loads(self.prefs.read_text(encoding="utf-8")), {"recent": str(self.project)})

    async def test_disconnect_returns_home_and_recent_connection_resumes_matching_tags(self):
        from unittest.mock import AsyncMock, patch
        p = self.panel
        p.b.endpoint = URL
        entry = dict(namespace_uri="urn:example", node_id="i=4", routes=[], browse_name="A",
                     server_unit="", data_type="Double", alias="", unit_override="")
        p.b.records = {address_key("urn:example", "i=4"): entry}
        p.b.needs_review = True
        p.b.save(self.project)
        p.remember()
        p.configure()
        p.set_home(False)
        await p.disconnect(None)
        self.assertTrue(p.home)
        self.assertFalse(p.dirty())
        self.assertEqual(p.latest(), ())
        with patch.object(p.b, "connect", AsyncMock(return_value=(1, [], [], []))), \
                patch.object(p.b, "approve") as approve, patch.object(p.b, "start") as start:
            await p.new_setup(p.recent)
            self.assertFalse(p.home)
            approve.assert_called_once()
            start.assert_called_once()

    async def test_unsaved_setup_survives_disconnect_and_requires_confirmation(self):
        from unittest.mock import patch
        p = self.panel
        p.reset()
        p.set("endpoint", URL)
        p.b.endpoint = URL
        await p.disconnect(None)
        self.assertTrue(p.home)
        self.assertTrue(p.dirty())
        with patch.object(p, "confirm") as confirm:
            p.new_setup()
            confirm.assert_called_once()
        p.resume_setup()
        self.assertFalse(p.home)
        self.assertEqual(p.value("endpoint"), URL)
        self.assertIsNone(p.b.rx.worker)

    async def test_pending_review_does_not_replace_recent_project(self):
        from unittest.mock import AsyncMock, patch
        p = self.panel
        p.b.endpoint = URL
        p.b.save(self.project)
        p.remember()
        other = self.project.with_name("changed.project.json")
        entry = dict(namespace_uri="urn:example", node_id="i=4", routes=[], browse_name="A",
                     server_unit="", data_type="Double", alias="", unit_override="")
        p.b.records = {address_key("urn:example", "i=4"): entry}
        p.b.needs_review = True
        p.b.save(other)
        p.reset()
        p.set_home(True)
        with patch.object(p.b, "connect", AsyncMock(return_value=(0, ["i=4"], [], []))), \
                patch.object(p, "visible", return_value=True), patch.object(p, "confirm") as confirm:
            await p.new_setup(other)
            confirm.assert_called_once()
            self.assertTrue(p.retry_review)
            self.assertEqual(p.recent, self.project)
            self.assertEqual(json.loads(self.prefs.read_text(encoding="utf-8"))["recent"], str(self.project))


class Projects(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "test.project.json"
        self.b = Bridge(asyncio.get_running_loop())
        self.b.endpoint = URL

    async def asyncTearDown(self):
        await self.b.shutdown()
        self.assertFalse(self.b.rx.thread.is_alive())
        self.temp.cleanup()

    async def test_confirmed_address_change_preserves_source_and_requires_review(self):
        b = self.b
        snap = memory_snapshot(URL, "Connected", [tag(1)])
        key, = snap.tags
        entry = dict(namespace_uri=key[1], node_id=key[2], routes=[], browse_name="X17",
                     server_unit="", data_type="Double", alias="", unit_override="")
        b.records = {address_key(*key[1:]): entry}
        b.needs_review = True
        b.rules = {key: sources.make_rule(snap.tags[key], "A; B", "Flow", "m/s", origin="HYCONIS")}
        b.saved_originals[key] = {"browse_name": "X17"}
        b.save(self.path)
        b.load(self.path)
        dest = "opc.tcp://lan.invalid:4840"
        b.auth = "Username / Password"
        with self.assertRaises(ValueError):
            b.change_project_address(dest)
        b.auth = "Anonymous"
        b.change_project_address(dest)
        self.assertTrue(b.needs_review and b.dirty)
        self.assertIsNone(b.project_path)
        self.assertFalse(b.active)
        new = (dest, *key[1:])
        self.assertEqual(b.rules[new].target_text, "A; B")
        self.assertEqual(b.saved_originals[new]["browse_name"], "X17")
        self.assertEqual(load_project(self.path).endpoint, URL)
        self.assertFalse(b.latest())

    async def test_unconfirmed_offline_selection(self):
        b = self.b
        raw = dict(namespace_uri="urn:example", node_id="i=4", routes=[], browse_name="A1",
                   server_unit="", data_type="Double", alias="", unit_override="")
        b.records = {address_key("urn:example", "i=4"): raw}
        b.needs_review = True
        b.save(self.path)
        b.load(self.path)
        self.assertEqual(len(b.records), 1)
        self.assertFalse(b.dirty)
        self.assertFalse(b.active)
        with self.assertRaises(ValueError):
            await b.connect("opc.tcp://other.invalid:4840", {})
        b.needs_review = False
        self.assertTrue(b.dirty)
        b.save(self.path)
        self.assertFalse(load_project(self.path).choices())

    async def test_results_require_a_mapping_for_a_selected_address(self):
        snapshot = memory_snapshot(URL, "Connected", [tag(1), tag(2)])
        rules = mapped(snapshot, make_rule)
        first, other = rules
        self.assertEqual(first[2], other[2])
        self.b.rules = {first: rules[first]}
        self.b.chosen = {address_key(*other[1:])}
        self.assertFalse(self.b.has_current_mapping)
        self.b.chosen.add(address_key(*first[1:]))
        self.assertTrue(self.b.has_current_mapping)
        self.b.rules[first] = replace(rules[first], excluded=True)
        self.assertFalse(self.b.has_current_mapping)

    async def test_hold_keeps_namespaces_separate_and_releases_after_review(self):
        from unittest.mock import AsyncMock, patch
        b = self.b
        raw = dict(node_id="i=4", routes=[], browse_name="A1", server_unit="", data_type="Double",
                   alias="", unit_override="")
        b.records = {address_key(ns, "i=4"): dict(raw, namespace_uri=ns) for ns in ("urn:left", "urn:right")}
        a, other = b.records
        b.chosen = {a, other}
        tag = dict(b.records[a], identifier=a, data_type="Boolean")
        client = SimpleNamespace(client=object(), selected=set(), state="Connected", tags=[tag])
        client.verify = AsyncMock(return_value=(set(), (set(), {}, ["i=4"], ["i=4"])))
        with patch.object(b, "rx", client):
            await b.review(b.records)
            self.assertFalse(b.chosen)
            self.assertIn("Boolean", b.held_details[a][1])
            self.assertIn("미조회", b.held_details[other][0])
            b.choose([a], True)
            self.assertEqual(set(b.unresolved), {other})
            self.assertEqual(set(b.held_details), {other})
        b.reset()
        self.assertFalse(b.held_details)

    async def test_partial_review_does_not_silently_drop_unavailable_tags(self):
        b = self.b
        raw = dict(namespace_uri="urn:example", node_id="i=4", routes=[], browse_name="A1",
                   server_unit="", data_type="Double", alias="", unit_override="")
        key = address_key("urn:example", "i=4")
        b.records = {key: raw}
        b.needs_review = True
        b.unresolved = b.records.copy()
        b.save(self.path)
        self.assertEqual(len(load_project(self.path).choices()), 1)
        b.needs_review = False
        b.save(self.path)
        self.assertEqual(len(load_project(self.path).choices()), 1)
        b.save(self.path, keep_missing=False)
        self.assertFalse(load_project(self.path).choices())
        self.assertFalse(b.unresolved)
        self.assertFalse(b.dirty)

    async def test_first_failure_does_not_loop(self):
        import socket
        with socket.socket() as unused:
            unused.bind(("127.0.0.1", 0))
            endpoint = f"opc.tcp://127.0.0.1:{unused.getsockname()[1]}"
            with self.assertRaises(ConnectionError):
                await self.b.connect(endpoint, {}, timeout=7)
        self.assertEqual(self.b.log.attempt, 1)
        self.assertFalse(self.b.rx.worker)
        self.assertFalse(self.b.connected)

    async def test_disconnect_always_releases_even_if_catalog_changed(self):
        from unittest.mock import AsyncMock, patch
        rx = SimpleNamespace(worker=True, disconnect=AsyncMock())
        with patch.object(self.b, "rx", rx), patch.object(self.b, "export_project", side_effect=ValueError):
            with self.assertRaises(ValueError):
                await self.b.disconnect()
        rx.disconnect.assert_awaited_once()

    async def test_credentials_not_persisted(self):
        self.b.mode, self.b.auth = "Basic256Sha256 / SignAndEncrypt", "Username / Password"
        self.b.save(self.path)
        p = self.path.read_text(encoding="utf8")
        for key in ("password", "username", "key_password", "certificate"):
            self.assertNotIn(f'"{key}"', p)
        self.assertEqual(load_project(self.path).auth, self.b.auth)

    async def test_duplicate_import_is_atomic(self):
        snap = memory_snapshot(URL, "Connected", [tag(1), tag(2)])
        rules = mapped(snap, make_rule)
        a, b = rules
        self.b.apply(rules)
        with self.assertRaises(ValueError):
            self.b.set_rule(a, replace(rules[a], target=rules[b].target))
        self.assertEqual(self.b.rules, rules)
        self.b.history()
        self.assertFalse(self.b.rules)
        self.b.history(True)
        self.assertEqual(self.b.rules, rules)


if __name__ == "__main__":
    unittest.main()
