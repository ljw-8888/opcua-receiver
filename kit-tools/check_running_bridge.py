"""Read the active Kit Bridge for five seconds from Kit's Script Editor.

Run after starting reception in OPC UA Data Bridge. No connection, subscription,
project, data or UI settings are modified. The output contains only counts.
"""
import asyncio
from collections import Counter

from hd_opcua_bridge import get_latest_measurements


async def check_running_bridge():
    previous = None
    updates = 0
    for index in range(6):
        rows = get_latest_measurements()
        if not isinstance(rows, tuple):
            raise TypeError("Expected a tuple of measurements")
        if not rows:
            print("No active data. Check the Bridge connection and tag selection.")
            return
        statuses = Counter(row.status for row in rows)
        live = [m for m in rows if m.status == "Live"]
        keys = [(m.origin, m.target, m.quantity) for m in live]
        if len(set(keys)) != len(keys):
            raise ValueError("Duplicate live output detected")
        if any(m.value is None or not m.target or not m.quantity for m in live):
            raise ValueError("Live measurement without a value or a mapping")
        if any(m.value is not None and m.status != "Live" for m in rows):
            raise ValueError("Inactive measurement still has a value")
        if previous is not None and rows is not previous:
            updates += 1
        previous = rows
        origins = Counter(m.origin or "Unassigned" for m in live)
        print(f"[Bridge {index}s] {len(rows)} rows, {dict(statuses)}, live by source {dict(origins)}")
        if index < 5:
            await asyncio.sleep(1)
    print(f"Observed {updates} snapshot changes in five seconds.")
    if not updates:
        print("Stable values are possible. Check the server's update pattern.")


bridge_check = asyncio.ensure_future(check_running_bridge())
