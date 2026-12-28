"""Stable sample identities and scalar types shared by memory and USDA output."""
import hashlib
import json
import re


VALUE_TYPE_NAMES = {
    "Boolean": "Bool", "SByte": "Int", "Byte": "UChar", "Int16": "Int", "UInt16": "UInt",
    "Int32": "Int", "UInt32": "UInt", "Int64": "Int64", "UInt64": "UInt64",
    "Float": "Float", "Double": "Double", "String": "String",
}


def tag_name(row):
    identity = [row[k] for k in ("source", "namespace_uri", "identifier")]
    key = json.dumps(identity, ensure_ascii=False, separators=(",", ":")).encode()
    label = re.sub(r"[^A-Za-z0-9]+", "_", row["identifier"].partition("=")[2]).strip("_")[:48]
    return "T_" + label + "_" + hashlib.sha256(key).hexdigest()
