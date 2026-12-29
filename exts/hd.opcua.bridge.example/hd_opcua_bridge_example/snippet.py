"""Code for the development-only Script Editor walkthrough."""


def kit_example(fields):
    """Produce a self-contained Script Editor example with escaped field names."""
    keys = "\n".join(f"    {tuple(pair)!r}," for pair in fields)
    return f'''import asyncio
import omni.ui as ui
from hd_opcua_bridge import get_latest_measurements, get_reception_state

# 표시할 항목은 (측정 대상, 측정 항목)으로 찾습니다.
fields = [
{keys}
]

def refresh(labels):
    values = {{}}
    for m in get_latest_measurements():
        key = (m.target, m.quantity)
        if key in values:
            values[key] = "태그 중복"
        elif m.status != "Live" or m.value is None:
            values[key] = m.status
        else:
            v = format(m.value, ".8g") if isinstance(m.value, float) else str(m.value)
            values[key] = f"{{v}} {{m.unit}}".strip()
    for key, label in labels.items():
        label.text = values.get(key, "매핑 없음")

# 값은 1초마다 갱신하고 재연결 중에는 숫자를 지웁니다.
async def update(window, labels):
    loop = asyncio.get_running_loop()
    next_read = 0
    while window.visible:
        state = get_reception_state()
        if state != "Live":
            for label in labels.values():
                label.text = state
            next_read = 0
        elif loop.time() >= next_read:
            refresh(labels)
            next_read = loop.time() + 1
        await asyncio.sleep(0.1)

# 기존 화면에 연결할 때는 아래 labels에 해당 화면의 라벨을 넣습니다.
if "bridge_demo" in globals():
    bridge_demo.visible = False
bridge_demo = ui.Window("Bridge Readings", width=470, height=54 + len(fields) * 30)
labels = {{}}
with bridge_demo.frame, ui.VStack(spacing=4):
    for key in fields:
        with ui.HStack(height=26):
            ui.Label(" / ".join(key))
            labels[key] = ui.Label("", width=155)
bridge_task = asyncio.ensure_future(update(bridge_demo, labels))'''
