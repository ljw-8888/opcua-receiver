"""Exchange a reviewed tag selection between desktop and Kit, without connection settings."""
import json
import os
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from asyncua import ua
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

if __package__:
    from .receiver import excel_value
    from .tag_catalog import address_key
else:
    from receiver import excel_value
    from tag_catalog import address_key


@contextmanager
def new_file(path, suffix):
    path = Path(path)
    if path.suffix.lower() != suffix:
        raise ValueError(f"Expected {suffix}")
    if path.exists():
        raise FileExistsError(path)
    with TemporaryDirectory(dir=path.parent) as folder:
        tmp = Path(folder) / ("tags" + suffix)
        yield tmp
        (os.rename if os.name == "nt" else os.link)(tmp, path)


def export_catalog(path, endpoint, tags):
    book = Workbook()
    sheet = book.active
    sheet.title = "태그 목록"
    nodes = book.create_sheet("경로 상세")
    sheet.append(["경로 번호", "서버 경로", "원본 표시명", "BrowseName", "Namespace URI", "NodeId",
                  "자료형", "서버 단위", "Endpoint"])
    nodes.append(["경로 번호", "순서", "종류", "원본 표시명", "BrowseName", "BrowseName URI",
                  "Namespace URI", "NodeId"])

    def append(table, values):
        row = table.max_row + 1
        for col, value in enumerate(values, 1):
            cell = table.cell(row, col)
            cell.value = excel_value(value)
            if isinstance(cell.value, str):
                cell.data_type = "s"  # Treat server labels as text, including leading "=".

    number = 0
    for tag in tags:
        for route in tag.get("paths") or [[]]:
            number += 1
            name = " › ".join(n["display_name"] or n["browse_name"] or n["identifier"] for n in route)
            append(sheet, (number, name, tag.get("server_display_name", ""), tag.get("browse_name", ""),
                           tag["namespace_uri"], tag["node_id"], tag["data_type"], tag.get("server_unit", ""), endpoint))
            for index, node in enumerate(route, 1):
                append(nodes, (number, index, node["kind"], node["display_name"], node["browse_name"],
                               node["browse_uri"], node["namespace_uri"], node["identifier"]))
    for table, widths in ((sheet, (14, 58, 26, 26, 38, 36, 14, 14, 48)),
                          (nodes, (14, 10, 14, 26, 26, 38, 38, 36))):
        table.freeze_panes = "B2"
        table.auto_filter.ref = table.dimensions
        for cell, width in zip(table[1], widths):
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="226044")
            table.column_dimensions[get_column_letter(cell.column)].width = width
    with new_file(path, ".xlsx") as temp:
        book.save(temp)
    return number


def manual_unit(tag, requested, translate=str):
    """Manual units fill missing metadata. They never change the scale of a sample."""
    unit = requested.strip()
    source = tag.get("server_unit", tag.get("unit", "")).strip()
    if source and unit and unit != source:
        raise ValueError(translate("서버 단위는 {unit}입니다. 단위를 비우거나 서버 단위와 같게 입력하세요.").format(unit=source))
    return "" if source else unit


def apply_override(row, record):
    if not record:
        return
    row["metric"] = record["metric"]
    source = row["server_unit"] or row["unit"]
    requested = record.get("unit_override", "")
    row["unit"] = source or requested
    # A server can start supplying a unit during reconnection.
    if source and requested and source.strip() != requested.strip():
        row.update(value=None, raw_value=None, quality="UnitMismatch")


def _routes(tag):
    return [[[n["namespace_uri"], n["identifier"], n["browse_uri"], n["browse_name"]]
             for n in route] for route in tag.get("paths", ())]


def selection_data(endpoint, tags, overrides):
    rows = []
    for tag in tags:
        override = overrides.get(tag["identifier"], {})
        manual_unit(tag, override.get("unit_override", ""))
        row = {k: tag.get(k, "") for k in ("namespace_uri", "node_id", "browse_name", "data_type", "server_unit")}
        row.update(routes=_routes(tag), alias=override.get("metric", ""), unit_override=override.get("unit_override", ""))
        rows.append(row)
    return dict(version=1, endpoint=endpoint, tags=rows)


def save_selection(path, endpoint, tags, overrides):
    data = selection_data(endpoint, tags, overrides)
    with new_file(path, ".json") as temp:
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def load_selection(path, endpoint):
    path = Path(path)
    if path.stat().st_size > 32 * 1024 * 1024:
        raise ValueError("Selection file too large")
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("tags"), list):
        raise ValueError("Invalid tag list")
    if data.get("endpoint") != endpoint:
        raise ValueError("Endpoint mismatch")
    records = {}
    for row in data["tags"]:
        if (not isinstance(row, dict) or not isinstance(row.get("routes"), list)
                or not all(isinstance(row.get(f), str) for f in ("namespace_uri", "node_id", "alias",
                            "unit_override", "browse_name", "data_type", "server_unit"))):
            raise ValueError("Invalid tag")
        key = address_key(row["namespace_uri"], row["node_id"])
        if key in records:
            raise ValueError("Duplicate tag")
        for route in row["routes"]:
            if (not isinstance(route, list) or len(route) < 2
                    or any(not isinstance(n, list) or len(n) != 4 or
                           any(not isinstance(field, str) for field in n) for n in route)
                    or route[-1][:2] != [row["namespace_uri"], row["node_id"]]):
                raise ValueError("Invalid tag route")
        records[key] = row
    return records


async def browse_selection(receiver, records, progress=None):
    """Follow saved ancestors only if seen while browsing from Objects.

    No NodeId from the imported document is submitted directly to the server.
    """
    catalog, client = receiver.catalog, receiver.client
    if not client or not catalog or catalog.client is not client:
        raise ValueError("서버 항목 조회 후 다시 시도하세요.")
    requested = {tuple(part[:2]) for row in records.values()
                 for route in row["routes"] for part in route[:-1]}
    if requested:
        await catalog.scan(recursive=True, revisit=requested, progress=progress)
    if catalog is not receiver.catalog or client is not receiver.client:
        raise ValueError("서버 연결이 변경되었습니다.")
    return {identity for key in catalog.failures if key in catalog.info
            if (identity := (catalog.info[key]["namespace_uri"], catalog.info[key]["identifier"])) in requested}


def selection_changes(saved, tag):
    """Return the saved and current fields that prevent restoring this address."""
    changes = []
    for field in ("browse_name", "server_unit", "data_type"):
        if saved[field] != tag.get(field, ""):
            changes.append((field, saved[field], tag.get(field, "")))
    if saved["unit_override"] and tag.get("server_unit") and saved["unit_override"] != tag["server_unit"]:
        changes.append(("unit_override", saved["unit_override"], tag["server_unit"]))
    routes = _routes(tag)
    for route in saved["routes"]:
        if route not in routes:
            changes.append(("routes", route, routes))
    return changes


async def check_selection(receiver, records, registered=None):
    """Check discovered nodes or locally registered addresses on the current server."""
    client = receiver.client
    catalog = receiver.catalog
    available = set(catalog.keys) if catalog else set()
    # A directly added Variable was already resolved and read in this session.
    # Do not treat stale cache entries or arbitrary imported addresses as verified.
    if registered:
        for key in (records.keys() & registered.keys()) - available - receiver.direct_keys:
            if records[key]["routes"]:
                continue
            # Only a previously registered direct address can be looked up.
            # Never issue reads based solely on an imported file.
            if not client or client is not receiver.client:
                raise ValueError("Connection changed")
            local = registered[key]
            try:
                await receiver.add_node(local["node_id"], local["namespace_uri"])
            except (ua.UaStatusCodeError, ValueError):
                continue
    known = {t["identifier"]: t for t in receiver.tags}
    available.update(receiver.direct_keys & known.keys())
    await receiver.metadata(records.keys() & available)
    if client is not receiver.client or not client:
        raise ValueError("Connection changed")
    valid, overrides, missing, changed = set(), {}, [], []
    for key, saved in records.items():
        if key not in available:
            missing.append(saved["node_id"])
            continue
        tag = known[key]
        if selection_changes(saved, tag):
            changed.append(saved["node_id"])
            continue
        valid.add(key)
        if saved["alias"] or saved["unit_override"]:
            overrides[key] = dict(tag, metric=saved["alias"] or tag["metric"], unit_override=saved["unit_override"])
    return valid, overrides, missing, changed
