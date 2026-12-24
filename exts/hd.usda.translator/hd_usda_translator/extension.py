import asyncio
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import url2pathname

import carb
import omni.ext
import omni.ui as ui
from omni.kit.menu.utils import MenuItemDescription, add_menu_items, remove_menu_items
from omni.kit.viewport.utility import get_active_viewport_window
from omni.kit.window.filepicker import FilePickerDialog

from . import get_latest_measurements
from .badges import group_measurements
from .measurements import TAG_DEFAULTS, TEST_NAMESPACE, _publish, trial_rules
from .mapping import load_rules
from .overlay import ScreenBadge
from .source_view import SourceWindow
from .tag_selection import BadgeTags
from .telemetry import SnapshotFile, publication_status

TITLE = "Live USDA Translator"


class TranslatorExtension(omni.ext.IExt):
    def on_startup(self, ext_id):
        self._task = self._picker = self._viewport = self._frame = None
        self._file = self._source_window = self._badge = None
        self._rules = {}
        self._map_picker = None
        self._window = ui.Window(TITLE, width=660, height=378)
        self._path = ui.SimpleStringModel("")
        self._timeout = ui.SimpleIntModel(10)
        with self._window.frame, ui.VStack(spacing=6):
            with ui.HStack(height=28, spacing=6):
                ui.Label("Telemetry USDA", width=115)
                ui.StringField(model=self._path)
                ui.Button("Open USDA...", width=100, clicked_fn=self._browse)
                self._source_button = ui.Button("View source", width=95, enabled=False,
                                                clicked_fn=self._show_source)
            with ui.HStack(height=28, spacing=6):
                ui.Label("Tag mapping", width=115)
                self._mapping_label = ui.Label("No mapping", elided_text=True)
                self._trial_button = ui.Button("Test tags", width=84, enabled=False,
                                               tooltip="Map unmapped tags from the test server.",
                                               clicked_fn=self._use_test_tags)
                self._map_button = ui.Button("Load JSON...", width=100, enabled=False, clicked_fn=self._pick_map)
                ui.Button("Clear", width=95, clicked_fn=self._clear_map)
            with ui.HStack(height=26, spacing=6):
                ui.Label("No update after (s)", width=135)
                ui.IntField(model=self._timeout, width=55)
                ui.Spacer()
                ui.Button("Show badge", width=110, clicked_fn=self._start)
                ui.Button("Stop", width=60, clicked_fn=self._stop)
            self._tags = BadgeTags(TAG_DEFAULTS)
            self._status = ui.Label("Select a receiver USDA file.", word_wrap=True)
        self._path.add_value_changed_fn(self._change_path)
        self._menu = [MenuItemDescription(name=TITLE, onclick_fn=self._show)]
        add_menu_items(self._menu, "Window")
        self._monitor(None)

    def _show(self):
        self._window.visible = True
        self._window.focus()

    def _change_path(self, _):
        self._monitor(None)
        self._clear_map()

    def _clear_map(self):
        self._rules = {}
        self._mapping_label.text = "No mapping"
        self._mapping_label.tooltip = ""
        self._refresh_map()

    def _use_test_tags(self):
        if self._file and self._file.snapshot:
            additions = trial_rules(self._file.snapshot, self._rules)
            if additions:
                self._rules = self._rules | additions
                self._mapping_label.text = f"Test tags added ({len(self._rules)} total)"
                self._refresh_map()
            else:
                self._status.text = "No new test tags to map."

    def _refresh_map(self):
        _publish(None)
        self._tags.update_snapshot(None)
        if self._file:
            self._start()

    def _pick_map(self):
        if not self._map_picker:
            self._map_picker = FilePickerDialog(
                "Select Translator mapping", allow_multi_selection=False,
                item_filter_fn=lambda item: item.is_folder or item.name.lower().endswith(".json"),
                apply_button_label="Load", click_apply_handler=self._load_map,
                click_cancel_handler=lambda *_: self._map_picker.hide())
        self._map_picker.show()

    def _load_map(self, filename, directory):
        self._map_picker.hide()
        if not filename or not self._file or not self._file.snapshot:
            return
        url = urlsplit(directory)
        if url.scheme == "file":
            directory = url2pathname(("//" + url.netloc if url.netloc else "") + url.path)
        try:
            path = Path(directory) / filename
            self._rules = load_rules(path, self._file.snapshot.source)
        except (ValueError, OSError) as exc:
            self._mapping_label.text = "Load failed · previous settings retained"
            self._mapping_label.tooltip = str(exc)
            return
        self._mapping_label.text = f"{path.name}  ({len(self._rules)})"
        self._mapping_label.tooltip = str(path)
        self._refresh_map()

    def _browse(self):
        if not self._picker:
            self._picker = FilePickerDialog("Select receiver USDA", allow_multi_selection=False,
                                            item_filter_fn=lambda item: item.is_folder or item.name.lower().endswith(".usda"),
                                            apply_button_label="Open", click_apply_handler=self._picked,
                                            click_cancel_handler=lambda *_: self._picker.hide())
        self._picker.show()

    def _picked(self, filename, directory):
        self._picker.hide()
        if not filename:
            return
        url = urlsplit(directory)
        if url.scheme == "file":
            directory = url2pathname(("//" + url.netloc if url.netloc else "") + url.path)
        elif len(url.scheme) > 1:
            self._status.text = "Select a local file or a mounted share."
            return
        self._path.set_value(str(Path(directory) / filename))
        self._start()

    def _start(self):
        path = Path(self._path.as_string.strip()).expanduser()
        if path.suffix.lower() != ".usda" or self._timeout.as_int <= 0:
            self._monitor(None, "Select a .usda file and set a positive timeout.")
            return
        self._monitor(SnapshotFile(path.resolve()))

    def _monitor(self, file, notice="Select a receiver USDA file."):
        if self._task:
            self._task.cancel()
        _publish(None)
        self._close_source()
        self._file = file
        self._source_button.enabled = False
        self._trial_button.enabled = False
        self._map_button.enabled = False
        self._tags.update_snapshot(None)
        self._task = asyncio.ensure_future(self._watch(file, self._timeout.as_int, notice))
        if file:
            self._display(None, None, "Reading " + file.path.name, "Reading USDA")

    async def _watch(self, file, timeout, notice):
        loop = asyncio.get_running_loop()
        shown, previous_status, redraw = None, None, 0
        while True:
            snapshot, status, detail, idle_status = None, None, notice, "Waiting for USDA"
            if file:
                try:
                    snapshot = await asyncio.to_thread(file.read)
                    status = publication_status(snapshot, timeout)
                    if snapshot is shown and status == previous_status and loop.time() < redraw:
                        await asyncio.sleep(0.1)
                        continue
                    _publish(snapshot, status, self._rules)
                except Exception as exc:
                    snapshot, status = None, None
                    _publish(None)
                    detail, idle_status = str(exc), "File unavailable"
            try:
                self._display(snapshot, status, detail, idle_status)
            except Exception as exc:
                self._tags.update_snapshot(None)
                self._detach()
                message = str(exc).strip() or type(exc).__name__
                if self._status.text != message:
                    carb.log_warn(f"[hd.usda.translator] {message}")
                self._status.text = message
            shown, previous_status, redraw = snapshot, status, loop.time() + 1
            # SnapshotFile stats the file and only parses a new version.
            await asyncio.sleep(0.1 if snapshot else 1)

    def _close_source(self):
        if self._source_window:
            self._source_window.destroy()
            self._source_window = None

    def _show_source(self):
        if self._source_button.enabled:
            self._close_source()
            self._source_window = SourceWindow(self._file.path, self._tags.source_rows(),
                                               self._file.snapshot.source)

    def _mount(self, window):
        if self._viewport == window:
            return
        self._detach()
        self._viewport = window
        self._frame = window.get_frame("hd.usda.translator")
        with self._frame, ui.VStack(opaque_for_mouse_events=False):
            ui.Spacer()
            with ui.HStack(height=0):
                ui.Spacer()
                with ui.VStack(width=340, height=0):
                    self._badge = ScreenBadge(TAG_DEFAULTS["fields"])
                ui.Spacer()
            ui.Spacer()

    def _display(self, snapshot, status, notice, idle_status):
        by_field = group_measurements(get_latest_measurements())
        self._tags.update_snapshot(snapshot, by_field)
        self._source_button.enabled = snapshot is not None
        self._map_button.enabled = snapshot is not None
        self._trial_button.enabled = bool(snapshot and any(
            key[1] == TEST_NAMESPACE and key not in self._rules for key in snapshot.tags))
        window = get_active_viewport_window()
        if not window:
            self._detach()
            self._status.text = "Open a viewport to see the badge."
            return
        self._mount(window)
        self._badge.refresh(self._tags.selected, by_field, status, idle_status)
        self._status.text = f"{status}  ·  {snapshot.source}" if snapshot else notice
        if snapshot:
            issues = sum(m.status in ("Unmapped", "Mapping changed", "Duplicate", "Check unit", "Out of range")
                         for m in get_latest_measurements())
            missing = len((self._rules or {}).keys() - snapshot.tags.keys())
            if not self._rules:
                self._status.text += "  ·  Load JSON to map tags."
            else:
                self._status.text += f"  ·  Review {issues}  ·  Absent {missing}"

    def _detach(self):
        if self._frame:
            self._frame.clear()
        self._badge = self._viewport = self._frame = None

    def _stop(self):
        if self._task:
            self._task.cancel()
            self._task = None
        _publish(None)
        self._detach()
        self._close_source()
        self._source_button.enabled = False
        self._file = None
        self._map_button.enabled = False
        self._trial_button.enabled = False
        self._tags.update_snapshot(None)
        self._status.text = "Stopped"

    def on_shutdown(self):
        self._stop()
        if self._picker:
            self._picker.destroy()
        if self._map_picker:
            self._map_picker.destroy()
        remove_menu_items(self._menu, "Window")
        self._window.destroy()
