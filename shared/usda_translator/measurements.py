"""Convert tag snapshots to measurements for Bridge and the desktop Translator."""
import json
import math
from dataclasses import dataclass, replace
from pathlib import Path

from .telemetry import publication_status
from .mapping import duplicate_fields, unit_conflict


_RULES_PATH = Path(__file__).resolve().parents[1] / "data" / "tags.json"
TAG_DEFAULTS = json.loads(_RULES_PATH.read_text(encoding="utf-8"))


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


def _readings(snapshot, status, rules=None):
    for address, sample in snapshot.tags.items():
        _, uri, identifier = address
        rule = rules.get(address) if rules is not None else None
        if rule is None or rule.excluded:
            if rule:
                state = "Excluded" if rule.matches(sample) else "Mapping changed"
            else:
                state = "Check unit" if unit_conflict(sample) or sample.unit_changed else "Unmapped"
            yield Measurement("", "", None, "", state, sample.quality, sample.received_at,
                              "raw", uri, identifier)
            continue
        original = sample.unit.strip() or rule.input_unit
        fmt = "percent" if rule.unit == "%" else "raw"
        if unit_conflict(sample):
            value, state = None, "Check unit"
        elif not rule.matches(sample):
            value, state = None, "Mapping changed"
        elif not original and rule.unit == "%":
            value, state = None, "Unit unknown"
        elif not rule.unit and not rule.unitless:
            value, state = None, "Unit unknown"
        elif status != "Live":
            value, state = None, status
        else:
            reading = replace(sample, unit=original) if fmt == "percent" and rule.input_unit else sample
            value, _, state = current_reading(reading, status, fmt)
        yield Measurement(rule.target, rule.quantity, value, rule.unit, state, sample.quality,
                          sample.received_at, fmt, uri, identifier)


def translate(snapshot, status, rules=None):
    return _check_duplicates(tuple(_readings(snapshot, status, rules)))


def _check_duplicates(rows):
    if duplicates := duplicate_fields(rows):
        return tuple(replace(m, value=None, status="Duplicate") if (m.target, m.quantity) in duplicates
                     else m for m in rows)
    return rows


def iter_measurements(snapshot, timeout=10, rules=None):
    """Yield one measurement per stored tag, including its current availability."""
    yield from translate(snapshot, publication_status(snapshot, timeout), rules)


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
