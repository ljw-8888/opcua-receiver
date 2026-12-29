"""Bind existing Kit labels to live Bridge measurements. See graphics.md."""
import asyncio
from hd_opcua_bridge import get_latest_measurements, get_reception_state


def refresh(labels):
    texts = {}
    for m in get_latest_measurements():
        key = (m.target, m.quantity)
        if key not in labels:
            continue
        if key in texts:
            texts[key] = "태그 중복"
        elif m.status != "Live" or m.value is None:
            texts[key] = m.status
        else:
            value = format(m.value, ".8g") if isinstance(m.value, float) else str(m.value)
            texts[key] = f"{value} {m.unit}".strip()

    for key, label in labels.items():
        label.text = texts.get(key, "매핑 없음")


async def update_labels(labels):
    loop = asyncio.get_running_loop()
    next_read = 0
    previous = None
    while True:
        state = get_reception_state()
        if state != "Live":
            if state != previous:
                for label in labels.values():
                    label.text = state
            next_read = 0
        elif loop.time() >= next_read:
            refresh(labels)
            next_read = loop.time() + 1
        previous = state
        await asyncio.sleep(0.1)
