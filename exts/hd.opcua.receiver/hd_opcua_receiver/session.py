"""Receiver session shared by the Kit settings window and scene consumers."""

import asyncio
import json
from datetime import datetime
from pathlib import Path

from filelock import FileLock

from .display_format import KST
from .language import tr
from .latest_excel import hysys_definitions, save_latest
from .latest_usda import UsdaOutput, next_save, received_count
from .tag_files import apply_override, manual_unit
from .receiver import NAMESPACE, Receiver, address_key, interval
from .tag_catalog import ROOT_NODE

SAVED_FIELDS = ("mode", "auth", "username", "certificate", "private_key",
                "server_certificate", "application_uri", "seconds", "usda_seconds", "output_format")


class Session:
    def __init__(self, config):
        self._wake_writer = asyncio.Event()
        self.receiver = Receiver(on_session_lost=self._wake_writer.set, restore_selected_only=True)
        self.config = Path(config)
        self.definitions = hysys_definitions()
        self.settings = {}
        self.registered = {}
        self.chosen = set()
        self.overrides = {}
        self.paused = {}
        self.tags = {}
        self.groups = {}
        self.members = {}
        self.catalog = set()
        self.scanning = False
        self.found = 0
        self.scan_error = ""
        self.skipped = 0
        self._client = None
        self._scan = None
        self.writer = None
        self.save_status = tr("저장 대기")
        self.last_save = ""
        self.preview = None
        self.revision = 0
        if self.config.exists():
            self._read_settings()

    def _read_settings(self):
        data = json.loads(self.config.read_text(encoding="utf-8"))
        self.settings = {k: v for k, v in data.get("settings", {}).items() if k in SAVED_FIELDS}
        self.registered = {k: tag for k, tag in data.get("registrations", {}).get(self.receiver.url, {}).items()
                           if not tag.get("legacy")}

    def persist(self, *, settings=None, add=None, remove=()):
        self.config.parent.mkdir(parents=True, exist_ok=True)
        with FileLock(str(self.config) + ".lock", timeout=1):
            data = json.loads(self.config.read_text(encoding="utf-8")) if self.config.exists() else {}
            records = data.setdefault("registrations", {}).setdefault(self.receiver.url, {})
            if add:
                records[add["identifier"]] = add
            for key in remove:
                records.pop(key, None)
            if settings is not None:
                data["settings"] = {k: settings[k] for k in SAVED_FIELDS if k in settings}
            pending = self.config.with_suffix(".tmp")
            pending.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            pending.replace(self.config)
            self._read_settings()
        self.revision += 1

    def connect(self, endpoint, options):
        self.receiver.connect(endpoint, options)
        self.receiver.tags.clear()
        self.receiver.select([])
        self.chosen.clear()
        self.overrides.clear()
        self.tags.clear()
        self.paused.clear()
        self.registered = {}
        if self.config.exists():
            self._read_settings()
        self.revision += 1

    def update_client(self):
        client = self.receiver.client
        if client is self._client:
            return False
        self._client = client
        if self._scan:
            self._scan.cancel()
        self.groups.clear()
        self.members.clear()
        self.catalog.clear()
        self.scan_error = ""
        self.skipped = 0
        self.scanning = False
        self.found = 0
        self.revision += 1
        if client:
            self.scan(restored=self.receiver.catalog is not None and self.receiver.connections > 1)
        return True

    def scan(self, start=ROOT_NODE, *, restored=False):
        if self.scanning or not self._client:
            return
        self.scanning = True
        self.scan_error = ""
        self.found = 0
        self._scan = asyncio.create_task(self._discover(self._client, start, restored))
        self.revision += 1

    async def cancel_scan(self):
        if self._scan and self.scanning:
            self._scan.cancel()
            await asyncio.gather(self._scan, return_exceptions=True)
            self.scanning = False
            self.revision += 1

    async def _discover(self, client, start, restored=False):
        def progress(visited, count):
            self.found = count

        try:
            if restored:
                self.found = len(self.receiver.catalog.keys)
            else:
                await self.receiver.browse(start, recursive=True, progress=progress, metadata=False)
        except asyncio.CancelledError:
            if client is self._client:
                self.scan_error = tr("조회 중지 · 일부 결과")
            raise
        except Exception as exc:
            if client is self._client:
                self.scan_error = str(exc) or type(exc).__name__
        finally:
            if client is self._client:
                catalog = self.receiver.catalog
                if catalog and catalog.client is client:
                    self.groups = catalog.groups.copy()
                    self.members = catalog.members.copy()
                    self.catalog = catalog.keys.copy()
                    self.skipped = len(catalog.failures)
                    if catalog.truncated:
                        self.scan_error = tr("경로가 너무 많아 일부만 표시")
                    self.tags = {t["identifier"]: t for t in self.receiver.tags}
                    for tag in self.tags.values():
                        if tag["namespace_uri"] == NAMESPACE and tag["node_id"] in self.definitions:
                            tag["asset"] = self.definitions[tag["node_id"]]["asset"]
                self.scanning = False
                self.revision += 1

    async def _resolve(self, node, uri):
        client = self.receiver.client
        key = await self.receiver.add_node(node, uri)
        if not client or client is not self.receiver.client:
            raise ValueError(tr("서버 연결이 변경되었습니다."))
        tag = next(t for t in self.receiver.tags if t["identifier"] == key)
        self.tags[key] = tag
        return tag

    async def register(self, node, uri, alias, unit):
        tag = await self._resolve(node, uri)
        unit = manual_unit(tag, unit, tr)
        record = dict(tag, metric=alias.strip() or tag["metric"], unit=unit or tag["unit"], unit_override=unit)
        self.persist(add=record)
        return tag["identifier"]

    async def include_registered(self, keys):
        checked = {}
        for key in keys:
            record = self.registered[key]
            tag = await self._resolve(record["node_id"], record["namespace_uri"])
            if "unit_override" not in record:
                # Older registrations stored only the displayed unit. Keep a
                # different saved label as manual; otherwise follow the server.
                unit = record["unit"]
                record = dict(record, unit_override=unit if unit != tag["unit"] else "")
                self.persist(add=record)
            checked[key] = dict(record, unit_override=manual_unit(tag, record["unit_override"], tr))
        self.overrides.update(checked)
        self.chosen.update(checked)
        self.revision += 1

    def choose(self, keys, enabled):
        if self.receiver.selected:
            raise ValueError(tr("수신을 중지한 뒤 태그를 변경하세요."))
        if enabled:
            self.chosen.update(keys)
        else:
            self.chosen.difference_update(keys)
            for key in keys:
                self.overrides.pop(key, None)
        self.revision += 1

    async def start(self, *, filename=None, seconds=None, settings=None, output_format=None):
        if self.receiver.state != "Connected" or not self.chosen:
            raise ValueError(tr("서버에 연결하고 수신할 태그를 선택하세요."))
        if self.writer:
            raise ValueError(tr("이미 저장 중입니다."))
        if filename is not None:
            path = Path(filename.strip()).expanduser().resolve()
            suffix = path.suffix.lower()
            if suffix not in (".xlsx", ".usda") or (output_format and suffix != "." + output_format) or not path.parent.is_dir():
                raise ValueError(tr("선택한 형식에 맞는 파일명을 기존 폴더에 지정하세요."))
            seconds = interval(seconds if seconds is not None else (1 if suffix == ".usda" else 5), tr("저장 주기"))
        if settings is not None:
            self.persist(settings=settings)
        if not self.receiver.selected:
            self.paused.clear()
            self.receiver.samples.clear()
            self.receiver.select(self.chosen)
        if filename is not None:
            self._stop_save = False
            self._final_connection = None
            self.last_save = ""
            self.save_status = tr("첫 수신 대기 중")
            self.writer = asyncio.create_task(self._write(path, seconds))
        self.revision += 1

    def display_unit(self, key, server_unit):
        requested = self.overrides.get(key, {}).get("unit_override")
        if requested and server_unit and requested != server_unit:
            return tr("단위 불일치")
        return server_unit or requested or ""

    def snapshot(self, *, for_excel=False):
        if not for_excel and self.receiver.state != "Connected":
            return []
        rows = self.receiver.snapshot(for_excel=for_excel)
        for row in rows:
            key = address_key(row["namespace_uri"], row["identifier"])
            apply_override(row, self.overrides.get(key))
        return rows

    async def _write(self, path, seconds):
        usda = UsdaOutput(path, tr, period=seconds) if path.suffix.lower() == ".usda" else None
        try:
            with FileLock(str(path) + ".lock", timeout=0):
                loop = asyncio.get_running_loop()
                deadline = loop.time()
                while True:
                    self._wake_writer.clear()
                    stopping = self._stop_save
                    if stopping and not usda:
                        break
                    try:
                        rows = self.snapshot(for_excel=True)
                        if usda:
                            connection = self._final_connection or self.receiver.state
                            await asyncio.to_thread(usda.save, self.receiver.url, connection, not stopping, rows)
                            saved = True
                        else:
                            tables = await asyncio.to_thread(save_latest, path, rows, self.definitions, preview=True)
                            saved = bool(tables)
                        if saved:
                            self.last_save = datetime.now(KST).strftime("%H:%M:%S")
                            if not usda:
                                self.preview = (path.name, self.last_save, tables)
                            self.save_status = tr("{name} 저장 완료 · {n:g}초 간격").format(name=path.name, n=seconds)
                            self.save_status += " · " + tr("값 수신 {n}/{m}").format(n=received_count(rows), m=len(rows))
                        else:
                            self.save_status = tr("수신 대기 중")
                    except OSError as exc:
                        if stopping:
                            raise
                        self.save_status = tr("저장 실패 · 다음 주기에 재시도합니다.") + " " + str(exc)
                    if stopping:
                        break
                    if self._stop_save:
                        continue
                    deadline = next_save(deadline, seconds, loop.time())
                    try:
                        await asyncio.wait_for(self._wake_writer.wait(), max(0, deadline - loop.time()))
                        deadline = loop.time()
                    except TimeoutError:
                        pass
            self.save_status = tr("파일 저장 중지")
        except Exception as exc:
            self.save_status = tr("파일 저장 중지") + " · " + str(exc)
        finally:
            self.writer = None
            self.revision += 1

    async def stop_save(self, *, final_connection=None):
        if self.writer:
            self._final_connection = final_connection
            self._stop_save = True
            self._wake_writer.set()
            # Disabling the extension may cancel the UI action waiting for this write.
            await asyncio.shield(self.writer)

    async def pause(self):
        await self.stop_save()
        self.paused = self.receiver.samples.copy()
        self.receiver.select([])
        self.revision += 1

    async def disconnect(self):
        await self.stop_save(final_connection="Disconnected")
        if self._scan:
            self._scan.cancel()
            await asyncio.gather(self._scan, return_exceptions=True)
        await self.receiver.disconnect()
        self.receiver.select([])
        self.paused.clear()
        self.update_client()
        self.revision += 1
