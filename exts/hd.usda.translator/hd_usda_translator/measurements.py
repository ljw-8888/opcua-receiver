"""Interpret receiver tags as measurements for consumers of the example USDA."""
import json
import math
from dataclasses import dataclass, replace
from pathlib import Path

from .telemetry import publication_status
from .mapping import duplicate_fields, make_rule, unit_conflict


_RULES_PATH = Path(__file__).resolve().parents[1] / "data" / "tags.json"
TAG_DEFAULTS = json.loads(_RULES_PATH.read_text(encoding="utf-8"))
_STREAM_FIELDS = {field["tag"]: field for field in TAG_DEFAULTS["fields"]}
TEST_NAMESPACE = "urn:hd:opcua:test:v1"


@dataclass(frozen=True)
class Measurement:
    """A process reading. An unavailable value is None and status gives the reason."""
    target: str
    quantity: str
    value: object
    unit: str
    status: str = "Live"
    quality: str = ""
    received_at: str = ""
    number_format: str = "number"
    namespace_uri: str = ""
    identifier: str = ""


def _interpret_tag(key, sample, stream_fields):
    _, identifier = key
    name = identifier.removeprefix("s=")
    parts = name.split("/") if identifier.startswith("s=") else []
    if len(parts) == 3 and parts[0] in ("Stream", "Equipment") and all(parts):
        group, target, quantity = parts
        field = stream_fields.get(quantity) if group == "Stream" else None
        if field:
            return f"{group} {target}", field.get("label", quantity), field.get("format", "number")
        return f"{group} {target}", quantity, "raw"
    if len(parts) <= 1 and sample and sample.display_name not in ("", name, identifier):
        name = f"{sample.display_name} ({identifier})"
    return "", name, "raw"


def trial_rules(snapshot, existing):
    """Propose explicit, reusable rules only for the known test namespace."""
    occupied = {r.output for r in existing.values()}
    proposals = {}
    for key, sample in snapshot.tags.items():
        if key in existing or key[1] != TEST_NAMESPACE or sample.unit_changed or unit_conflict(sample):
            continue
        target, quantity, fmt = _interpret_tag(key[1:], sample, _STREAM_FIELDS)
        if not target or (target, quantity) in occupied:
            continue
        if fmt == "percent" and sample.unit.strip().casefold() not in ("fraction", "percent", "%"):
            continue
        unit = "%" if fmt == "percent" else sample.unit
        proposals[key] = make_rule(sample, target, quantity, unit)
    ambiguous = duplicate_fields(proposals.values())
    return {k: r for k, r in proposals.items() if r.output not in ambiguous}


def current_reading(sample, status, number_format):
    """Return the numeric or raw value, unit and availability from the same sample."""
    if sample is None:
        return None, "", "No tag"
    value, unit = sample.value, sample.unit
    if unit_conflict(sample):
        return None, sample.server_unit, "Check unit"
    if status != "Live":
        return None, unit, status
    if sample.state != "Current":
        return None, unit, sample.state or "Unavailable"
    if not sample.quality.startswith("Good"):
        return None, unit, sample.quality or "Unknown quality"
    if sample.encoding or value is None:
        return None, unit, "Unavailable"
    if number_format == "raw" and not isinstance(value, float):
        # USD arrays must not be mutable through a shared measurement.
        if type(value).__module__ == "pxr.Vt":
            value = tuple(value)
        return value, unit, "Live"
    if type(value) not in (int, float) or not math.isfinite(value):
        return None, unit, "Unavailable"
    if number_format == "percent":
        scale = unit.strip().casefold()
        if scale == "fraction":
            value *= 100
        elif scale not in ("%", "percent"):
            return None, unit, "Check unit"
        if not 0 <= value <= 100:
            return None, "%", "Out of range"
        unit = "%"
    return value, unit, "Live"


def parse_measurement(snapshot, key, status, stream_fields=_STREAM_FIELDS):
    """Resolve a selected (namespace URI, identifier) within one publication."""
    sample = snapshot.tags.get((snapshot.source, *key)) if snapshot is not None else None
    target, quantity, number_format = _interpret_tag(key, sample, stream_fields)
    if snapshot is None:
        return Measurement(target, quantity, None, "", "No snapshot",
                           namespace_uri=key[0], identifier=key[1])
    value, unit, state = current_reading(sample, status, number_format)
    if sample and sample.unit_changed and status == "Live":
        value, unit, state = None, sample.server_unit, "Check unit"
    return Measurement(
        target, quantity, value, unit, status=state, number_format=number_format,
        quality=sample.quality if sample else "",
        received_at=sample.received_at if sample else "",
        namespace_uri=key[0], identifier=key[1],
    )


def _readings(snapshot, status, rules=None):
    for address, sample in snapshot.tags.items():
        _, uri, identifier = address
        rule = rules.get(address) if rules is not None else None
        # An explicit mapping (including an empty one) is authoritative. Never
        # resurrect a removed entry by parsing its identifier.
        if rules is not None and rule is None:
            state = "Check unit" if unit_conflict(sample) or sample.unit_changed else "Unmapped"
            yield Measurement("", "", None, "", state, sample.quality, sample.received_at,
                              "raw", uri, identifier)
            continue
        if rule is None:
            row = parse_measurement(snapshot, (uri, identifier), status)
            if not row.target and row.status != "Check unit":
                row = replace(row, value=None, status="Unmapped")
            yield row
            continue
        fmt = "percent" if rule.unit == "%" and sample.unit.casefold() in ("fraction", "percent") else "raw"
        if status != "Live":
            value, state = None, status
        elif unit_conflict(sample):
            value, state = None, "Check unit"
        elif sample.state in ("Waiting", "Stale"):
            value, state = None, sample.state
        elif not rule.matches(sample):
            value, state = None, "Mapping changed"
        else:
            value, _, state = current_reading(sample, status, fmt)
        yield Measurement(rule.target, rule.quantity, value, rule.unit, state, sample.quality,
                          sample.received_at, fmt, uri, identifier)


def translate(snapshot, status, rules=None):
    return _check_duplicates(tuple(_readings(snapshot, status, rules)))


def _check_duplicates(rows):
    if duplicates := duplicate_fields(rows):
        return tuple(replace(m, value=None, status="Duplicate") if (m.target, m.quantity) in duplicates
                     else m for m in rows)
    return rows


def iter_measurements(snapshot, timeout=10):
    """Yield one measurement per stored tag, including its current availability."""
    yield from translate(snapshot, publication_status(snapshot, timeout))


_last_snapshot = None
_last_status = ""
_last_rules = None
_latest: tuple[Measurement, ...] = ()
_explicit_sources = {}


def explicit_source(row, address):
    """Only a badge pinned to an exact UA address can disambiguate this field."""
    pair = _explicit_sources.get(address)
    return pair[1] if pair and pair[0] is row else row


def get_latest_measurements() -> tuple[Measurement, ...]:
    """Return all measurements from the last completed watch cycle, without file I/O."""
    return _latest


def _publish(snapshot, status="", rules=None):
    global _last_snapshot, _last_status, _last_rules, _latest, _explicit_sources
    if snapshot is _last_snapshot and status == _last_status and rules is _last_rules:
        return
    raw = tuple(_readings(snapshot, status, rules)) if snapshot is not None else ()
    checked = _check_duplicates(raw)
    _explicit_sources = {(m.namespace_uri, m.identifier): (m, original)
                         for m, original in zip(checked, raw) if m is not original}
    _latest = checked
    _last_snapshot, _last_status, _last_rules = snapshot, status, rules
