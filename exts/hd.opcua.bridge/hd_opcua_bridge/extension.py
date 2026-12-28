"""Omniverse Kit extension lifecycle. The window does not own the subscription."""
import asyncio
from pathlib import Path

import carb
import carb.tokens
import omni.ext
import omni.ui as ui
from omni.kit.menu.utils import MenuItemDescription, add_menu_items, remove_menu_items

from . import runtime, show_settings
import hd_opcua_bridge as api

TITLE = "OPC UA Data Bridge"


async def _stop(panel, runner):
    runner.cancel()
    await asyncio.gather(runner, return_exceptions=True)
    await panel.shutdown()


async def _refresh(panel):
    while not panel.closed:
        try:
            panel.tick()
        except Exception as exc:
            carb.log_error(f"Bridge UI: {exc!r}")
            panel.info(str(exc), True)
            await asyncio.sleep(1)
        await asyncio.sleep(.12 if panel.visible() else .6)


class Extension(omni.ext.IExt):
    def on_startup(self, ext_id):
        tokens = carb.tokens.get_tokens_interface()
        runtime.prepare(Path(tokens.resolve("${cache}")) / "hd.opcua.bridge")
        from .panel import Panel
        self.panel = Panel(asyncio.get_event_loop(), Path(tokens.resolve("${data}")) / "hd.opcua.bridge/preferences.json")
        api._owner = self.panel
        self.menu = [MenuItemDescription(name=TITLE, onclick_fn=show_settings)]
        add_menu_items(self.menu, "Window")
        ui.Workspace.set_show_window_fn(TITLE, self._visible)
        self.panel.show()
        self.runner = asyncio.ensure_future(_refresh(self.panel))
        self.panel.invoke(self.panel.boot)

    def _visible(self, visible):
        if visible:
            self.panel.show()
        elif self.panel.window:
            self.panel.window.visible = False

    def on_shutdown(self):
        if not getattr(self, "panel", None):
            return
        panel = self.panel
        if api._owner is panel:
            api._owner = None
        ui.Workspace.set_show_window_fn(TITLE, None)
        remove_menu_items(self.menu, "Window")
        panel.dispose()
        asyncio.ensure_future(_stop(panel, self.runner))
