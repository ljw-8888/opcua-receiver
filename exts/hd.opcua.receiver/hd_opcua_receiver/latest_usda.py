"""Publish one standalone OpenUSD layer containing the selected OPC UA samples."""

import base64
import hashlib
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from asyncua import ua
from asyncua.ua.ua_binary import variant_to_binary
from pxr import Sdf

FORMAT = "hd.opcua.receiver/telemetry/1"


def received_count(rows):
    return sum(row["connection"] == "Connected" and row["value"] is not None
               and row["quality"].startswith("Good") for row in rows)


def next_save(started, seconds, now):
    """Count file writing time in the period and skip elapsed slots on overrun."""
    return started + (int(max(0, now - started) / seconds) + 1) * seconds


T = Sdf.ValueTypeNames
VALUE_TYPES = {
    "Boolean": T.Bool, "SByte": T.Int, "Byte": T.UChar, "Int16": T.Int, "UInt16": T.UInt,
    "Int32": T.Int, "UInt32": T.UInt, "Int64": T.Int64, "UInt64": T.UInt64,
    "Float": T.Float, "Double": T.Double, "String": T.String,
}


def tag_name(row):
    identity = [row[k] for k in ("source", "namespace_uri", "identifier")]
    key = json.dumps(identity, ensure_ascii=False, separators=(",", ":")).encode()
    label = re.sub(r"[^A-Za-z0-9]+", "_", row["identifier"].partition("=")[2]).strip("_")[:48]
    return "T_" + label + "_" + hashlib.sha256(key).hexdigest()


def attr(prim, name, dtype, value):
    spec = Sdf.AttributeSpec(prim, "opcua:" + name, dtype, declaresCustom=True)
    spec.default = value


def write_value(prim, row):
    value, kind = row["value"], row["value_type"] or row["data_type"]
    dtype = VALUE_TYPES.get(kind)
    is_array = isinstance(value, (list, tuple))
    dimensions = row["dimensions"]
    nested = is_array and any(isinstance(v, (list, tuple)) for v in value)
    if dtype and len(dimensions or ()) <= 1 and not nested:
        attr(prim, "value", dtype.arrayType if is_array else dtype, value)
    elif kind == "DateTime" and not is_array:
        attr(prim, "value", T.String, value.isoformat())
    else:
        # Preserve structured values and multidimensional arrays without converting them to repr().
        variant = ua.Variant(value, ua.VariantType[kind], Dimensions=dimensions)
        attr(prim, "value", T.String, base64.b64encode(variant_to_binary(variant)).decode("ascii"))
        attr(prim, "encoding", T.Token, "UaBinaryVariantBase64")


def make_layer(source, connection, publishing, rows, period=None):
    layer = Sdf.Layer.CreateAnonymous("telemetry.usda")
    layer.customLayerData = {"opcuaFormat": FORMAT}
    layer.defaultPrim = "Telemetry"
    root = Sdf.PrimSpec(layer, "Telemetry", Sdf.SpecifierDef, "Scope")
    attr(root, "source", T.String, source)
    attr(root, "connection", T.Token, connection)
    attr(root, "publishing", T.Bool, publishing)
    if period is not None:
        attr(root, "periodSeconds", T.Double, float(period))
    attr(root, "publishedAt", T.String, datetime.now(timezone.utc).isoformat(timespec="milliseconds"))
    tags = Sdf.PrimSpec(root, "Tags", Sdf.SpecifierDef, "Scope")
    for row in rows:
        prim = Sdf.PrimSpec(tags, tag_name(row), Sdf.SpecifierDef, "Scope")
        if row.get("unit_changed"):
            attr(prim, "unitChanged", T.Bool, True)
        for name, field in (("namespaceUri", "namespace_uri"), ("identifier", "identifier"),
                            ("displayName", "metric"), ("dataType", "data_type"),
                            ("valueType", "value_type"), ("unit", "unit"),
                            ("quality", "quality"), ("sourceTimestamp", "source_timestamp"),
                            ("receivedAt", "received_at")):
            attr(prim, name, T.String, row[field])
        for name, field, default in (("browsePaths", "browse_paths", "[]"),
                                     ("browseName", "browse_name", ""),
                                     ("browseNamespaceUri", "browse_uri", ""),
                                     ("serverDisplayName", "server_display_name", ""),
                                     ("serverUnit", "server_unit", "")):
            attr(prim, name, T.String, row.get(field, default))
        if not row["received_at"]:
            state = "Waiting" if row["quality"] == "Missing" else "Unavailable"
        elif not publishing or connection != "Connected" or row["connection"] != "Connected":
            state = "Stale"
        elif row["value"] is None:
            state = "Unavailable"
        else:
            state = "Current"
        if row["value"] is not None:
            write_value(prim, row)
        attr(prim, "sampleState", T.Token, state)
    return layer


def file_version(path):
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size


class UsdaOutput:
    def __init__(self, path, translate=str, *, period=None):
        self.path = Path(path)
        self.translate = translate
        self.period = period
        self.last_version = None
        self.last_stamp = None
        self.marker = Path(str(path) + ".opcua-stop")

    def _replace(self, pending, original, publishing):
        # A Windows reader can briefly hold the destination open. Retry the same
        # snapshot within the current period, checking ownership on every attempt.
        delays = (0, 0.01, 0.03, 0.06) if publishing else (0, 0.05, 0.15, 0.3, 0.5)
        for index, delay in enumerate(delays):
            if delay:
                time.sleep(delay)
            if file_version(self.path) != original:
                raise OSError(f"File changed during publication: {self.path}")
            try:
                os.replace(pending, self.path)
                return
            except OSError as exc:
                if publishing and not (isinstance(exc, PermissionError) or getattr(exc, "winerror", None) in (32, 33)):
                    raise
                if index == len(delays) - 1:
                    raise

    def _mark_stopped(self):
        # Only the last snapshot written by this writer may be invalidated.
        try:
            if not self.last_stamp or file_version(self.path) != self.last_version:
                return False
            with self.marker.open("x", encoding="ascii") as marker:
                marker.write(FORMAT + " " + self.last_stamp)
        except OSError:
            return False
        return True

    def _clear_marker(self):
        try:
            if self.marker.is_file() and not self.marker.is_symlink():
                with self.marker.open("rb") as marker:
                    raw = marker.read(128).decode("ascii")
                if raw.startswith(FORMAT + " "):
                    datetime.fromisoformat(raw[len(FORMAT) + 1:])
                    self.marker.unlink()
        except (OSError, ValueError):
            pass  # A marker from another publication is ignored on read.

    def save(self, source, connection, publishing, rows):
        try:
            self._save(source, connection, publishing, rows)
        except OSError as exc:
            if publishing:
                raise
            if self._mark_stopped():
                raise OSError(self.translate("USDA 갱신 실패 · 중지 상태를 별도 파일에 기록했습니다.")) from exc
            raise OSError(self.translate("USDA에 중지 상태를 기록하지 못했습니다. 파일 잠금과 폴더 권한을 확인하세요.")) from exc

    def _save(self, source, connection, publishing, rows):
        original = file_version(self.path)
        if self.last_version and original != self.last_version and not publishing:
            raise OSError(f"File changed before stop: {self.path}")
        if original is not None and original != self.last_version:
            existing = Sdf.Layer.OpenAsAnonymous(str(self.path))
            if not existing or existing.customLayerData.get("opcuaFormat") != FORMAT:
                raise ValueError(self.translate("새 .usda 파일이나 수신기가 만든 데이터 파일을 선택하세요."))
            root = existing.GetPrimAtPath("/Telemetry")
            origin = root.attributes.get("opcua:source") if root else None
            if not origin or origin.default != source:
                raise ValueError(self.translate("이 데이터 파일은 다른 OPC UA 서버에서 저장했습니다."))

        layer = make_layer(source, connection, publishing, rows, self.period)
        with TemporaryDirectory(dir=self.path.parent) as directory:
            pending = Path(directory) / "snapshot.usda"
            if not layer.Export(str(pending)):
                raise OSError(f"Cannot export {self.path}")
            version = file_version(pending)
            self._replace(pending, original, publishing)
            self.last_stamp = layer.GetPrimAtPath("/Telemetry").attributes["opcua:publishedAt"].default
            self.last_version = version
            self._clear_marker()
