"""Mapping workbooks are edited offline. Live input always comes from the receiver USDA."""
import hashlib
import json
import os
import sys
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Protection, Side
from openpyxl.utils import get_column_letter

if __package__ == "hd_opcua_bridge.core":
    from .display_format import korea_time, natural_key
    from .mapping import make_exclusion, make_rule, signature, validate
else:
    if not getattr(sys, "frozen", False):
        sys.path.append(str(Path(__file__).resolve().parents[1] / "exts/hd.opcua.receiver/hd_opcua_receiver"))

    from display_format import korea_time, natural_key
    from hd_usda_translator.mapping import make_exclusion, make_rule, signature, validate

OLD_HEADERS = ("서버 경로", "원본 태그", "수신 단위", "대상", "측정 항목", "출력 단위", "설명",
           "자료형", "NodeId", "Namespace URI", "Endpoint", "원본 확인", "행 확인")
V1_HEADERS = ("서버 경로 (원본)", "원본 태그", "수신 단위", "측정 대상 (입력)", "측정 항목 (입력)",
           "출력 단위 (입력)", "설명 (선택)", *OLD_HEADERS[7:])
DIVIDER = Side(style="medium", color="157258")
V2_HEADERS = (*V1_HEADERS[:2], "원본 단위", *V1_HEADERS[3:])
HEADERS = ("서버 경로", "태그 코드", "원본 단위", "측정 대상", "측정 항목", "출력 단위 (선택)",
           "설명 (선택)", *OLD_HEADERS[7:])
SOURCE_HEADERS = (*HEADERS[:7], "데이터 출처", *HEADERS[8:], HEADERS[7])
RESULT = ("측정 대상", "측정 항목", "값", "단위", "설명", "상태", "품질", "서버 경로", "원본 태그",
          "원본값", "원본 단위", "NodeId", "Namespace URI", "Endpoint", "수신 시각 (KST)")


def create_sheet(title, headers, widths, editing=False):
    book = Workbook()
    sheet = book.active
    sheet.title = title
    sheet.freeze_panes = "C2"
    sheet.sheet_view.showGridLines = False
    sheet.row_dimensions[1].height = 27
    for i, (header, width) in enumerate(zip(headers, widths), 1):
        cell = sheet.cell(1, i, header)
        header_color = "293F45"
        if editing and (3 <= i <= 7 or header == "데이터 출처"):
            header_color = "11614E" if i <= 5 else "467565"
        cell.fill = PatternFill("solid", fgColor=header_color)
        cell.font = Font(name="Malgun Gothic", size=10, bold=True, color="FFFFFF")
        cell.alignment = Alignment(vertical="center", indent=1)
        sheet.column_dimensions[get_column_letter(i)].width = width
    return book, sheet


def append(sheet, i, values, editing=False, unit_input=False):
    lines = 1
    for col, value in enumerate(values, 1):
        cell = sheet.cell(i, col)
        if isinstance(value, int) and abs(value) >= 10**15:
            value = str(value)
        if value is not None and not isinstance(value, (str, float, int, bool)):
            value = str(value)
        if isinstance(value, str) and len(value) > 32767:
            raise ValueError(f"{i}행의 내용이 Excel 셀 길이 제한을 넘었습니다.")
        cell.value = value
        if isinstance(value, str):
            cell.data_type = "s"
        editable = editing and (4 <= col <= 7 or (col == 3 and unit_input) or (col == 8 and sheet.cell(1, 8).value == '데이터 출처'))
        color = ("E0F2E9" if i % 2 else "EBF7F1") if editable else ("F0F4F6" if i % 2 else "FAFBFC")
        cell.fill = PatternFill("solid", fgColor=color)
        wrap = col == 1 or "\n" in str(value) or (editing and col in (2, 4, 5, 7))
        cell.alignment = Alignment(vertical="center", wrap_text=wrap, indent=1)
        cell.font = Font(name="Malgun Gothic", size=10, color="125747" if editable else "20363B")
        if wrap and value:
            width = max(1, int(sheet.column_dimensions[get_column_letter(col)].width) - 5)
            lines = max(lines, sum(1 + sum(1 if ord(c) < 128 else 2 for c in line) // width
                                   for line in str(value).split("\n")))
        if editable:
            cell.number_format = "@"
            cell.protection = Protection(locked=False)
            if col == (3 if unit_input else 4):
                cell.border = Border(left=DIVIDER)
            elif col == 7:
                cell.border = Border(right=DIVIDER)
    sheet.row_dimensions[i].height = min(405, max(26 if editing else 22, 17 * lines + 5))


def finish(book, sheet, path):
    path = Path(path)
    if path.suffix.lower() != ".xlsx":
        raise ValueError("Excel 파일명을 .xlsx로 지정하세요.")
    if path.exists():
        previous = load_workbook(path, read_only=True, keep_links=False)
        try:
            if previous.sheetnames != [sheet.title]:
                raise ValueError("다른 용도의 Excel 파일입니다. 새 파일명을 지정하세요.")
        finally:
            previous.close()
    sheet.auto_filter.ref = sheet.dimensions
    with TemporaryDirectory(dir=path.parent) as tmp:
        pending = Path(tmp) / "tags.xlsx"
        book.save(pending)
        os.replace(pending, path)


def row_digest(columns):
    return hashlib.sha256(json.dumps(columns).encode()).hexdigest()


def parent_path(route):
    """Use slash-separated parent names only for display. Match by the USDA identity."""
    parents = route[:-1]
    if len(parents) > 1 and (parents[0].browse_name == "Objects" or parents[0].identifier == "i=85"):
        parents = parents[1:]

    def escape(part):
        return part.replace("%", "%25").replace("/", "%2F").replace("\n", "%0A").replace("\r", "%0D")

    return "/".join(escape(s.name) for s in parents) or "경로 미확인"


def original(key, sample, standard=True):
    endpoint, uri, node = key
    if standard:
        path = "\n".join(sorted(parent_path(p) for p in sample.paths)) or "경로 미확인"
        name = sample.browse_name or sample.server_name or sample.display_name or node
    else:
        path = sample.path_text
        name = sample.server_name or sample.browse_name or sample.display_name
    cols = (path, name, sample.unit, sample.data_type, node, uri, endpoint)
    digest = hashlib.sha256(json.dumps([key, signature(sample)]).encode()).hexdigest()
    return (*cols, digest)


class TemplateErrors(ValueError):
    def __init__(self, issues):
        self.issues = issues
        super().__init__(f"오류 {len(issues)}건 · 매핑을 적용하지 않았습니다.\n" + "\n".join(issues[:5]))


def original_matches(key, sample, cols, standard):
    if original(key, sample, standard) == cols:
        return True
    # Verify the original subset with its stored digest when browsing has
    # revealed additional paths since the template was exported.
    if not cols[0] or not sample.paths:
        return False
    paths = {}
    for route in sample.paths:
        name = parent_path(route) if standard else " › ".join(n.name for n in route)
        if name in paths:
            return False
        paths[name] = route
    names = cols[0].split("\n")
    if any(n not in paths for n in names):
        return False
    return original(key, replace(sample, paths=tuple(paths[n] for n in names)), standard) == cols


def template(path, snapshot, rules, *, backend=None):
    widths = (40, 21, 17, 24, 24, 23, 28, 18, 30, 39, 44, 14, 14)
    headers = SOURCE_HEADERS if backend else HEADERS
    book, sheet = create_sheet("태그 매핑", headers, widths + ((16,) if backend else ()), True)
    notes = (
        "수신한 태그의 상위 경로입니다. 각 계층을 /로 구분합니다. 이름 안의 /는 %2F로 표시합니다. 같은 태그의 다른 경로는 줄을 바꿔 표시합니다.",
        "노란색은 경로와 코드가 같은 태그입니다. 셀 메모 또는 I열 NodeId와 J열 Namespace URI로 구분하세요.",
        "수신 단위가 없으면 정의서의 원본 단위를 입력하세요. 0~1은 fraction, 0~100은 %입니다.",
        "예시  Stream 1, Tank 1. 제외하려면 대상에 ‘제외’만 입력하고 측정 항목과 출력 단위는 비우세요.",
        "예시  Pressure, Temperature, Level. 편집하지 않은 행은 기존 매핑을 유지합니다.",
        "비우면 원본 단위를 유지합니다. 원본 fraction을 %로 출력하면 100을 곱합니다. 단위가 없는 항목에는 ‘단위 없음’을 입력하세요.",
        "선택 사항. 예시  분리기 입구 압력",
    )
    if backend:
        from openpyxl.worksheet.datavalidation import DataValidation
        notes = (*notes, "실측은 HYCONIS, 해석은 HYSYS를 선택하세요. 출처를 구분하지 않으면 비워 둡니다.")
        choices = DataValidation(type="list", formula1='"' + ",".join(backend.ORIGINS) + '"',
                                 allow_blank=True, showErrorMessage=True)
        choices.error = "목록에서 출처를 선택하세요."
        sheet.add_data_validation(choices)
        choices.add(f"H2:H{max(2, len(snapshot.tags) + 1)}")
    for i, text in enumerate(notes, 1):
        if backend and i == 4:
            text += " 여러 대상이 같은 값을 쓰면 Stream 4; Stream 5처럼 세미콜론으로 구분하세요."
        comment = Comment(text, "USDA Translator")
        comment.width, comment.height = 310, 86
        sheet.cell(1, i).comment = comment
    sheet.column_dimensions["L"].hidden = True
    sheet.column_dimensions["M"].hidden = True
    sources = {key: original(key, sample) for key, sample in snapshot.tags.items()}
    labels = Counter(src[:2] for src in sources.values())
    ordered = sorted(sources, key=lambda key: (natural_key(sources[key][0]), natural_key(sources[key][1]), key))
    for i, key in enumerate(ordered, 2):
        sample, src = snapshot.tags[key], sources[key]
        rule = rules.get(key)
        fields = ("",) * 4
        if rule and not rule.matches(sample):
            rule = None
        if rule:
            if rule.excluded:
                fields = ("제외", "", "", rule.description)
            else:
                fields = (getattr(rule, "target_text", rule.target), rule.quantity, "단위 없음" if rule.unitless else rule.unit, rule.description)
        source_unit = sample.unit or (rule.input_unit if rule else "")
        values = (*src[:2], source_unit, *fields, *src[3:], row_digest(src))
        if backend:
            values = (*values[:7], getattr(rule, "origin", ""), *values[8:], values[7])
        append(sheet, i, values, True, not sample.unit)
        if labels[src[:2]] > 1:
            tag = sheet.cell(i, 2)
            tag.fill = PatternFill("solid", fgColor="FFE8AB")
            tag.comment = Comment(f"같은 경로와 코드가 {labels[src[:2]]}개입니다.\n"
                                  f"NodeId   {key[2]}\nNamespace URI   {key[1]}", "USDA Translator")
            tag.comment.width, tag.comment.height = 340, 90
    finish(book, sheet, path)


@dataclass
class Review:
    source: str = ""
    entries: dict = field(default_factory=dict)
    missing: list = field(default_factory=list)
    changed: list = field(default_factory=list)
    skipped: int = 0
    # Original Excel row and labels, even if this tag is absent from the live USDA.
    rows: dict = field(default_factory=dict)


def inspect_template(path, snapshot, rules, *, backend=None):
    report = Review()
    book = load_workbook(path, read_only=True, data_only=False, keep_links=False)
    entries, issues, seen, lines = report.entries, [], set(), {}
    try:
        if "태그 매핑" not in book.sheetnames:
            raise ValueError("‘매핑 Excel 만들기’로 생성한 파일을 선택하세요. 측정 대상과 항목은 그 파일의 D열과 E열에 입력합니다.")
        sheet = book["태그 매핑"]
        rows = sheet.iter_rows(max_col=len(SOURCE_HEADERS))
        header = tuple(c.value for c in next(rows, ()))
        multi = header == SOURCE_HEADERS
        if multi and not backend:
            raise ValueError("출처가 포함된 매핑 Excel은 Windows Data Bridge에서 불러오세요.")
        header = HEADERS if multi else header[:len(HEADERS)]
        legacy = header == OLD_HEADERS[:-1] + (None,)
        if header not in (HEADERS, V2_HEADERS, V1_HEADERS, OLD_HEADERS) and not legacy:
            raise ValueError("열 이름과 순서를 원래 양식대로 유지하세요.")
        for line, cells in enumerate(rows, 2):
            if any(c.data_type == "f" for c in cells):
                issues.append(f"{line}행  수식을 값으로 바꿔 주세요.")
                continue
            cols = tuple("" if c.value is None else str(c.value) for c in cells)
            origin = cols[7].strip().upper() if multi else ""
            if multi:
                cols = (*cols[:7], cols[13], *cols[8:13])
            else:
                cols = cols[:13]
            fields = cols[3:7]
            if not any(v.strip() for v in fields):
                if any(cols):
                    report.skipped += 1
                continue
            original_key = cols[10], cols[9], cols[8]
            key = (snapshot.source, *original_key[1:])
            src = cols[:3] + cols[7:12]
            input_unit = ""
            if header in (HEADERS, V2_HEADERS) and cols[2] and row_digest(src) != cols[12]:
                src = (*src[:2], "", *src[3:])
                input_unit = cols[2].strip()
            sample = snapshot.tags.get(key)
            report.source = report.source or original_key[0]
            if not all(original_key) or report.source != original_key[0]:
                issues.append(f"{line}행  서버 주소나 태그 주소를 확인하세요.")
            elif not legacy and row_digest(src) != cols[12]:
                issues.append(f"{line}행  원본 열이 바뀌었습니다. 녹색 칸만 편집하세요. {key[2]}")
            elif key in seen:
                issues.append(f"{line}행  태그 주소가 중복됩니다. {key[2]}")
            elif legacy and sample is None:
                issues.append(f"{line}행  구형 파일의 원본을 확인할 수 없습니다. {key[2]}")
            elif sample is None:
                report.missing.append(key)
            elif ((report.source != snapshot.source and (not sample.paths or not sample.data_type))
                  or not original_matches(original_key, sample, src, header == HEADERS)):
                report.changed.append(key)
            else:
                try:
                    target, quantity, unit, desc = (v.strip() for v in fields)
                    if target == "제외" and not quantity and not unit:
                        entries[key] = make_exclusion(sample, desc)
                    else:
                        unitless = unit == "단위 없음"
                        if backend:
                            if not multi:
                                origin = getattr(rules.get(key), "origin", "")
                            entries[key] = backend.make_rule(sample, target, quantity, "" if unitless else unit,
                                                              desc, unitless=unitless, input_unit=input_unit, origin=origin)
                        else:
                            entries[key] = make_rule(sample, target, quantity, "" if unitless else unit, desc,
                                                     unitless=unitless, input_unit=input_unit)
                    # Older JSON can include historical metadata that isn't editable in Excel.
                    previous = rules.get(key)
                    if previous and previous.reference and replace(previous, reference=()) == entries[key]:
                        entries[key] = previous
                    lines[key] = line
                except ValueError as exc:
                    issues.append(f"{line}행  {exc}")
            report.rows[key] = (line, cols[0], cols[1], *fields)
            seen.add(key)
    finally:
        book.close()
    assigned = {}
    for key, rule in (rules | entries).items():
        if rule.excluded:
            continue
        ref = f"{lines[key]}행" if key in lines else f"기존 매핑 {key[2]}"
        if rule.output in assigned:
            issues.append(f"{assigned[rule.output]} · {ref}  {rule.target} / {rule.quantity} 중복")
        else:
            assigned[rule.output] = ref
    if issues:
        raise TemplateErrors(issues)
    if not seen:
        raise ValueError("D열에 측정 대상, E열에 측정 항목을 입력한 뒤 다시 불러오세요.")
    (backend.validate if backend else validate)(snapshot.source, rules | entries)
    return report


def read_template(path, snapshot, rules):
    """Strict import for callers without an interactive review step."""
    report = inspect_template(path, snapshot, rules)
    if report.source != snapshot.source or report.changed or report.missing:
        raise ValueError("서버 주소 또는 태그 정보가 다릅니다. Translator에서 원본을 확인하세요.")
    return report.entries


def export_results(path, snapshot, rules, rows, *, backend=None):
    if backend:
        return export_outputs(path, snapshot, rules, backend.expand(rows.values(), rules, snapshot.source))
    return _write_results(path, snapshot, rules, rows.items(), False)


def export_outputs(path, snapshot, rules, outputs):
    """Write the exact ordered Bridge readings selected by the caller, including shared targets."""
    items = (((snapshot.source, m.namespace_uri, m.identifier), m) for m in outputs)
    return _write_results(path, snapshot, rules, items, True)


def _write_results(path, snapshot, rules, items, include_origin):
    widths = (20, 24, 16, 13, 28, 22, 17, 52, 23, 16, 13, 35, 37, 48, 32)
    headers = RESULT
    if include_origin:
        headers, widths = (*headers, "데이터 출처"), (*widths, 18)
    book, sheet = create_sheet("변환 결과", headers, widths)
    count = 0
    for i, (key, m) in enumerate(items, 2):
        count += 1
        s = snapshot.tags[key]
        rule = rules.get(key)
        values = (m.target, m.quantity if m.target else "", m.value, "단위 없음" if rule and rule.unitless else m.unit,
                          rule.description if rule else "",
                          m.status, s.quality, s.path_text, s.server_name or s.display_name, s.value,
                          s.unit or (rule.input_unit if rule else ""), key[2], key[1], key[0], korea_time(s.received_at))
        append(sheet, i, (*values, getattr(m, "origin", "")) if include_origin else values)
    finish(book, sheet, path)
    return count
