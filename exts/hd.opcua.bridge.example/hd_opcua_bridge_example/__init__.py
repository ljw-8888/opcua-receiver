"""A separate consumer. Replace FIELDS and labels with your own equipment bindings."""
import asyncio

import omni.ext
import omni.ui as ui
from omni.kit.viewport.utility import get_active_viewport_window
from hd_opcua_bridge import get_latest_measurements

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
            value = f"{m.value:.6g}" if type(m.value) is float else str(m.value)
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
        while True:
            current = get_active_viewport_window()
            if self.viewport is not current:
                self.detach()
                if current is not None:
                    self.viewport = current
                    self.frame = current.get_frame(self.name)
                    with self.frame, ui.VStack(height=0, width=360, opaque_for_mouse_events=False):
                        with ui.ZStack(height=132, opaque_for_mouse_events=False):
                            ui.Rectangle(style={"background_color": 0xe8302b25, "border_radius": 5})
                            with ui.VStack(spacing=2):
                                for key in FIELDS:
                                    self.labels[key] = ui.Label("", height=23)
            values = readings(get_latest_measurements())
            for key, widget in self.labels.items():
                widget.text = f"  {key[0]}   {key[1]}    {values.get(key, '수신 대기')}"
            await asyncio.sleep(1)

    def on_shutdown(self):
        self.task.cancel()
        self.detach()
