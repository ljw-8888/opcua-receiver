"""Explicit, endpoint-bound tag mappings shared by the desktop editor and Kit."""
import hashlib
import json
import os
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

FORMAT = "opcua.tag-map/1"


def signature(sample, paths=None):
    """Display aliases and route order may change without changing address identity."""
    routes = sorted([[n.namespace_uri, n.identifier, n.browse_uri, n.browse_name, n.kind]
                     for n in path] for path in (sample.paths if paths is None else paths))
    fields = [routes, sample.browse_uri, sample.browse_name, sample.data_type,
              sample.server_unit, sample.unit]
    return hashlib.sha256(json.dumps(fields, ensure_ascii=False).encode()).hexdigest()


@dataclass(frozen=True)
class Rule:
    target: str
    quantity: str
    unit: str
    description: str
    signature: str
    route_signatures: tuple[str, ...] = ()
    excluded: bool = False
    unitless: bool = False

    @property
    def output(self):
        return self.target, self.quantity

    def matches(self, sample):
        if not self.excluded and not compatible(sample, self.unit):
            return False
        if self.signature == signature(sample):
            return True
        # Browsing a wider branch can reveal further paths to the same variable.
        # Every previously verified route must still exist, including its metadata.
        # A legacy single-route signature already includes the original route.
        if len(sample.paths) <= max(1, len(self.route_signatures)):
            return False
        current = {signature(sample, (p,)) for p in sample.paths}
        return set(self.route_signatures or (self.signature,)) <= current


def unit_conflict(sample):
    return (sample.quality == "UnitMismatch" or
            bool(sample.server_unit.strip() and sample.server_unit.strip() != sample.unit.strip()))


def compatible(sample, unit):
    if unit_conflict(sample):
        return False
    source = sample.unit.strip()
    return not source or source == unit or (source.casefold() in ("fraction", "percent") and unit == "%")


def make_exclusion(sample, description=""):
    routes = tuple(sorted(signature(sample, (p,)) for p in sample.paths)) if len(sample.paths) > 1 else ()
    return Rule("", "", "", description.strip(), signature(sample), routes, excluded=True)


def make_rule(sample, target, quantity, unit="", description="", *, unitless=False):
    target, quantity, unit, description = (v.strip() for v in (target, quantity, unit, description))
    if not target or not quantity:
        raise ValueError("대상과 측정 항목을 모두 입력하세요.")
    if unit_conflict(sample):
        raise ValueError("서버 단위와 수신기 단위가 다릅니다. 수신기에서 단위를 확인하세요.")
    if unitless and (unit or sample.unit.strip()):
        raise ValueError("단위가 있는 항목은 ‘단위 없음’으로 지정할 수 없습니다.")
    unit = unit or sample.unit.strip()
    if not compatible(sample, unit):
        raise ValueError(f"수신 단위가 {sample.unit}입니다. 단위 변경으로 값이 환산되지는 않습니다.")
    routes = tuple(sorted(signature(sample, (p,)) for p in sample.paths)) if len(sample.paths) > 1 else ()
    return Rule(target, quantity, unit, description, signature(sample), routes, unitless=unitless)


def validate(source, rules):
    outputs = set()
    for (endpoint, uri, node), rule in rules.items():
        if not all(isinstance(v, str) and v.strip() for v in (endpoint, uri, node)) or source != endpoint:
            raise ValueError("매핑 설정의 서버 주소가 다르거나 태그 주소가 비어 있습니다.")
        if (not all(isinstance(v, str) for v in (rule.target, rule.quantity, rule.unit, rule.description, rule.signature))
                or any(not isinstance(v, str) or len(v) != 64 for v in rule.route_signatures)
                or type(rule.excluded) is not bool or type(rule.unitless) is not bool
                or (rule.unitless and rule.unit) or len(rule.signature) != 64):
            raise ValueError("매핑 설정에 잘못된 항목이 있습니다.")
        if rule.excluded:
            if rule.target or rule.quantity or rule.unit or rule.unitless:
                raise ValueError("제외된 태그에 변환 대상이나 단위를 지정할 수 없습니다.")
            continue
        if not rule.target.strip() or not rule.quantity.strip():
            raise ValueError("변환 대상과 측정 항목을 입력하세요.")
        if rule.output in outputs:
            raise ValueError(f"{rule.target} / {rule.quantity}에 두 개 이상의 태그가 지정됐습니다.")
        outputs.add(rule.output)


def save_rules(path, source, rules):
    validate(source, rules)
    entries = [dict(namespace_uri=uri, identifier=node, **asdict(rule))
               for (_, uri, node), rule in sorted(rules.items())]
    data = dict(format=FORMAT, source=source, rules=entries)
    path = Path(path)
    if path.suffix.lower() != ".json":
        raise ValueError("매핑 설정은 .json 파일로 저장하세요.")
    if path.exists():
        load_rules(path, source)
    with TemporaryDirectory(dir=path.parent) as folder:
        tmp = Path(folder) / "mapping.json"
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)


def read_rules(path):
    path = Path(path)
    if path.stat().st_size > 32 * 1024 * 1024:
        raise ValueError("매핑 파일 크기가 32 MB를 넘습니다.")
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or data.get("format") != FORMAT or not isinstance(data.get("rules"), list):
        raise ValueError("Translator에서 저장한 매핑 설정(.json)을 선택하세요. 수신 태그 목록은 수신기에서 엽니다.")
    source = data.get("source")
    if not isinstance(source, str) or not source.strip():
        raise ValueError("매핑 파일에 서버 주소가 없습니다.")
    rules = {}
    for row in data["rules"]:
        try:
            key = (source, row["namespace_uri"], row["identifier"])
            if key in rules:
                raise ValueError("같은 태그 주소가 두 번 등록되어 있습니다.")
            routes = row.get("route_signatures", [])
            if not isinstance(routes, list):
                raise ValueError("매핑 설정의 경로 정보가 올바르지 않습니다.")
            rules[key] = Rule(row["target"], row["quantity"], row["unit"], row["description"],
                              row["signature"], tuple(routes), row.get("excluded", False),
                              row.get("unitless", False))
        except (TypeError, KeyError) as exc:
            raise ValueError("매핑 설정에 잘못된 행이 있습니다.") from exc
    validate(source, rules)
    return source, rules


def load_rules(path, source):
    endpoint, rules = read_rules(path)
    if endpoint != source:
        raise ValueError("서버 주소가 다릅니다. Windows Translator에서 원본을 대조한 뒤 새 파일로 저장하세요.")
    return rules


def duplicate_fields(rows):
    counts = Counter((m.target, m.quantity) for m in rows if m.target)
    return {pair for pair, n in counts.items() if n > 1}
