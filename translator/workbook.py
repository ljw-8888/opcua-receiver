"""Mapping workbooks are edited offline. Live input always comes from the receiver USDA."""
import hashlib
import json
import os
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Protection, Side
from openpyxl.utils import get_column_letter

if not getattr(sys, "frozen", False):
    sys.path.append(str(Path(__file__).resolve().parents[1] / "exts/hd.opcua.receiver/hd_opcua_receiver"))

from display_format import korea_time, natural_key
from hd_usda_translator.mapping import make_exclusion, make_rule, signature, validate

OLD_HEADERS = ("서버 경로", "원본 태그", "수신 단위", "대상", "측정 항목", "출력 단위", "설명",
           "자료형", "NodeId", "Namespace URI", "Endpoint", "원본 확인", "행 확인")
V1_HEADERS = ("서버 경로 (원본)", "원본 태그", "수신 단위", "측정 대상 (입력)", "측정 항목 (입력)",
           "출력 단위 (입력)", "설명 (선택)", *OLD_HEADERS[7:])
DIVIDER = Side(style="medium", color="157258")
HEADERS = (*V1_HEADERS[:2], "원본 단위", *V1_HEADERS[3:])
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
        cell.fill = PatternFill("solid", fgColor="157258" if editing and 4 <= i <= 7 else "293F45")
        cell.font = Font(bold=True, color="FFFFFF")
        cell.alignment = Alignment(vertical="center", indent=1)
        sheet.column_dimensions[get_column_letter(i)].width = width
    return book, sheet


def append(sheet, i, values, editing=False, unit_input=False):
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
        editable = editing and (4 <= col <= 7 or (col == 3 and unit_input))
        color = ("E0F2E9" if i % 2 else "EBF7F1") if editable else ("F0F4F6" if i % 2 else "FAFBFC")
        cell.fill = PatternFill("solid", fgColor=color)
        cell.alignment = Alignment(vertical="center", wrap_text=col == 1 or "\n" in str(value))
        if editable:
            cell.number_format = "@"
            cell.protection = Protection(locked=False)
            if col == 4:
                cell.border = Border(left=DIVIDER)
            elif col == 7:
                cell.border = Border(right=DIVIDER)
    sheet.row_dimensions[i].height = 34 if editing or any("\n" in str(v) for v in values) else 22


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


def original(key, sample):
    endpoint, uri, node = key
    name = sample.server_name or sample.browse_name or sample.display_name
    cols = (sample.path_text, name, sample.unit, sample.data_type, node, uri, endpoint)
    digest = hashlib.sha256(json.dumps([key, signature(sample)]).encode()).hexdigest()
    return (*cols, digest)


class TemplateErrors(ValueError):
    def __init__(self, issues):
        self.issues = issues
        super().__init__(f"오류 {len(issues)}건 · 매핑을 적용하지 않았습니다.\n" + "\n".join(issues[:5]))


def original_matches(key, sample, cols):
    if original(key, sample) == cols:
        return True
    # Verify the original subset with its stored digest when browsing has
    # revealed additional paths since the template was exported.
    if not cols[0] or not sample.paths:
        return False
    paths = {}
    for route in sample.paths:
        name = " › ".join(n.name for n in route)
        if name in paths:
            return False
        paths[name] = route
    names = cols[0].split("\n")
    if any(n not in paths for n in names):
        return False
    return original(key, replace(sample, paths=tuple(paths[n] for n in names))) == cols


def template(path, snapshot, rules):
    book, sheet = create_sheet("태그 매핑", HEADERS, (45, 27, 16, 25, 25, 23, 28, 15, 32, 36, 44, 14, 14), True)
    sheet["A1"].comment = Comment("녹색 칸만 편집하세요. 수신 단위가 없는 태그는 C열에 원본 단위를 입력합니다.", "USDA Translator")
    sheet["C1"].comment = Comment("원본 단위가 비어 있으면 정의서의 단위를 입력하세요. 0~1은 fraction, 0~100은 %입니다.", "USDA Translator")
    for col, text in zip("DEFG", (
        "예시  Stream 1, Tank 1. 제외하려면 대상에 ‘제외’만 입력하고 측정 항목과 출력 단위는 비우세요.",
        "예시  Pressure, Temperature, Level. 비워 둔 행은 기존 매핑을 유지합니다.",
        "비우면 원본 단위를 유지합니다. 원본 fraction을 %로 출력하면 100을 곱합니다. 단위가 없는 항목에는 ‘단위 없음’을 입력하세요.",
        "선택 사항. 예시  분리기 입구 압력")):
        sheet[col + "1"].comment = Comment(text, "USDA Translator")
    sheet.column_dimensions["L"].hidden = True
    sheet.column_dimensions["M"].hidden = True
    ordered = sorted(snapshot.tags.items(), key=lambda pair: (natural_key(pair[1].path_text),
                                                            natural_key(pair[1].display_name), pair[0]))
    for i, (key, sample) in enumerate(ordered, 2):
        src = original(key, sample)
        rule = rules.get(key)
        fields = ("",) * 4
        if rule and rule.matches(sample):
            if rule.excluded:
                fields = ("제외", "", "", rule.description)
            else:
                fields = (rule.target, rule.quantity, "단위 없음" if rule.unitless else rule.unit, rule.description)
        source_unit = sample.unit or (rule.input_unit if rule and rule.matches(sample) else "")
        append(sheet, i, (*src[:2], source_unit, *fields, *src[3:], row_digest(src)), True, not sample.unit)
    finish(book, sheet, path)


@dataclass
class Review:
    source: str = ""
    entries: dict = field(default_factory=dict)
    missing: list = field(default_factory=list)
    changed: list = field(default_factory=list)


def inspect_template(path, snapshot, rules):
    report = Review()
    book = load_workbook(path, read_only=True, data_only=False, keep_links=False)
    entries, issues, seen, lines = report.entries, [], set(), {}
    try:
        if "태그 매핑" not in book.sheetnames:
            raise ValueError("Translator에서 ‘매핑표 내보내기’로 만든 태그 매핑 파일을 선택하세요.")
        sheet = book["태그 매핑"]
        rows = sheet.iter_rows(max_col=len(HEADERS))
        header = tuple(c.value for c in next(rows, ()))
        legacy = header == OLD_HEADERS[:-1] + (None,)
        if header not in (HEADERS, V1_HEADERS, OLD_HEADERS) and not legacy:
            raise ValueError("열 이름과 순서를 원래 양식대로 유지하세요.")
        for line, cells in enumerate(rows, 2):
            if any(c.data_type == "f" for c in cells):
                issues.append(f"{line}행  수식을 값으로 바꿔 주세요.")
                continue
            cols = tuple("" if c.value is None else str(c.value) for c in cells)
            fields = cols[3:7]
            if not any(v.strip() for v in fields):
                continue
            original_key = cols[10], cols[9], cols[8]
            key = (snapshot.source, *original_key[1:])
            src = cols[:3] + cols[7:12]
            input_unit = ""
            if header == HEADERS and cols[2] and row_digest(src) != cols[12]:
                src = (*src[:2], "", *src[3:])
                input_unit = cols[2].strip()
            sample = snapshot.tags.get(key)
            report.source = report.source or original_key[0]
            if not all(original_key) or report.source != original_key[0]:
                issues.append(f"{line}행  서버 주소나 태그 주소를 확인하세요.")
            elif not legacy and row_digest(src) != cols[12]:
                issues.append(f"{line}행  원본 열이 바뀌었습니다. 녹색 열만 편집하세요. {key[2]}")
            elif key in seen:
                issues.append(f"{line}행  태그 주소가 중복됩니다. {key[2]}")
            elif legacy and sample is None:
                issues.append(f"{line}행  구형 파일의 원본을 확인할 수 없습니다. {key[2]}")
            elif sample is None:
                report.missing.append(key)
            elif ((report.source != snapshot.source and (not sample.paths or not sample.data_type))
                  or not original_matches(original_key, sample, src)):
                report.changed.append(key)
            else:
                try:
                    target, quantity, unit, desc = (v.strip() for v in fields)
                    if target == "제외" and not quantity and not unit:
                        entries[key] = make_exclusion(sample, desc)
                    else:
                        unitless = unit == "단위 없음"
                        entries[key] = make_rule(sample, target, quantity, "" if unitless else unit, desc,
                                                 unitless=unitless, input_unit=input_unit)
                    lines[key] = line
                except ValueError as exc:
                    issues.append(f"{line}행  {exc}")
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
        raise ValueError("녹색 열에 대상과 측정 항목을 입력하세요.")
    validate(snapshot.source, rules | entries)
    return report


def read_template(path, snapshot, rules):
    """Strict import for callers without an interactive review step."""
    report = inspect_template(path, snapshot, rules)
    if report.source != snapshot.source or report.changed or report.missing:
        raise ValueError("서버 주소 또는 태그 정보가 다릅니다. Translator에서 원본을 확인하세요.")
    return report.entries


def export_results(path, snapshot, rules, rows):
    book, sheet = create_sheet("변환 결과", RESULT, (20, 24, 16, 13, 28, 22, 17, 52, 23, 16, 13, 35, 37, 48, 32))
    for i, (key, m) in enumerate(rows.items(), 2):
        s = snapshot.tags[key]
        rule = rules.get(key)
        append(sheet, i, (m.target, m.quantity if m.target else "", m.value, "단위 없음" if rule and rule.unitless else m.unit,
                          rule.description if rule else "",
                          m.status, s.quality, s.path_text, s.server_name or s.display_name, s.value,
                          s.unit or (rule.input_unit if rule else ""), key[2], key[1], key[0], korea_time(s.received_at)))
    finish(book, sheet, path)
