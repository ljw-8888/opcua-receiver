"""Mapping workbooks are edited offline. Live input always comes from the receiver USDA."""
import hashlib
import json
import os
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from hd_usda_translator.mapping import make_rule, signature, validate

HEADERS = ("서버 경로", "원본 태그", "수신 단위", "대상", "측정 항목", "출력 단위", "설명",
           "자료형", "NodeId", "Namespace URI", "Endpoint", "원본 확인")
RESULT = ("대상", "측정 항목", "값", "단위", "설명", "상태", "품질", "서버 경로", "원본 태그",
          "원본값", "수신 단위", "NodeId", "Namespace URI", "Endpoint", "수신 시각 (UTC)")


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


def append(sheet, i, values, editing=False):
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
        editable = editing and 4 <= col <= 7
        color = ("E0F2E9" if i % 2 else "EBF7F1") if editable else ("F0F4F6" if i % 2 else "FAFBFC")
        cell.fill = PatternFill("solid", fgColor=color)
        cell.alignment = Alignment(vertical="center", wrap_text=col == 1 or "\n" in str(value))
        if editable:
            cell.number_format = "@"
    sheet.row_dimensions[i].height = 34 if editing or any("\n" in str(v) for v in values) else 22


def finish(book, sheet, path):
    path = Path(path)
    if path.suffix.lower() != ".xlsx":
        raise ValueError("Excel 파일명을 .xlsx로 지정하세요.")
    sheet.auto_filter.ref = sheet.dimensions
    with TemporaryDirectory(dir=path.parent) as tmp:
        pending = Path(tmp) / "tags.xlsx"
        book.save(pending)
        os.replace(pending, path)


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
    book, sheet = create_sheet("태그 매핑", HEADERS, (51, 25, 15, 22, 23, 15, 28, 15, 32, 36, 44, 14), True)
    for col, text in zip("DEFG", (
        "예시  Stream 1, Tank 1. 대상과 측정 항목을 함께 입력하세요.",
        "예시  Pressure, Temperature, Level. 비워 둔 행은 기존 매핑을 유지합니다.",
        "수신 단위가 없으면 실제 단위를 기입하세요. 비워 두면 수신 단위를 씁니다.",
        "선택 사항. 예시  분리기 입구 압력")):
        sheet[col + "1"].comment = Comment(text, "USDA Translator")
    sheet.column_dimensions["L"].hidden = True
    for i, (key, sample) in enumerate(sorted(snapshot.tags.items()), 2):
        src = original(key, sample)
        rule = rules.get(key)
        fields = (rule.target, rule.quantity, rule.unit, rule.description) if rule and rule.matches(sample) else ("",) * 4
        append(sheet, i, (*src[:3], *fields, *src[3:]), True)
    finish(book, sheet, path)


def read_template(path, snapshot, rules):
    book = load_workbook(path, read_only=True, data_only=False, keep_links=False)
    entries, issues, seen, lines = {}, [], set(), {}
    try:
        if "태그 매핑" not in book.sheetnames:
            raise ValueError("‘Excel 양식 저장’으로 만든 파일을 선택하세요.")
        sheet = book["태그 매핑"]
        rows = sheet.iter_rows(max_col=len(HEADERS))
        if tuple(c.value for c in next(rows, ())) != HEADERS:
            raise ValueError("열 이름과 순서를 원래 양식대로 유지하세요.")
        for line, cells in enumerate(rows, 2):
            if any(c.data_type == "f" for c in cells):
                issues.append(f"{line}행  수식을 값으로 바꿔 주세요.")
                continue
            cols = tuple("" if c.value is None else str(c.value) for c in cells)
            fields = cols[3:7]
            if not any(v.strip() for v in fields):
                continue
            key = cols[10], cols[9], cols[8]
            sample = snapshot.tags.get(key)
            if key in seen:
                issues.append(f"{line}행  태그 주소가 중복됩니다. {key[2]}")
            elif sample is None:
                issues.append(f"{line}행  현재 USDA에 없는 주소입니다. {key[2]}")
            elif not original_matches(key, sample, cols[:3] + cols[7:]):
                issues.append(f"{line}행  원본 정보가 달라졌습니다. {key[2]}")
            else:
                try:
                    entries[key] = make_rule(sample, *fields)
                    lines[key] = line
                except ValueError as exc:
                    issues.append(f"{line}행  {exc}")
            seen.add(key)
    finally:
        book.close()
    assigned = {}
    for key, rule in (rules | entries).items():
        ref = f"{lines[key]}행" if key in lines else f"기존 매핑 {key[2]}"
        if rule.output in assigned:
            issues.append(f"{assigned[rule.output]} · {ref}  {rule.target} / {rule.quantity} 중복")
        else:
            assigned[rule.output] = ref
    if issues:
        raise TemplateErrors(issues)
    if not entries:
        raise ValueError("녹색 열에 대상과 측정 항목을 입력하세요.")
    validate(snapshot.source, rules | entries)
    return entries


def export_results(path, snapshot, rules, rows):
    book, sheet = create_sheet("변환 결과", RESULT, (20, 24, 16, 13, 28, 22, 17, 52, 23, 16, 13, 35, 37, 48, 32))
    for i, (key, m) in enumerate(rows.items(), 2):
        s = snapshot.tags[key]
        rule = rules.get(key)
        append(sheet, i, (m.target, m.quantity if m.target else "", m.value, m.unit, rule.description if rule else "",
                          m.status, s.quality, s.path_text, s.server_name or s.display_name, s.value,
                          s.unit, key[2], key[1], key[0], s.received_at))
    finish(book, sheet, path)
