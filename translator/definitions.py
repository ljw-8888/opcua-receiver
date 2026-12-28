"""Compare a supplier's worksheet to one receiver snapshot without guessing tag meanings."""
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass, replace
from pathlib import Path
import re

from openpyxl import load_workbook

from hd_usda_translator.mapping import Rule, make_rule, validate
from hd_usda_translator.measurements import current_reading


COLUMNS = {
    "node": ("NodeId", "태그주소", "노드아이디", "노드 ID", "identifier"),
    "uri": ("Namespace URI", "네임스페이스URI", "nsuri"),
    "path": ("서버 경로", "전체 경로", "경로", "BrowsePath", "Path", "서버 경로 (원본)"),
    "code": ("태그 코드", "원본 태그", "태그명", "태그", "BrowseName", "Tag", "TagCode"),
    "dtype": ("자료형", "데이터 형식", "DataType"),
    "target": ("측정 대상", "설비 및 배관", "설비명", "대상", "설비", "target", "asset"),
    "quantity": ("측정 항목", "측정값 종류", "항목", "Quantity", "metric"),
    "unit": ("원본 단위", "수신 단위", "단위", "Unit", "서버 단위", "EngineeringUnit"),
    "desc": ("설명", "비고", "계통", "Description"),
}
# These are presentation choices only. Identity always comes from the USDA.
ENGLISH = {
    "압력": "Pressure", "온도": "Temperature", "밀도": "Density", "유속": "Velocity",
    "질량유량": "Mass Flow", "체적유량": "Volume Flow", "액상비율": "Liquid Fraction",
    "기상비율": "Vapor Fraction", "수위비율": "Level Percent", "수위높이": "Level Height",
    "수위": "Level", "유량": "Flow",
}


def norm(text):
    return re.sub(r"[\s_\-]+", "", text.casefold())


def guess(headers):
    labels = [norm(h) for h in headers]
    result = {}
    for name, aliases in COLUMNS.items():
        for alias in aliases:
            if labels.count(norm(alias)) == 1:
                result[name] = labels.index(norm(alias))
                break
    return result


def read_sheets(path):
    if Path(path).stat().st_size > 32 * 1024 * 1024:
        raise ValueError("32 MB 이하의 태그 정의서를 선택하세요.")
    sheets = {}
    with closing(load_workbook(path, read_only=True, data_only=False, keep_links=False)) as book:
        for sheet in book.worksheets:
            if sheet.sheet_state != "visible":
                continue
            rows = []
            for row in sheet.iter_rows():
                if len(rows) >= 100000 or len(row) > 512:
                    raise ValueError(f"{sheet.title}의 사용 범위를 줄여 주세요. 최대 10만 행, 512열입니다.")
                rows.append(tuple("" if c.value is None else str(c.value).strip() for c in row))
            if any(any(row) for row in rows):
                sheets[sheet.title] = rows
    if not sheets:
        raise ValueError("표시할 시트가 없습니다.")
    return sheets


def common_namespace(sheets):
    """Use a labelled workbook setting only, never infer identity from the open file."""
    labels = {norm(name) for name in COLUMNS["uri"]}
    values = {right for rows in sheets.values() for row in rows[:50]
              for left, right in zip(row, row[1:])
              if norm(left) in labels and re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", right)}
    return values.pop() if len(values) == 1 else ""


def best_header(rows):
    return max(range(min(len(rows), 30)), key=lambda i: len(guess(rows[i])))


def path_parts(text):
    parts = tuple(x.strip() for x in re.split(r"[/›→>\\]", text) if x.strip())
    return parts[1:] if parts and parts[0].lower() == "objects" else parts


def identities(sample):
    for route in sample.paths:
        for attr in ("name", "browse_name"):
            yield tuple(getattr(n, attr) for n in route[1:])


@dataclass
class Match:
    line: int
    category: str
    reason: str
    key: tuple | None = None
    rule: Rule | None = None
    path: str = ""
    node: str = ""
    candidate: bool = False


def percent_preview(sample, source, output):
    if output.strip() != "%" or not source:
        return ""
    reading = replace(sample, unit=source)
    value, _, state = current_reading(reading, "Live", "percent")
    if state == "Out of range":
        return "원본값이 비율 범위를 벗어났습니다."
    if state != "Live":
        return "원본값과 단위를 확인하세요."
    return f"{sample.value:.7g} {source} → {value:.7g} %"



def difference(rule, reference, sample):
    if rule.excluded:
        return "제외됨"
    current = rule.target, rule.quantity, sample.unit or rule.input_unit or rule.unit
    return " · ".join(f"{title} {old or '—'} → {new or '—'}"
                    for title, old, new in zip(("대상", "항목", "원본 단위"), reference, current)
                    if old != new)


def compare(snapshot, existing, rows, header, columns, common_uri="", english=True, percent=False):
    for required in ("target", "quantity"):
        if required not in columns:
            raise ValueError(f"{COLUMNS[required][0]} 열을 지정하세요.")
    if "node" not in columns and "path" not in columns:
        raise ValueError("NodeId 또는 전체 경로 열이 필요합니다.")
    if len(set(columns.values())) != len(columns):
        raise ValueError("같은 열을 중복 지정했습니다.")
    by_path, by_node = defaultdict(set), defaultdict(set)
    for key, sample in snapshot.tags.items():
        by_node[key[2]].add(key)
        for route in identities(sample):
            by_path[route].add(key)
    matches, seen = [], set()
    for line, row in enumerate(rows[header + 1:], header + 2):
        values = {k: row[i] if i < len(row) else "" for k, i in columns.items()}
        if not any(values.values()):
            continue
        node, code = values.get("node", ""), values.get("code", "")
        rawpath = values.get("path", "")
        uri = values.get("uri", "") if "uri" in columns else common_uri.strip()
        result = Match(line, "확인 필요", "", path=rawpath, node=node or code)
        matches.append(result)
        if any(v.startswith("=") for v in values.values()):
            result.reason = "수식 대신 확인된 값을 입력하세요."
            continue
        parts = path_parts(rawpath)
        if code and parts and parts[-1] != code:
            parts += (code,)
        if node:
            options = by_node.get(node, set())
        elif rawpath and parts:
            options = by_path.get(parts, set())
        else:
            result.reason = "주소와 경로가 비어 있습니다."
            continue
        if uri:
            options = {k for k in options if k[1] == uri}
        if not options:
            result.category, result.reason = "정의서만", "수신 목록에 주소가 없습니다."
            continue
        if len(options) != 1:
            result.reason = "주소가 여러 개입니다. Namespace URI와 NodeId를 지정하세요."
            continue
        key, = options
        seen.add(key)
        sample = snapshot.tags[key]
        result.key, result.node = key, key[2]
        result.path = sample.path_text or rawpath
        if code and code not in {sample.browse_name, sample.server_name, sample.display_name}:
            result.reason = f"태그 코드 불일치 · 정의서 {code} / 수신 {sample.browse_name}"
            continue
        if rawpath and not any(parts == route or (not code and parts == route[:-1])
                               for route in identities(sample)):
            result.reason = f"경로 불일치 · 정의서 {rawpath}"
            continue
        dtype = values.get("dtype", "")
        if dtype and dtype.casefold() != sample.data_type.casefold():
            result.reason = f"자료형 불일치 · 정의서 {dtype} / 수신 {sample.data_type}"
            continue
        target, original = values["target"], values["quantity"]
        quantity = ENGLISH.get(norm(original), original) if english else original
        source = values.get("unit") or sample.unit.strip()
        if not source:
            result.reason = "원본 단위를 확인하세요."
            continue
        output = "%" if percent and source.casefold() == "fraction" else source
        desc = " · ".join(v for v in (values.get("desc"), original if original != quantity else "") if v)
        ref = target, quantity, source
        try:
            rule = make_rule(sample, target, quantity, output, desc, input_unit=source, reference=ref)
        except ValueError as exc:
            result.reason = str(exc)
            continue
        result.rule = rule
        result.candidate = not node or not uri
        previous = existing.get(key)
        changes = []
        if previous:
            diff = difference(previous, ref, sample)
            if diff:
                changes.append("정의서 → 기존  " + diff)
            if previous.unit != output:
                changes.append(f"출력 단위 {previous.unit or '—'} → {output}")
            if previous.description and previous.description != desc:
                changes.append(f"설명 {previous.description} → {desc or '—'}")
            if not previous.matches(sample):
                changes.append("기존 매핑의 경로·자료형·단위 확인 필요")
        if changes:
            result.category = "매핑 다름"
            result.reason = " · ".join(changes)
            if result.candidate:
                result.reason += " · 주소 확인 필요"
        elif result.candidate:
            result.category, result.reason = "후보", "전체 경로로 대조" if not node else "Namespace URI 미지정"
        else:
            result.category, result.reason = "일치", "주소 및 원본 정보 확인"
    addresses = Counter(m.key for m in matches if m.key)
    outputs = Counter(m.rule.output for m in matches if m.rule)
    for m in matches:
        if m.key and addresses[m.key] > 1:
            m.category, m.reason, m.rule = "중복", "같은 주소가 정의서에 두 번 이상 있습니다.", None
        elif m.rule and outputs[m.rule.output] > 1:
            m.category, m.reason, m.rule = "중복", "측정 대상과 항목이 중복됩니다.", None
    for key in snapshot.tags.keys() - seen:
        matches.append(Match(0, "수신만", "정의서에 대응하는 행이 없습니다.", key,
                            path=snapshot.tags[key].path_text, node=key[2]))
    return sorted(matches, key=lambda m: (m.line or 10**9, m.node))


def merge_checked(snapshot, existing, matches, accept_changes=False, accept_candidates=False):
    accepted = {"일치"}
    if accept_changes:
        accepted.add("매핑 다름")
    if accept_candidates:
        accepted.add("후보")
    additions = {m.key: m.rule for m in matches if m.rule and m.category in accepted
                 and (not m.candidate or accept_candidates)}
    if not additions:
        raise ValueError("적용할 행이 없습니다.")
    updated = existing | additions
    validate(snapshot.source, updated)
    return updated, len(additions)
