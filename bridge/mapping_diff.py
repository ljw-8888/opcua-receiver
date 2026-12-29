"""Compare output identities independently of the UI."""
from collections import Counter
from dataclasses import replace


def display_unit(rule):
    if rule.input_unit and rule.input_unit != rule.unit:
        return f"{rule.input_unit} → {rule.unit}"
    return rule.unit or ("단위 없음" if rule.unitless else "미확인")


def output_changes(before, after):
    """A rename is certain only when the original address is unchanged."""
    old, new = flattened(before), flattened(after)
    left, right = ({r.output: k for k, r in group.items()} for group in (old, new))
    rows = []
    for name, k in left.items():
        if name in right:
            other = right[name]
            if display_unit(old[k]) != display_unit(new[other]):
                rows.append(("단위 변경", old[k], new[other]))
            if k != other:
                rows.append(("원본 변경", old[k], new[other]))
        elif k in new and new[k].output not in left:
            rows.append(("명칭 변경", old[k], new[k]))
            if display_unit(old[k]) != display_unit(new[k]):
                rows.append(("단위 변경", old[k], new[k]))
        else:
            rows.append(("누락", old[k], None))
    for name, k in right.items():
        if name not in left and not (k in old and old[k].output not in right):
            rows.append(("추가", None, new[k]))
    order = ("명칭 변경", "단위 변경", "누락", "추가", "원본 변경")
    return sorted(rows, key=lambda row: (order.index(row[0]), (row[1] or row[2]).output))


def summary(rows):
    counts = Counter(kind for kind, *_ in rows)
    return "    ".join(f"{k} {n:,}개" for k, n in counts.items()) or "변경 없음"


def describe(rule):
    origin = getattr(rule, "origin", "")
    prefix = f"[{origin}] " if origin else ""
    targets = getattr(rule, "target_text", None)
    return f"{prefix}{targets or rule.target} / {rule.quantity}  [{display_unit(rule)}]" if rule else "—"


def by_output(rules):
    return {r.output: addr for (addr, _), r in flattened(rules).items()}


def flattened(rules):
    rows = {}
    for addr, rule in rules.items():
        if rule.excluded:
            continue
        extra = getattr(rule, "extra_targets", ())
        if extra:
            for target in (rule.target, *extra):
                rows[addr, target] = replace(rule, target=target, extra_targets=())
        else:
            rows[addr, ""] = rule
    return rows
