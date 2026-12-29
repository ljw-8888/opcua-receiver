"""Run the Bridge's Kit controller against a supplied Windows project on a test server."""
import argparse
import asyncio
from pathlib import Path
import sys
from tempfile import TemporaryDirectory


async def wait_for(fn, seconds=25):
    async with asyncio.timeout(seconds):
        while not fn():
            await asyncio.sleep(.05)


async def verify(args, out):
    import hd_opcua_bridge as api
    from hd_opcua_bridge.controller import Bridge, by_key, search_rows
    from hd_opcua_bridge.core import workbook, project, source_rules as mapping
    from hd_opcua_bridge.core.tag_catalog import ROOT_NODE
    import openpyxl
    loop = asyncio.get_running_loop()
    state = Bridge(loop)
    api._owner = state
    try:
        state.load(args.project)
        assert not api.get_latest_measurements()
        assert state.mode == "None" and state.auth == "Anonymous"
        count = len(state.records)
        result = await state.connect(state.endpoint, {})
        print("Selection", result[0], count, len(result[1]), len(result[2]))
        assert result[0] == count and not any(result[1:])
        state.approve()
        assert not state.dirty
        state.start()
        def live(n):
            rows = api.get_latest_measurements()
            if not rows or len(state.frame().measurements) != n:
                return False
            expected = sum(1 + len(getattr(state.rules.get(k), "extra_targets", ())) for k in state.frame().snapshot.tags)
            return len(rows) == expected and all(
                m.status in ("Live", "Excluded") and m.quality == "Good" for m in rows
            )
        await wait_for(lambda: live(count))
        print("Subscription", state.rx.subscription_info.summary())
        seen = 0
        for _ in range(4):
            prev = state.frame()
            await wait_for(lambda: state.rx.frame is not prev)
            frame = state.frame()
            assert frame.measurements == mapping.translate(frame.snapshot, "Live", state.rules)
            assert frame.outputs == mapping.expand(frame.measurements, state.rules, state.endpoint)
            for origin in ("", *mapping.ORIGINS):
                assert api.get_latest_measurements(origin) == tuple(m for m in frame.outputs if m.origin == origin)
            for key, m in by_key(frame).items():
                s, rule = frame.snapshot.tags[key], frame.rules[key]
                if rule.excluded:
                    assert m.status == "Excluded" and m.value is None
                    continue
                assert (m.target, m.quantity, m.unit) == (rule.target, rule.quantity, rule.unit)
                source = rule.input_unit or s.unit
                assert m.value == (s.value * 100 if source in ("fract.", "fraction") and rule.unit == "%" else s.value)
                seen += 1
        print("Checked", seen, "readings")
        state.export_rules(out / "rules.json")
        assert mapping.read_rules(out / "rules.json")[1] == state.rules
        workbook.export_results(out / "results.xlsx", frame.snapshot, state.rules, by_key(frame), backend=mapping)
        book = openpyxl.load_workbook(out / "results.xlsx", read_only=True)
        assert book.active.max_row == len(frame.outputs) + 1
        book.close()
        workbook.template(out / "template.xlsx", frame.snapshot, state.rules, backend=mapping)
        entries = workbook.inspect_template(out / "template.xlsx", frame.snapshot, state.rules, backend=mapping).entries
        assert len(entries) == count
        state.apply({})
        await wait_for(lambda: len(api.get_latest_measurements()) == count and all(m.status == "Unmapped" for m in api.get_latest_measurements()))
        state.check_import(entries)
        await wait_for(lambda: live(count))
        first = next(iter(state.rules))
        state.set_rule(first, None)
        await wait_for(lambda: state.rx.frame and by_key(state.rx.frame)[first].status == "Unmapped")
        assert search_rows(state.frame(), "", "매핑 완료")[2] == 1
        state.history()
        await wait_for(lambda: live(count))
        print("Excel, JSON, undo and API PASS")
        if args.interrupt_client:
            # Close only this test client's network connection.
            client = state.rx.worker.client
            state.rx.loop.call_soon_threadsafe(client.disconnect_socket)
            await wait_for(lambda: state.rx.state == 'Reconnecting' and len(state.latest()) == len(frame.outputs))
            assert all(m.value is None for m in state.latest())
            await wait_for(lambda: state.rx.connections > 1 and live(count))
            state.rx.pull()
            print("Reconnected PASS")
        state.stop()
        assert not state.latest()
        state.choose([next(iter(state.chosen))], False)
        await state.disconnect()
        state.save(out / "offline.project.json")
        assert len(project.load_project(out / "offline.project.json").choices()) == count - 1
        state.load(out / "offline.project.json")
        assert (await state.connect(state.endpoint, {}))[0] == count - 1
        state.approve()
        state.start()
        await wait_for(lambda: live(count - 1))
        print("Offline/reopened", count - 1, "PASS")
        await state.disconnect()
        state.reset()
        await state.connect(project.load_project(args.project).endpoint, {})
        branch = next(k for k, v in state.rx.catalog.groups[ROOT_NODE] if v == args.group)
        keys = await state.browse(branch)
        assert len(keys) == count
        state.choose(keys, True)
        state.start()
        await wait_for(lambda: len(state.latest()) == count and all(m.quality == "Good" for m in state.latest()))
        await wait_for(lambda: all(s.data_type for s in state.frame().snapshot.tags.values()))
        state.check_import(entries)
        await wait_for(lambda: live(count))
        print("Fresh browse and remap PASS")
    finally:
        api._owner = None
        await state.shutdown()
        assert not state.rx.thread.is_alive()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("project", type=Path)
    parser.add_argument("--extension", type=Path, default=Path(__file__).resolve().parents[1] / "exts/hd.opcua.bridge")
    parser.add_argument("--group", default="D07")
    parser.add_argument("--interrupt-client", action="store_true")
    args = parser.parse_args()
    sys.path.insert(0, str(args.extension.resolve()))
    with TemporaryDirectory() as tmp:
        from hd_opcua_bridge.runtime import prepare
        # Windows locks imported .pyd files until this interpreter exits.
        prepare(Path(__file__).resolve().parents[1] / "dist/kit-bridge-cache")
        asyncio.run(verify(args, Path(tmp)))
