"""A separate consumer. Replace FIELDS and labels with your own equipment bindings."""
import asyncio
import time

import omni.ext
import omni.ui as ui
from omni.kit.viewport.utility import get_active_viewport_window
from hd_opcua_bridge import get_latest_measurements, get_reception_state

FIELDS = (("Stream 1", "Pressure"), ("Stream 1", "Temperature"),
          ("Stream 1", "Velocity"), ("Stream 2", "Pressure"), ("V-102", "Level Percent"))


def readings(rows):
    values = {}
    for m in rows:
        key = m.target, m.quantity
        if key in values:
            values[key] = "태그 중복"
        elif m.value is None or m.status != "Live":
            values[key] = m.status
        else:
            value = f"{m.value:.8g}" if isinstance(m.value, float) else str(m.value)
            values[key] = f"{value} {m.unit}".strip()
    return values


class Example(omni.ext.IExt):
    def on_startup(self, ext_id):
        self.name = ext_id
        self.frame = self.viewport = None
        self.labels = {}
        self.task = asyncio.ensure_future(self.update())

    def detach(self):
        if self.frame is not None:
            self.frame.clear()
        self.frame = self.viewport = None
        self.labels = {}

    async def update(self):
        previous = None
        next_read = 0.0
        values = {}
        while True:
            current = get_active_viewport_window()
            changed = self.viewport is not current
            if changed:
                self.detach()
                if current is not None:
                    self.viewport = current
                    self.frame = current.get_frame(self.name)
                    with self.frame, ui.VStack(height=0, width=360, opaque_for_mouse_events=False):
                        # Leave the viewport camera and render controls unobstructed.
                        ui.Spacer(height=48)
                        with ui.ZStack(height=132, opaque_for_mouse_events=False):
                            ui.Rectangle(style={"background_color": 0xe8302b25, "border_radius": 5})
                            with ui.VStack(spacing=2):
                                for key in FIELDS:
                                    self.labels[key] = ui.Label("", height=23)
            # Clear old readings on a state change without polling every tag more often.
            state = get_reception_state()
            now = time.monotonic()
            if state != previous:
                values = {}
                next_read = 0.0
                previous = state
                changed = True
            if state == "Live" and now >= next_read:
                values = readings(get_latest_measurements())
                next_read = now + 1
                changed = True
            if changed:
                fallback = {"Reconnecting": "재연결 중", "Disconnected": "연결 끊김",
                            "Connecting": "연결 중"}.get(state, "수신 대기")
                for key, widget in self.labels.items():
                    widget.text = f"  {key[0]}   {key[1]}    {values.get(key, fallback)}"
            await asyncio.sleep(.1)

    def on_shutdown(self):
        self.task.cancel()
        self.detach()
