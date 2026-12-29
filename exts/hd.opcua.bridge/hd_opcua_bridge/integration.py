"""Check source identity and summarize selected mapping changes."""
from collections import Counter

from .core import source_rules as mapping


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
