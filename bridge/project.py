"""Portable settings. Never restore credentials, certificate paths or output destinations."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from hd_usda_translator.mapping import save_rules, read_rules
from tag_files import save_selection, load_selection
from receiver import validate_endpoint, SECURITY_MODES

FORMAT = "opcua.data-bridge/1"


@dataclass
class Project:
    endpoint: str
    mode: str
    auth: str
    selection: dict
    rules: dict


def save_project(path, endpoint, mode, auth, tags, overrides, rules):
    path = Path(path)
    if path.suffix.lower() != ".json":
        raise ValueError("프로젝트 파일의 확장자는 .json입니다.")
    if path.exists():
        load_project(path)  # Never overwrite a mapping or a receiver selection.
    if not tags:
        raise ValueError("먼저 수신할 태그를 선택하세요.")
    with TemporaryDirectory(dir=path.parent) as tmp:
        selection, mapping = Path(tmp) / "tags.json", Path(tmp) / "rules.json"
        save_selection(selection, endpoint, tags, overrides)
        original = {(endpoint, tag["namespace_uri"], tag["node_id"]): dict(
            browse_name=tag.get("browse_name", ""), display_name=tag.get("server_display_name", ""),
            data_type=tag.get("data_type", ""), server_unit=tag.get("server_unit", ""),
            paths=[[part["display_name"] or part["browse_name"] or part["identifier"]
                    for part in path] for path in tag.get("paths", ())]) for tag in tags}
        save_rules(mapping, endpoint, rules, originals=original)
        data = dict(format=FORMAT, endpoint=endpoint, mode=mode, auth=auth,
                    selection=json.loads(selection.read_text("utf-8")),
                    mapping=json.loads(mapping.read_text("utf-8")))
        pending = Path(tmp) / "project.json"
        pending.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        load_project(pending)
        os.replace(pending, path)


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
            selected = load_selection(selection, endpoint)
            source, rules = read_rules(mapping)
        if not selected or source != endpoint:
            raise ValueError("서버 주소와 태그 목록, 매핑 설정을 확인하세요.")
        return Project(endpoint, data["mode"], data["auth"], data["selection"], rules)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("프로젝트 설정을 읽을 수 없습니다.") from exc
