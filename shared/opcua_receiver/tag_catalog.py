"""Session-local browse graph. Stable tag keys and exported paths never use namespace indexes."""
import asyncio
import json
import re
from collections import deque

from asyncua import ua

if __package__:
    from .display_format import search_words
else:
    from display_format import search_words

ROOT_NODE = "i=85"
BATCH = 8


def address_key(uri, local_id):
    return json.dumps([uri, local_id], ensure_ascii=False)


def identity(info):
    return info["namespace_uri"], info["identifier"]


def contains_word(text, word):
    # An equipment number must not match a longer ID, a decimal or a version like v1.
    if word.isdecimal():
        return bool(re.search(r"(?<![a-z0-9.-])" + word + r"(?![a-z0-9.-])", text))
    return word in text


def matches(tag, query, alias="", parent=None):
    common = " ".join((alias, tag["metric"], tag["node_id"],
                       tag.get("browse_name", ""))).casefold()
    words = [word for word in search_words(query) if not contains_word(common, word)
             and (word.isdecimal() or word not in tag["namespace_uri"].casefold())]
    return not words or any(
        (parent is None or parent in path[:-1]) and all(contains_word(text, word) for word in words)
        for path, text in zip(tag.get("paths", ()), tag.get("search_paths", ())))


def path_label(tag, parent=None, query=""):
    paths = tag.get("paths") or []
    if not paths:
        return ""
    choices = [i for i, path in enumerate(paths) if parent is None or parent in path[:-1]]
    index = choices[0] if choices else 0
    if query and len(choices) > 1:
        words = search_words(query)
        index = max(choices, key=lambda i: sum(contains_word(tag["search_paths"][i], w) for w in words))
    label = " › ".join(map(_name, paths[index][1:-1])) or "Objects"
    return label + (f" (+{len(paths)-1})" if len(paths) > 1 else "")


def _node_info(ref, namespaces):
    node = ref.NodeId
    index = node.NamespaceIndex
    if getattr(node, "NamespaceUri", None):
        index = namespaces.index(node.NamespaceUri)
    address = ua.NodeId(node.Identifier, index, node.NodeIdType).to_string()
    local = ua.NodeId(node.Identifier, 0, node.NodeIdType).to_string()
    browse = ref.BrowseName
    return address, dict(namespace_uri=namespaces[index], identifier=local,
                         display_name=ref.DisplayName.Text or "", browse_name=browse.Name or "",
                         browse_uri=namespaces[browse.NamespaceIndex], kind=ref.NodeClass.name)


def _name(info):
    return info["display_name"] or info["browse_name"] or info["identifier"]


def _set_paths(tag, paths):
    # A slash inside a string NodeId or BrowseName is not a hierarchy separator.
    tag["paths"] = paths
    tag["paths_json"] = json.dumps(paths, ensure_ascii=False, separators=(",", ":"))
    tag["path_text"] = "\n".join(" › ".join(map(_name, path)) for path in paths)
    tag["search_paths"] = [" ".join(" ".join((p["display_name"], p["browse_name"], p["identifier"]))
                                   for p in path).casefold() for path in paths]


class Catalog:
    def __init__(self, client, namespaces, tags):
        self.client = client
        self.namespaces = tuple(namespaces)
        self.tags = tags
        self.children = {}
        self.info = {ROOT_NODE: dict(namespace_uri=namespaces[0], identifier=ROOT_NODE,
                                     display_name="Objects", browse_name="Objects",
                                     browse_uri=namespaces[0], kind="Object")}
        self.variables = {}
        self.by_key = {}
        self.groups = {}
        self.members = {}
        self.keys = set()
        self.failures = {}
        self.truncated = False
        self.cancelled = False
        self.visited = 0

    def _store(self, parent, refs, known):
        children = {}
        self.failures.pop(parent, None)
        for ref in refs:
            if ref.NodeClass not in (ua.NodeClass.Object, ua.NodeClass.Variable):
                continue
            if getattr(ref.NodeId, "ServerIndex", 0):
                self.failures[parent] = "Remote reference"
                continue
            # The unit belongs to the measurement, not to the list of readings.
            if (parent in self.variables and ref.ReferenceTypeId == ua.NodeId(ua.ObjectIds.HasProperty)
                    and ref.BrowseName.Name in ("Unit", "EngineeringUnits")):
                continue
            try:
                address, info = _node_info(ref, self.namespaces)
            except (ValueError, IndexError):
                self.failures[parent] = "Unknown namespace"
                continue
            if address == ROOT_NODE or address == parent:
                continue
            children[address] = None
            self.info[address] = info
            if ref.NodeClass == ua.NodeClass.Variable:
                uri, local = info["namespace_uri"], info["identifier"]
                key = address_key(uri, local)
                self.variables[address] = key
                if key not in known:
                    known[key] = dict(identifier=key, namespace_uri=uri, node_id=local,
                                      asset="OPC UA", unit="", data_type="")
                    self.tags.append(known[key])
                known[key].update(metric=_name(info), server_display_name=info["display_name"],
                                  browse_name=info["browse_name"], browse_uri=info["browse_uri"])
        self.children[parent] = tuple(children)

    def _index(self, known):
        # Browse each node once on the wire, then follow every simple route locally.
        # Bound pathological graphs with exponentially many routes.
        paths = {}
        self.groups.clear()
        self.members.clear()
        self.truncated = False
        stack = [(ROOT_NODE, ())]
        remaining = max(50000, 8 * len(self.info))
        while stack:
            node, ancestors = stack.pop()
            if node in ancestors:
                continue
            remaining -= 1
            if remaining < 0:
                self.truncated = True
                break
            route = (*ancestors, node)
            children = self.children.get(node, ())
            if node in self.variables:
                key = self.variables[node]
                paths.setdefault(key, []).append([self.info[a] for a in route])
            if node not in self.groups:
                self.groups[node] = [(a, _name(self.info[a])) for a in children
                                     if a not in self.variables or self.children.get(a)]
                self.members[node] = {self.variables[a] for a in children if a in self.variables}
            stack.extend((a, route) for a in reversed(children))
        for key in self.keys | paths.keys():
            if key in known:
                routes = paths.get(key, [])
                if known[key].get("paths") != routes:
                    _set_paths(known[key], routes)
        self.keys = set(paths)

    def scope(self, node, recursive=False):
        if not recursive:
            return self.members.get(node, set()) & self.keys
        # A back edge must not bring unrelated siblings into the selected subtree.
        info = self.info.get(node)
        return {key for key in self.keys if any(info in path[:-1] for path in self.by_key[key]["paths"])}

    def browsed_groups(self, selection=None):
        """Remember only expanded groups, never session-local namespace indexes."""
        if selection:
            return {identity(part) for tag in self.tags if tag["identifier"] in selection
                    for path in tag.get("paths", ()) for part in path[:-1]}
        return {identity(self.info[node]) for node, children in self.children.items()
                if node not in self.variables or children}

    async def scan(self, start=ROOT_NODE, *, recursive=False, progress=None, revisit=None):
        if start not in self.info:
            raise ValueError("Select a server group first")
        self.by_key = known = {t["identifier"]: t for t in self.tags}
        pending_keys = set()
        queue = deque([start])
        seen = {start}
        self.cancelled = False
        self.visited = 0
        try:
            while queue:
                batch = [queue.popleft() for _ in range(min(BATCH, len(queue)))]
                results = await asyncio.gather(*(self.client.get_node(n).get_children_descriptions()
                                                 for n in batch), return_exceptions=True)
                for parent, refs in zip(batch, results):
                    self.visited += 1
                    if isinstance(refs, Exception):
                        self.failures[parent] = type(refs).__name__
                        self.children.pop(parent, None)
                        continue
                    if isinstance(refs, BaseException):
                        raise refs
                    self._store(parent, refs, known)
                    pending_keys.update(self.variables[a] for a in self.children[parent] if a in self.variables)
                    if recursive:
                        for child in self.children[parent]:
                            if child not in seen and (revisit is None or identity(self.info[child]) in revisit):
                                queue.append(child)
                                seen.add(child)
                if progress:
                    progress(self.visited, len(pending_keys))
                await asyncio.sleep(0)
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        finally:
            self._index(known)
