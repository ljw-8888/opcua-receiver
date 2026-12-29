"""Bridge mappings. Addresses identify inputs, origins qualify outputs."""
from dataclasses import asdict, dataclass, replace
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

if __package__ == "hd_opcua_bridge.core":
    from . import mapping as base
    from .measurements import Measurement, _readings, current_reading
else:
    from hd_usda_translator import mapping as base
    from hd_usda_translator.measurements import Measurement, _readings, current_reading

FORMAT = "opcua.data-bridge-map/1"
ORIGINS = ("HYCONIS", "HYSYS")
# Only equivalent spellings. No implicit change of pressure basis or flow scale.
ALIASES = {"bar_g": "barG", "kg/h": "kg/hr", "C": "degC", "fract.": "fraction"}


def equivalent(source, output):
    return base.units_match(ALIASES.get(source, source), ALIASES.get(output, output))


@dataclass(frozen=True)
class SourceRule(base.Rule):
    origin: str = ""
    extra_targets: tuple = ()

    @property
    def output(self):
        return self.target, self.quantity, self.origin

    @property
    def target_text(self):
        return "; ".join((self.target, *self.extra_targets))

    def matches(self, sample):
        raw = sample.unit.strip() or self.input_unit
        if raw and not equivalent(raw, self.unit):
            return False
        plain = replace(self, unit=raw or self.unit)
        return base.Rule.matches(plain, sample)


@dataclass(frozen=True)
class Reading(Measurement):
    origin: str = ""


def make_rule(sample, target, quantity, unit="", description="", *, origin="", input_unit="", unitless=False):
    origin = origin.strip().upper()
    if origin not in ("", *ORIGINS):
        raise ValueError("데이터 출처에는 HYCONIS 또는 HYSYS를 입력하세요.")
    names = tuple(s.strip() for s in target.split(";"))
    if not all(names) or len(names) != len(set(names)):
        raise ValueError("측정 대상에 빈 이름이나 중복된 이름이 있습니다.")
    raw = sample.unit.strip() or input_unit.strip()
    unit = unit.strip() or raw
    if raw and not equivalent(raw, unit):
        raise ValueError(f"{raw} → {unit} 환산을 지원하지 않습니다.")
    rule = base.make_rule(sample, names[0], quantity, raw or unit, description,
                          input_unit=input_unit, unitless=unitless)
    if not origin and len(names) == 1 and base.units_match(raw, unit):
        return replace(rule, unit=unit)
    return SourceRule(**asdict(replace(rule, unit=unit)), origin=origin, extra_targets=names[1:])


def outputs(rule):
    if not rule.excluded:
        for target in (rule.target, *getattr(rule, "extra_targets", ())):
            yield getattr(rule, "origin", ""), target, rule.quantity


def validate(source, rules):
    used = {}
    for key, rule in rules.items():
        if isinstance(rule, SourceRule):
            if rule.origin not in ("", *ORIGINS) or rule.excluded:
                raise ValueError("데이터 출처를 확인하세요.")
            if rule.input_unit and not equivalent(rule.input_unit, rule.unit):
                raise ValueError(f"{key[2]}의 원본 단위와 출력 단위를 확인하세요.")
            if any(not isinstance(n, str) or not n.strip() or n != n.strip() or ";" in n
                   for n in (rule.target, *rule.extra_targets)):
                raise ValueError("측정 대상 이름을 확인하세요.")
            checked = replace(rule, unit=rule.input_unit or rule.unit)
        else:
            checked = rule
        base.validate(source, {key: checked})
        for origin, target, quantity in outputs(rule):
            origins = used.setdefault((target, quantity), set())
            if origin in origins or (origins and (not origin or "" in origins)):
                raise ValueError(f"{target} / {quantity} 중복 · 같은 항목은 출처가 서로 달라야 합니다.")
            origins.add(origin)


def translate(snapshot, status, rules):
    """One row per original tag for editing. Expand only after quality and unit checks."""
    result = []
    for row in _readings(snapshot, status, rules):
        key = snapshot.source, row.namespace_uri, row.identifier
        rule = rules.get(key)
        if isinstance(rule, SourceRule):
            sample = snapshot.tags[key]
            if row.status == "Check unit" and row.unit == "%" and rule.matches(sample):
                raw = sample.unit.strip() or rule.input_unit
                if raw == "fract.":
                    value, _, state = current_reading(replace(sample, unit="fraction"), status, "percent")
                    row = replace(row, value=value, status=state)
            row = Reading(**vars(row), origin=rule.origin)
        result.append(row)
    return tuple(result)


def expand(rows, rules, source):
    expanded = []
    for m in rows:
        if not isinstance(m, Reading):
            m = Reading(**vars(m))
        expanded.append(m)
        rule = rules.get((source, m.namespace_uri, m.identifier))
        for target in getattr(rule, "extra_targets", ()):
            expanded.append(replace(m, target=target))
    return tuple(expanded)


def target_text(rule):
    if rule is None:
        return ""
    return rule.target_text if isinstance(rule, SourceRule) else rule.target


def select_origin(rows, origin=None):
    if origin is None:
        return rows
    if origin not in ("", *ORIGINS):
        raise ValueError("데이터 출처를 확인하세요.")
    return tuple(m for m in rows if getattr(m, "origin", "") == origin)


def read_rules(path):
    path = Path(path)
    if path.stat().st_size > 32 * 1024 * 1024:
        raise ValueError("매핑 파일 크기가 32 MB를 넘습니다.")
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        return base.read_rules(path)
    source = data.get("source")
    if not isinstance(source, str) or not source.strip() or not isinstance(data.get("rules"), list):
        raise ValueError("서버 주소와 매핑 목록을 확인하세요.")
    rules = {}
    for entry in data["rules"]:
        try:
            row = dict(entry)
            key = (source, row.pop("namespace_uri"), row.pop("identifier"))
            row.pop("original", None)
            if key in rules:
                raise ValueError(f"태그 주소 중복  {key[2]}")
            for name in ("route_signatures", "reference", "extra_targets"):
                if name in row:
                    if not isinstance(row[name], list):
                        raise ValueError(f"{name} 형식 오류")
                    row[name] = tuple(row[name])
            cls = SourceRule if "origin" in row else base.Rule
            rules[key] = cls(**row)
        except (TypeError, KeyError) as exc:
            raise ValueError("매핑 설정에 잘못된 행이 있습니다.") from exc
    validate(source, rules)
    return source, rules


def save_rules(path, source, rules, *, originals=None):
    path = Path(path)
    if path.suffix.lower() != ".json":
        raise ValueError("매핑 설정은 .json 파일로 저장하세요.")
    validate(source, rules)
    if path.exists() and read_rules(path)[0] != source:
        raise ValueError("다른 서버의 매핑입니다. 새 파일로 저장하세요.")
    with TemporaryDirectory(dir=path.parent) as folder:
        tmp = Path(folder) / "mapping.json"
        if any(isinstance(r, SourceRule) for r in rules.values()):
            entries = []
            for key, rule in sorted(rules.items()):
                entry = dict(namespace_uri=key[1], identifier=key[2], **asdict(rule))
                if originals and key in originals:
                    entry["original"] = originals[key]
                entries.append(entry)
            data = dict(format=FORMAT, source=source, rules=entries)
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
        else:
            base.save_rules(tmp, source, rules, originals=originals)
        if read_rules(tmp) != (source, rules):
            raise ValueError("저장한 매핑을 다시 읽을 수 없습니다.")
        os.replace(tmp, path)
