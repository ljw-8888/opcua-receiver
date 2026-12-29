"""Check source identity and summarize selected mapping changes."""
from collections import Counter

from .core import source_rules as mapping
from .core.mapping_diff import by_output, describe, output_changes, summary
from .core.tag_catalog import address_key


def rule_usage(rules, selection):
    active = sum(address_key(uri, node) in selection for _, uri, node in rules)
    return f"매핑 규칙 {len(rules)}개    사용 중 {active}개    미사용 {len(rules)-active}개"


def mapping_report(source, rules, frame):
    """Compare saved rules independently of subscription scope. Never rebind a live rule."""
    dest = frame.snapshot.source
    before = {(dest, uri, node): rule for (_, uri, node), rule in rules.items()}
    current = frame.rules
    changes = output_changes(before, current)
    left, right = by_output(before), by_output(current)
    lines = []
    if source != dest:
        lines.extend((f"파일    {source}", f"연결    {dest}", "주소가 다른 서버는 연결 후 태그 정보를 확인하세요."))
    for kind, old, new in changes:
        lines.append(f"{kind}     {describe(old)}   >   {describe(new)}")
        if kind == "원본 변경":
            a, b = left[old.output], right[new.output]
            for field, previous, now in zip(("Namespace URI", "NodeId"), a[1:], b[1:]):
                if previous != now:
                    lines.append(f"    {field}    {previous}   >   {now}")
    for k in sorted(before.keys() & current.keys()):
        if before[k].signature != current[k].signature:
            changes.append(("원본 정보 변경", before[k], current[k]))
            lines.append(f"원본 정보 변경    {k[1]}    {k[2]}    경로·태그명·자료형·단위를 확인하세요.")
    unused = {k: r for k, r in current.items() if k not in frame.snapshot.tags}
    note = summary(changes) if changes else "매핑 변경 없음"
    if source != dest:
        note = "서버 주소 다름    ·    " + note
    if unused:
        count = sum(1 for r in unused.values() for _ in mapping.outputs(r))
        note += f"    ·    미사용 규칙 {len(unused)}개 (출력 {count}개)"
        lines.extend(f"미사용    {node}    {describe(rule)}" for (_, _, node), rule in sorted(unused.items()))
    return note, lines


def match_import(source, rules, snapshot):
    """Rebind only the endpoint, never a URI, identifier or server signature."""
    mapping.validate(source, rules)
    cross_server = source != snapshot.source
    entries = {}
    missing = changed = 0
    for (_, uri, node), rule in rules.items():
        key = snapshot.source, uri, node
        sample = snapshot.tags.get(key)
        if sample is None:
            missing += 1
        elif (cross_server and (not sample.paths or not sample.data_type or
                                rule.signature != mapping.base.signature(sample))) or not rule.matches(sample):
            changed += 1
        else:
            entries[key] = rule
    return entries, missing, changed


def change_kind(prior, key, rule):
    if key not in prior:
        return "신규"
    return "동일" if prior[key] == rule else "변경"


def import_summary(kinds, selected):
    counts = Counter(kinds[k] for k in selected)
    return (f"전체 {len(kinds):,}개 중 선택 {len(selected):,}개      "
            f"신규 {counts['신규']:,}    변경 {counts['변경']:,}    동일 {counts['동일']:,}")
