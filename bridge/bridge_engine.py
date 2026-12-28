"""Adapter from receiver publications to the same Snapshot consumed by Translator."""
import sys
from ctypes import c_float
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

if __package__ == "hd_opcua_bridge.core":
    from .telemetry import Snapshot, Sample, _paths
    from .tag_schema import tag_name, VALUE_TYPE_NAMES
    from .receiver import address_key
    from .tag_files import apply_override
else:
    if not getattr(sys, "frozen", False):
        root = Path(__file__).resolve().parents[1]
        sys.path[:0] = [str(root / part) for part in (
            "opcua-test", "translator", "exts/hd.usda.translator",
            "exts/hd.opcua.receiver/hd_opcua_receiver")]

    from hd_usda_translator.telemetry import Snapshot, Sample, _paths
    from tag_schema import tag_name, VALUE_TYPE_NAMES
    from receiver import address_key
    from tag_files import apply_override

# Browse paths and tag identities rarely change between successive samples.
paths_for = lru_cache(maxsize=8192)(_paths)


@lru_cache(maxsize=8192)
def prim_path(source, uri, node):
    return "/Telemetry/Tags/" + tag_name(dict(source=source, namespace_uri=uri, identifier=node))


def capture(receiver, overrides):
    """Apply display overrides to a transient snapshot of the selected tags."""
    rows = receiver.snapshot(for_excel=True)
    for row in rows:
        apply_override(row, overrides.get(address_key(row["namespace_uri"], row["identifier"])))
    return rows


def _value(row):
    value = row["value"]
    kind = row["value_type"] or row["data_type"]
    array = isinstance(value, (list, tuple))
    if value is None:
        return None, ""
    if (kind in VALUE_TYPE_NAMES and len(row.get("dimensions") or ()) <= 1
            and not (array and any(isinstance(v, (list, tuple)) for v in value))):
        def scalar(number):
            return c_float(number).value if kind == "Float" else number
        return (tuple(map(scalar, value)) if array else scalar(value)), ""
    if kind == "DateTime" and not array:
        return value.isoformat(), ""
    # Translator marks encoded UA structures unavailable. No binary round trip needed.
    return None, "UaBinaryVariantBase64"


def memory_snapshot(source, connection, rows, *, publishing=True):
    tags = {}
    for row in rows:
        uri, node = row["namespace_uri"], row["identifier"]
        key = source, uri, node
        if not uri or not node or source != row["source"] or key in tags:
            raise ValueError("서버 주소 또는 태그 식별자가 올바르지 않거나 중복됐습니다.")
        if not row["received_at"]:
            state = "Waiting" if row["quality"] == "Missing" else "Unavailable"
        elif not publishing or connection != "Connected" or row["connection"] != "Connected":
            state = "Stale"
        elif row["value"] is None:
            state = "Unavailable"
        else:
            state = "Current"
        value, encoding = _value(row)
        tags[key] = Sample(
            value=value, unit=row["unit"], quality=row["quality"], state=state,
            received_at=row["received_at"], encoding=encoding, display_name=row["metric"],
            data_type=row["data_type"], value_type=row["value_type"],
            source_timestamp=row["source_timestamp"], prim_path=prim_path(*key),
            paths=paths_for(row.get("browse_paths", "[]"), (uri, node)),
            browse_name=row.get("browse_name", ""), browse_uri=row.get("browse_uri", ""),
            server_name=row.get("server_display_name", ""), server_unit=row.get("server_unit", ""),
            unit_changed=row.get("unit_changed", False))
    return Snapshot(source, connection, publishing, datetime.now(timezone.utc), tags)
