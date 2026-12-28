"""Compare a supplier's worksheet to one receiver snapshot without guessing tag meanings."""
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass, field, replace
from pathlib import Path
import re

from openpyxl import load_workbook

from hd_usda_translator.mapping import Rule, make_rule, validate
from hd_usda_translator.measurements import current_reading


COLUMNS = {
    "node": ("NodeId", "태그주소", "노드아이디", "노드 ID", "identifier"),
    "uri": ("Namespace URI", "네임스페이스URI", "nsuri", "URI", "공통 URI"),
    "path": ("서버 경로", "전체 경로", "경로", "BrowsePath", "Path", "서버 경로 (원본)"),
    "code": ("태그 코드", "원본 태그", "태그명", "태그", "BrowseName", "Tag", "TagCode", "Tag Name", "태그 명칭"),
    "dtype": ("자료형", "데이터 형식", "DataType"),
    "target": ("측정 대상", "설비 및 배관", "설비명", "대상", "설비", "target", "asset"),
    "quantity": ("측정 항목", "측정값 종류", "항목", "Quantity", "metric", "measurement"),
    "unit": ("원본 단위", "수신 단위", "단위", "Unit", "서버 단위", "EngineeringUnit", "source unit", "EU"),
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
            if (sheet.max_column or 0) > 512 or (sheet.max_row or 0) > 100000:
                raise ValueError(f"{sheet.title}의 사용 범위를 줄여 주세요. 최대 10만 행, 512열입니다.")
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


def path_parts(text, separator=""):
    if separator is None:
        return trim_root([text])
    segments = text.split(separator) if separator else re.split(r"[/›→>\\]", text)
    return trim_root(segments)


def trim_root(segments):
    parts = tuple(x.strip() for x in segments if x.strip())
    return parts[1:] if parts and parts[0].casefold() == "objects" else parts


def guess_levels(headers):
    labels = {"area", "system", "equipment", "plant", "line", "unitcode", "site", "zone",
              "구역", "영역", "공정", "설비코드", "장비코드", "시스템", "설비", "계통코드"}
    return tuple(i for i, name in enumerate(headers) if norm(name) in labels
                 or re.fullmatch(r"(?:level|경로|계층|depth)\d+", norm(name)))


@dataclass
class SheetPlan:
    name: str
    rows: list
    header: int
    columns: dict
    common_uri: str = ""
    levels: tuple = ()
    separator: str | None = ""

    def validate(self):
        c = self.columns
        for required in ("target", "quantity"):
            if required not in c:
                raise ValueError(f"{COLUMNS[required][0]} 열을 지정하세요.")
        if not self.levels and not c.keys() & {"node", "path", "code"}:
            raise ValueError("NodeId, 서버 경로, 태그 코드 중 한 가지는 지정하세요.")
        indices = [*c.values(), *self.levels]
        if len(set(indices)) != len(indices):
            raise ValueError("같은 열을 중복 지정했습니다. 경로에 태그 코드가 포함되면 태그 코드 열은 비워 두세요.")
        if self.levels and "path" in c:
            raise ValueError("경로는 한 열 또는 계층별 열 중 하나로 지정하세요.")

    def entries(self):
        for line, row in enumerate(self.rows[self.header+1:], self.header+2):
            def cell(i):
                return row[i] if i < len(row) else ""

            v = {k: cell(i) for k, i in self.columns.items()}
            levels = tuple(cell(i) for i in self.levels)
            if not any(v.values()) and not any(levels):
                continue
            if levels:
                v["path"] = " › ".join(x for x in levels if x)
            v.setdefault("uri", self.common_uri.strip())
            parts = trim_root(levels) if levels else path_parts(v.get("path", ""), self.separator)
            yield line, v, parts, any(x.startswith("=") for x in (*v.values(), *levels))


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
    sheet: str = ""
    values: dict = field(default_factory=dict)
    manual: bool = False
    choices: tuple = ()

    @property
    def row_id(self):
        return self.sheet, self.line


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
    plan = SheetPlan("", rows, header, columns, common_uri)
    return compare_many(snapshot, existing, [plan], english, percent)


def compare_many(snapshot, existing, plans, english=True, percent=False, overrides=None):
    """Check identity per sheet, then check collisions across the entire selection."""
    by_path, by_node, by_code = defaultdict(set), defaultdict(set), defaultdict(set)
    for key, sample in snapshot.tags.items():
        by_node[key[2]].add(key)
        for name in (sample.browse_name, sample.server_name, sample.display_name):
            if name:
                by_code[name].add(key)
        for route in identities(sample):
            by_path[route].add(key)
    matches, seen = [], set()
    overrides = overrides or {}
    for plan in plans:
        try:
            plan.validate()
        except ValueError as exc:
            raise ValueError(f"{plan.name}  ·  {exc}") from exc
    entries = ((plan.name, *data) for plan in plans for data in plan.entries())
    for sheet, line, values, parts, formula in entries:
        node, code = values.get("node", ""), values.get("code", "")
        rawpath, uri = values.get("path", ""), values["uri"]
        result = Match(line, "확인 필요", "", path=rawpath, node=node, sheet=sheet, values=values)
        matches.append(result)
        if formula:
            result.reason = "수식 대신 확인된 값을 입력하세요."
            continue
        # ns=2 is a session index, not a stable namespace identifier.
        if node.startswith("ns="):
            result.reason = "ns 번호는 서버마다 다릅니다. Namespace URI와 식별자(i=…, s=…)를 나눠 입력하세요."
            continue
        if code and parts and parts[-1] != code:
            parts += (code,)
        if node:
            options = by_node.get(node, set())
        elif parts:
            options = by_path.get(parts, set())
        elif code:
            options = by_code.get(code, set())
        else:
            result.reason = "NodeId, 경로, 태그 코드가 비어 있습니다."
            continue
        if uri:
            options = {k for k in options if k[1] == uri}
        if not options:
            if not node and parts and code and by_code.get(code):
                result.reason = "태그 코드는 있지만 경로나 URI가 다릅니다. 경로 열과 구분 기호를 확인하세요."
            else:
                result.category, result.reason = "정의서만", "수신 목록에 주소가 없습니다."
            continue
        if len(options) > 1 and node and parts:
            options = {k for k in options if any(parts == route or (not code and parts == route[:-1])
                       for route in identities(snapshot.tags[k]))}
        if not node or not uri:
            result.choices = tuple(sorted(k for k in options if not code or k in by_code[code]))
        if result.row_id in overrides:
            key = overrides[result.row_id]
            if key not in options:
                result.reason = "선택한 수신 태그가 정의서와 다릅니다."
                continue
            result.manual = True
            result.choices = ()
        elif len(options) != 1:
            result.reason = ("경로가 다릅니다." if not options else
                             "같은 식별자 또는 코드가 여러 개입니다. 수신 태그를 선택하세요.")
            continue
        else:
            key, = options
        seen.add(key)
        sample = snapshot.tags[key]
        result.key, result.node = key, key[2]
        result.path = sample.path_text or rawpath
        if code and key not in by_code[code]:
            result.reason = f"태그 코드 불일치 · 정의서 {code} / 수신 {sample.browse_name}"
            continue
        if rawpath and not any(parts == route or (not code and parts == route[:-1])
                               for route in identities(sample)):
            result.choices = ()
            result.reason = f"경로 불일치 · 정의서 {rawpath}"
            continue
        dtype = values.get("dtype", "")
        if dtype and not sample.data_type:
            result.reason = "수신 자료형이 없습니다. 첫 수신 후 다시 대조하세요."
            continue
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
        if not (node or parts or result.manual):
            result.reason = "태그 코드만 있습니다. 수신 태그를 선택하세요."
            continue
        result.rule = rule
        result.candidate = not result.manual and (not node or not uri)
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
            result.category = "후보"
            result.reason = "Namespace URI 미지정" if node else ("경로로 대조" if parts else "태그 코드만 일치")
        elif result.manual:
            result.category, result.reason = "직접 지정", "사용자가 수신 태그를 지정했습니다."
        else:
            result.category, result.reason = "일치", "태그 주소 일치"
        if not sample.unit.strip():
            result.reason += f" · 수신 단위 없음, 정의서 단위 {source} 사용"
    addresses = Counter(m.key for m in matches if m.key)
    outputs = Counter(m.rule.output for m in matches if m.rule)
    for m in matches:
        if m.key and addresses[m.key] > 1:
            m.category, m.reason, m.rule = "중복", "같은 주소가 정의서에 두 번 이상 있습니다.", None
        elif m.rule and outputs[m.rule.output] > 1:
            m.category, m.reason, m.rule = "중복", "측정 대상과 항목이 중복됩니다.", None
    for key in sorted(snapshot.tags.keys() - seen):
        matches.append(Match(0, "수신만", "정의서에 대응하는 행이 없습니다.", key,
                            path=snapshot.tags[key].path_text, node=key[2]))
    return matches


def merge_checked(snapshot, existing, matches, accept_changes=False, accept_candidates=False):
    accepted = {"일치", "직접 지정"}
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
