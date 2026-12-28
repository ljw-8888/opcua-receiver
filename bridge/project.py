"""Portable settings. Never restore credentials, certificate paths or output destinations."""
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

if __package__ == "hd_opcua_bridge.core":
    from .mapping import save_rules, read_rules
    from .tag_files import selection_data, load_selection
    from .receiver import address_key, validate_endpoint, SECURITY_MODES
else:
    from hd_usda_translator.mapping import save_rules, read_rules
    from tag_files import selection_data, load_selection
    from receiver import address_key, validate_endpoint, SECURITY_MODES

FORMAT = "opcua.data-bridge/1"


@dataclass
class Project:
    endpoint: str
    mode: str
    auth: str
    selection: dict
    rules: dict
    originals: dict = field(default_factory=dict)

    def choices(self):
        return {address_key(t["namespace_uri"], t["node_id"]): (t["alias"], t["unit_override"])
                for t in self.selection["tags"]}


def capture_project(endpoint, mode, auth, tags, overrides, rules):
    selection = selection_data(endpoint, tags, overrides)
    for row in selection["tags"]:
        # A user can disconnect or close immediately after browsing, before the
        # first subscription supplies type/unit. An unknown type is not a change.
        if not row["data_type"] and not row["server_unit"]:
            row["metadata_pending"] = True
    original = {(endpoint, tag["namespace_uri"], tag["node_id"]): dict(
        browse_name=tag.get("browse_name", ""), display_name=tag.get("server_display_name", ""),
        data_type=tag.get("data_type", ""), server_unit=tag.get("server_unit", ""),
        paths=[[part["display_name"] or part["browse_name"] or part["identifier"]
                for part in path] for path in tag.get("paths", ())]) for tag in tags}
    return Project(endpoint, mode, auth, selection, rules.copy(), original)


def write_project(path, project):
    path = Path(path)
    if path.suffix.lower() != ".json":
        raise ValueError("프로젝트 파일의 확장자는 .json입니다.")
    if path.exists():
        load_project(path)  # Never overwrite a mapping or a receiver selection.
    with TemporaryDirectory(dir=path.parent) as tmp:
        mapping = Path(tmp) / "rules.json"
        save_rules(mapping, project.endpoint, project.rules, originals=project.originals)
        data = dict(format=FORMAT, endpoint=project.endpoint, mode=project.mode, auth=project.auth,
                    selection=project.selection,
                    mapping=json.loads(mapping.read_text("utf-8")))
        pending = Path(tmp) / "project.json"
        pending.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        load_project(pending)
        os.replace(pending, path)


def save_project(path, endpoint, mode, auth, tags, overrides, rules):
    write_project(path, capture_project(endpoint, mode, auth, tags, overrides, rules))


def load_project(path):
    path = Path(path)
    if path.stat().st_size > 64 * 1024 * 1024:
        raise ValueError("프로젝트 파일 크기가 64 MB를 넘습니다.")
    data = json.loads(path.read_text("utf-8-sig"))
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ValueError("OPC UA Data Bridge에서 저장한 프로젝트 JSON 파일을 선택하세요.")
    try:
        endpoint = validate_endpoint(data["endpoint"])
        if data["mode"] not in SECURITY_MODES or data["auth"] not in ("Anonymous", "Username / Password"):
            raise ValueError("지원하지 않는 보안 설정입니다.")
        with TemporaryDirectory() as tmp:
            selection, mapping = Path(tmp) / "tags.json", Path(tmp) / "rules.json"
            selection.write_text(json.dumps(data["selection"], ensure_ascii=False), encoding="utf-8")
            mapping.write_text(json.dumps(data["mapping"], ensure_ascii=False), encoding="utf-8")
            load_selection(selection, endpoint)
            source, rules = read_rules(mapping)
        if source != endpoint:
            raise ValueError("서버 주소와 태그 목록, 매핑 설정을 확인하세요.")
        originals = {(endpoint, r["namespace_uri"], r["identifier"]): r["original"]
                     for r in data["mapping"]["rules"] if isinstance(r.get("original"), dict)}
        return Project(endpoint, data["mode"], data["auth"], data["selection"], rules, originals)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("프로젝트 설정을 읽을 수 없습니다.") from exc
