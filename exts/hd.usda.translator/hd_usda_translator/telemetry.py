"""Read the standalone OPC UA receiver layer. Requires only OpenUSD."""
import json
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path

FORMAT = "hd.opcua.receiver/telemetry/1"


def _attr(prim, name):
    attr = prim.attributes.get("opcua:" + name)
    return attr.default if attr else None


@dataclass(frozen=True)
class Segment:
    namespace_uri: str
    identifier: str
    browse_name: str
    browse_uri: str
    display_name: str
    kind: str

    @property
    def name(self):
        return self.display_name or self.browse_name or self.identifier


def _paths(text, key):
    if not text:
        return ()
    paths = json.loads(text)
    if not isinstance(paths, list):
        raise ValueError("Invalid browse paths")
    result = []
    for path in paths:
        if not isinstance(path, list) or not path:
            raise ValueError("Invalid browse path")
        segments = []
        for node in path:
            if not isinstance(node, dict) or not all(isinstance(node.get(k), str) for k in Segment.__annotations__):
                raise ValueError("Invalid browse path segment")
            segments.append(Segment(**{k: node[k] for k in Segment.__annotations__}))
        leaf = segments[-1]
        if (leaf.namespace_uri, leaf.identifier) != key:
            raise ValueError("Browse path does not end at the stored tag")
        result.append(tuple(segments))
    return tuple(result)


@dataclass(frozen=True)
class Sample:
    value: object
    unit: str
    quality: str
    state: str
    received_at: str
    encoding: str
    display_name: str
    data_type: str
    value_type: str
    source_timestamp: str
    prim_path: str = ""
    paths: tuple = ()
    browse_name: str = ""
    server_name: str = ""
    server_unit: str = ""
    browse_uri: str = ""
    unit_changed: bool = False

    @property
    def path_text(self):
        return "\n".join(" › ".join(n.name for n in p) for p in self.paths)


@dataclass(frozen=True)
class Snapshot:
    source: str
    connection: str
    publishing: bool
    published_at: datetime
    tags: dict
    period_seconds: float = 0


def read_snapshot(path):
    """Read one complete publication independently of any open scene or layer cache."""
    # Live Bridge uses the same Sample and Snapshot without loading OpenUSD.
    from pxr import Sdf

    layer = Sdf.Layer.OpenAsAnonymous(str(path))
    snapshot = parse_layer(layer)
    if snapshot.publishing:
        try:
            with Path(str(path) + ".opcua-stop").open("rb") as marker:
                stamp = snapshot.published_at.isoformat(timespec="milliseconds")
                if marker.read(128) == (FORMAT + " " + stamp).encode("ascii"):
                    return replace(snapshot, publishing=False)
        except FileNotFoundError:
            pass
    return snapshot


def parse_layer(layer):
    """Index the tags from one receiver layer by endpoint, namespace URI and identifier."""
    if not layer or layer.customLayerData.get("opcuaFormat") != FORMAT:
        raise ValueError("Select a telemetry USDA written by the OPC UA receiver.")
    root = layer.GetPrimAtPath("/Telemetry")
    group = layer.GetPrimAtPath("/Telemetry/Tags")
    if not root or not group:
        raise ValueError("Missing /Telemetry or /Telemetry/Tags.")
    source = _attr(root, "source")
    published = datetime.fromisoformat(_attr(root, "publishedAt") or "")
    connection = _attr(root, "connection")
    publishing = _attr(root, "publishing")
    if not source or published.tzinfo is None or not connection or not isinstance(publishing, bool):
        raise ValueError("Incomplete telemetry header.")
    tags = {}
    for tag in group.nameChildren:
        uri, identifier = _attr(tag, "namespaceUri"), _attr(tag, "identifier")
        key = (source, uri, identifier)
        if not uri or not identifier or key in tags:
            raise ValueError("Missing or duplicate tag identity.")
        tags[key] = Sample(_attr(tag, "value"), _attr(tag, "unit") or "",
                           _attr(tag, "quality") or "", _attr(tag, "sampleState") or "",
                           _attr(tag, "receivedAt") or "", _attr(tag, "encoding") or "",
                           _attr(tag, "displayName") or "", _attr(tag, "dataType") or "",
                           _attr(tag, "valueType") or "", _attr(tag, "sourceTimestamp") or "",
                           str(tag.path), _paths(_attr(tag, "browsePaths"), (uri, identifier)),
                           _attr(tag, "browseName") or "", _attr(tag, "serverDisplayName") or "",
                           _attr(tag, "serverUnit") or "", _attr(tag, "browseNamespaceUri") or "",
                           _attr(tag, "unitChanged") is True)
    period = _attr(root, "periodSeconds")
    if period is not None and (type(period) not in (float, int) or not 0.2 <= period <= 3600):
        raise ValueError("Invalid telemetry period.")
    return Snapshot(source, connection, publishing, published, tags, period or 0)


def publication_status(snapshot, timeout):
    """Report whether this file still has a connected publisher within timeout seconds."""
    if not snapshot.publishing:
        return "Stopped"
    if snapshot.connection != "Connected":
        return snapshot.connection
    age = (datetime.now(timezone.utc) - snapshot.published_at).total_seconds()
    if age < -timeout:
        return "Clock skew"
    return "No update" if age > max(timeout, 2 * snapshot.period_seconds) else "Live"


class SnapshotFile:
    """Keep the last complete read while this file version remains on disk."""
    def __init__(self, path):
        self.path = Path(path)
        self.version = None
        self.snapshot = None

    def read(self):
        st = self.path.stat()
        version = st.st_dev, st.st_ino, st.st_mtime_ns, st.st_size
        try:
            marker = Path(str(self.path) + ".opcua-stop").stat()
            version += (marker.st_ino, marker.st_mtime_ns, marker.st_size)
        except FileNotFoundError:
            pass
        if version != self.version:
            snapshot = read_snapshot(self.path)
            if self.snapshot and self.snapshot.source != snapshot.source:
                raise ValueError("Endpoint changed. Select the file again to accept the new source.")
            self.snapshot = snapshot
            self.version = version
        return self.snapshot
