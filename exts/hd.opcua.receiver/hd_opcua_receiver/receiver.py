"""OPC UA client code adapted from ljw-8888/opcua-receiver,
opcua-test/telemetry.py at 4596945705cf92aa303c08f9f43bd0326b95000e.
"""

import asyncio
import base64
import contextlib
import copy
import json
import logging
import math
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from asyncua import Client, ua

if __package__:
    from .tag_catalog import BATCH, Catalog, address_key
else:
    from tag_catalog import BATCH, Catalog, address_key

ROOT = Path(__file__).resolve().parent.parent / "data"
NAMESPACE = "urn:hd:opcua:test:v1"
LEGACY_PREFIX = NAMESPACE.split(":")[1]
LOG = logging.getLogger(__name__)
SECURITY_MODES = ["None", "Basic256Sha256 / Sign", "Basic256Sha256 / SignAndEncrypt"]


def validate_endpoint(url):
    url = url.strip()
    parsed = urlsplit(url)
    if (parsed.scheme != 'opc.tcp' or not parsed.hostname or not parsed.port
            or parsed.username is not None or parsed.password is not None
            or parsed.query or parsed.fragment or any(c.isspace() for c in url)):
        raise ValueError('Use opc.tcp://host:port/path without credentials, query or fragment')
    return url


def parse_address(text, default_uri=''):
    text = text.strip()
    if not re.match(r'^(?:(?:ns=\d+|nsu=[^;]+);)?[isgb]=', text) or len(text) > 4096:
        raise ValueError('NodeId: i=123, s=Tag, ns=2;i=123, g=UUID or b=BASE64')
    try:
        node = ua.NodeId.from_string(text)
    except Exception as exc:
        raise ValueError('Invalid NodeId syntax') from exc
    if not 0 <= node.NamespaceIndex <= 65535:
        raise ValueError('Namespace index must be 0..65535')
    if node.NodeIdType == ua.NodeIdType.Numeric and not 0 <= node.Identifier <= 4294967295:
        raise ValueError('Numeric NodeId must be UInt32')
    uri = getattr(node, 'NamespaceUri', None) or (default_uri.strip() if not text.startswith('ns=') else '')
    return ua.NodeId(node.Identifier, node.NamespaceIndex, node.NodeIdType), uri


def validate_security(options):
    result = {name: str(options.get(name, '')).strip() for name in
              ['mode', 'certificate', 'private_key', 'server_certificate', 'application_uri', 'username']}
    result['mode'] = result['mode'] or 'None'
    result['password'] = options.get('password', '')
    result['key_password'] = options.get('key_password', '')
    if result['mode'] not in SECURITY_MODES:
        raise ValueError('Unsupported security policy / mode')
    if result['mode'] == 'None' and (result['username'] or result['password']):
        raise ValueError('Choose a secure policy before entering a username/password')
    if result['mode'] != 'None':
        for name in ['certificate', 'private_key', 'server_certificate']:
            if not result[name] or not Path(result[name]).is_file():
                raise ValueError(f'{name}: choose an existing certificate/key file on this VM')
        if not result['application_uri']:
            raise ValueError('Application URI must match the client certificate SAN URI')
    if result['password'] and not result['username']:
        raise ValueError('Username is required with a password')
    return result


async def secure_client(client, options):
    if options['mode'] == 'None':
        return
    from asyncua.crypto import security_policies, uacrypto
    from asyncua.crypto.validator import CertificateValidator, CertificateValidatorOptions
    from cryptography.hazmat.primitives import hashes
    trusted = await uacrypto.load_certificate(options['server_certificate'])
    validator = CertificateValidator(CertificateValidatorOptions.TIME_RANGE | CertificateValidatorOptions.URI)

    async def validate(cert, application):
        if cert.fingerprint(hashes.SHA256()) != trusted.fingerprint(hashes.SHA256()):
            raise ua.UaStatusCodeError(ua.StatusCodes.BadCertificateUntrusted)
        await validator.validate(cert, application)

    client.certificate_validator = validate
    client.application_uri = options['application_uri']
    await client.set_security(
        security_policies.SecurityPolicyBasic256Sha256, options['certificate'], options['private_key'],
        private_key_password=options['key_password'] or None,
        server_certificate=options['server_certificate'],
        mode=ua.MessageSecurityMode.SignAndEncrypt if options['mode'].endswith('SignAndEncrypt') else ua.MessageSecurityMode.Sign,
    )
    if options['username']:
        client.set_user(options['username'])
        client.set_password(options['password'])


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def interval(value, name):
    value = float(value)
    if not math.isfinite(value) or not 0.2 <= value <= 3600:
        raise ValueError(f"{name} must be 0.2..3600 seconds")
    return value


def _unit_text(value):
    if isinstance(value, ua.EUInformation):
        return value.DisplayName.Text or ""
    return str(value or "")


async def read_metadata(node):
    variant_type = await node.read_data_type_as_variant_type()
    # Keep the property address for batch verification during a subscription.
    prop = None
    with contextlib.suppress(ua.UaStatusCodeError):
        for candidate in await node.get_properties():
            if (await candidate.read_browse_name()).Name in ("EngineeringUnits", "Unit"):
                prop = candidate
                break
    if prop is not None:
        return variant_type.name, _unit_text(await prop.read_value()), prop
    return variant_type.name, "", None


class Receiver:
    publishing_ms = 250
    sampling_ms = 200
    queue_size = 10

    def __init__(self, on_session_lost=None, diagnostics=None, *, restore_selected_only=False):
        self._on_session_lost = on_session_lost
        self._restore_selected_only = restore_selected_only
        self.restoring = False
        self.diagnostics = diagnostics
        self.tags = []
        self.direct_keys = set()
        self.folders = []
        self.catalog = None
        self.namespaces = []
        self.selected = set()
        self.samples = {}
        self._previous_samples = {}
        self.state = "Disconnected"
        self.error = ""
        self.task = None
        self.client = None
        self.url = ''
        self.security = {}
        self._node_tags = {}
        self._unit_nodes = {}
        self._start_units = {}
        self._pending_units = {}
        self._unit_ready = asyncio.Event()
        self._heartbeat_node = None
        self._heartbeat_value = None
        self.heartbeat = ('', '')
        self.heartbeat_error = ''
        self.browse_note = ''
        self.subscription_count = 0
        self.notification_count = 0
        self.connections = 0
        self.heartbeat_at = None
        self.stale_seconds = 6.0
        self._revision = 0
        self._selection_changed = asyncio.Event()

    def connect(self, url, security=None):
        if self.task and not self.task.done():
            raise ValueError("Disconnect before changing the server")
        url = validate_endpoint(url)
        security = validate_security(security or {})
        if self.url != url:
            self.tags.clear()
            self.folders.clear()
            self.selected.clear()
        self.samples.clear()
        self._previous_samples.clear()
        self.url = url
        self.security = security
        self.connections = 0
        self.error = ""
        self.state = "Connecting"
        self.task = asyncio.create_task(self._run())

    def select(self, identifiers):
        known = {tag["identifier"] for tag in self.tags}
        identifiers = set(identifiers)
        if not identifiers <= known:
            raise ValueError("Unknown selection; browse the server first")
        self.selected = identifiers
        self._previous_samples = {k: v for k, v in self._previous_samples.items() if k in self.selected}
        self._revision += 1
        self._selection_changed.set()

    def samples_changed(self):
        """Hook for consumers that publish immediately after data or quality changes."""

    def set_heartbeat(self, text, namespace_uri='', seconds=6):
        if text.strip():
            parse_address(text, namespace_uri)
        self.stale_seconds = interval(seconds, 'Stale threshold')
        self.heartbeat = (text.strip(), namespace_uri.strip())
        self.heartbeat_at = None
        self._heartbeat_value = None
        self.heartbeat_error = ''
        self._revision += 1

    def _address(self, text, namespace_uri=''):
        node, uri = parse_address(text, namespace_uri)
        if uri:
            if uri not in self.namespaces:
                raise ValueError('Namespace URI is not in the server NamespaceArray: ' + uri)
            node = ua.NodeId(node.Identifier, self.namespaces.index(uri), node.NodeIdType)
        if node.NamespaceIndex >= len(self.namespaces):
            raise ValueError('Namespace index is not in the server NamespaceArray')
        uri = self.namespaces[node.NamespaceIndex]
        local = ua.NodeId(node.Identifier, 0, node.NodeIdType).to_string()
        return node, uri, local

    def _resolve_tag(self, tag):
        return self._address(tag['node_id'], tag['namespace_uri'])[0]

    async def add_node(self, text, namespace_uri=''):
        client = self.client
        if not client:
            raise ValueError("Connect to the server first")
        node_id, uri, local = self._address(text, namespace_uri)
        node = client.get_node(node_id)
        if await node.read_node_class() != ua.NodeClass.Variable:
            raise ValueError('Choose a Variable node, not an Object or Method')
        display = await node.read_display_name()
        browse_name = await node.read_browse_name()
        data_type, unit, prop = await read_metadata(node)
        if self.client is not client:
            raise ValueError("Server connection changed during tag lookup")
        key = address_key(uri, local)
        previous = next((t for t in self.tags if t['identifier'] == key), None)
        if not previous:
            previous = dict(identifier=key, namespace_uri=uri, node_id=local, asset='OPC UA',
                            metric=display.Text or browse_name.Name or local)
            self.tags.append(previous)
        self._set_metadata(previous, data_type, unit, prop)
        previous.update(server_display_name=display.Text or "",
                        browse_name=browse_name.Name or "", browse_uri=self.namespaces[browse_name.NamespaceIndex])
        self.direct_keys.add(key)
        return key

    async def metadata(self, keys):
        """Resolve optional type and unit only for the requested measurements."""
        client = self.client
        wanted = set(keys)
        pending = [tag for tag in self.tags if tag["identifier"] in wanted]
        failed = 0
        for start in range(0, len(pending), BATCH):
            batch = pending[start:start+BATCH]
            results = await asyncio.gather(*(self._subscription_node(client, t) for t in batch),
                                           return_exceptions=True)
            if self.client is not client:
                raise ValueError("Connection changed during metadata lookup")
            failed += sum(isinstance(result, Exception) for result in results)
        return failed

    async def browse(self, text='i=85', namespace_uri='', *, recursive=False, progress=None, metadata=True):
        client = self.client
        if not client:
            raise ValueError('Connect before browsing')
        node_id, _, _ = self._address(text, namespace_uri)
        start = node_id.to_string()
        if self.catalog is None or self.catalog.client is not client:
            self.catalog = Catalog(client, self.namespaces, self.tags)
        catalog = self.catalog
        await catalog.scan(start, recursive=recursive, progress=progress)
        if self.client is not client:
            raise ValueError("Connection changed during browse")
        self.folders = [dict(name=name, node_id=node) for node, name in catalog.groups.get(start, ())]
        keys = sorted(catalog.scope(start, recursive))
        failed = await self.metadata(keys) if metadata else 0
        self.browse_note = (f'{catalog.visited} nodes; {len(keys)} tags; '
                            f'{len(catalog.failures)} browse errors; {failed} metadata errors')
        return keys

    def _set_metadata(self, tag, kind, unit, prop):
        key = tag["identifier"]
        if tag.get("data_type") and (kind != tag["data_type"] or unit != tag.get("server_unit", "")):
            # A previous reading cannot be relabelled with the new unit.
            self.samples.pop(key, None)
            self._previous_samples.pop(key, None)
        tag.update(data_type=kind, unit=unit, server_unit=unit)
        if prop is None:
            self._unit_nodes.pop(key, None)
        else:
            self._unit_nodes[key] = prop

    async def _subscription_node(self, client, tag):
        node = client.get_node(self._resolve_tag(tag))
        kind, unit, prop = await read_metadata(node)
        if client is not self.client:
            raise ValueError("Connection changed during tag lookup")
        self._set_metadata(tag, kind, unit, prop)
        return node

    async def _verify_units(self, client):
        """Verify each batch before publishing. Also notice changes on quiet tags."""
        next_poll = time.monotonic() + 2
        limit = 64
        while True:
            try:
                await asyncio.wait_for(self._unit_ready.wait(), max(0, next_poll - time.monotonic()))
                await asyncio.sleep(0.02)
            except asyncio.TimeoutError:
                pass
            self._unit_ready.clear()
            pending, self._pending_units = self._pending_units, {}
            if time.monotonic() >= next_poll:
                next_poll = time.monotonic() + 2
                for tag in self._node_tags.values():
                    if tag["identifier"] in self._unit_nodes:
                        pending.setdefault(tag["identifier"], (tag, None))
            keys = list(pending)
            start = 0
            while start < len(keys):
                batch = keys[start:start + limit]
                props = [self._unit_nodes.get(k) for k in batch]
                try:
                    values = await client.read_attributes([p for p in props if p is not None])
                except ua.UaStatusCodeError as exc:
                    if exc.code == ua.StatusCodes.BadTooManyOperations and len(batch) > 1:
                        limit = max(1, len(batch) // 2)
                        continue
                    values = []
                results = iter(values)
                for key, prop in zip(batch, props):
                    unit = next(results, None) if prop is not None else None
                    if prop != self._unit_nodes.get(key) or key not in self.selected:
                        continue
                    tag, dv = pending[key]
                    if unit is None or not unit.StatusCode.is_good() or not unit.Value:
                        self.samples[key] = {"quality": "UnitUnavailable", "value": None}
                        self._previous_samples.pop(key, None)
                        self.samples_changed()
                        continue
                    self._set_metadata(tag, tag["data_type"], _unit_text(unit.Value.Value), prop)
                    if dv is not None:
                        self._accept_sample(tag, dv)
                start += len(batch)

    async def _subscribe(self, client, subscription):
        if subscription:
            await subscription.delete()
        self.subscription_count = 0
        self._pending_units.clear()
        self._node_tags = {}
        self._start_units.clear()
        self._heartbeat_node = None
        self.heartbeat_at = None
        self._heartbeat_value = None
        self.heartbeat_error = ''
        self.samples = {k: v for k, v in self.samples.items() if k in self.selected}
        by_id = {tag['identifier']: tag for tag in self.tags}
        nodes = {}
        keys = sorted(self.selected)
        for start in range(0, len(keys), 8):
            batch = keys[start:start + 8]
            results = await asyncio.gather(*(self._subscription_node(client, by_id[k]) for k in batch),
                                           return_exceptions=True)
            for key, node in zip(batch, results):
                if isinstance(node, ValueError):
                    self.samples[key] = {'value': None, 'quality': 'MissingNamespace'}
                elif isinstance(node, ua.UaStatusCodeError):
                    self.samples[key] = {'value': None, 'quality': ua.StatusCode(node.code).name}
                elif isinstance(node, BaseException):
                    raise node
                else:
                    address = node.nodeid.to_string()
                    self._node_tags[address] = by_id[key]
                    self._start_units[key] = by_id[key]["server_unit"]
                    nodes[address] = node
        if self.heartbeat[0]:
            try:
                node_id, uri, local = self._address(*self.heartbeat)
                self.heartbeat = (local, uri)
                self._heartbeat_node = node_id.to_string()
                nodes[self._heartbeat_node] = client.get_node(node_id)
            except ValueError as exc:
                self.heartbeat_error = str(exc)
        if not nodes:
            return None
        subscription = await client.create_subscription(self.publishing_ms, self)
        try:
            node_list = list(nodes.values())
            start, batch_size = 0, 64
            while start < len(node_list):
                batch = node_list[start:start + batch_size]
                try:
                    handles = await subscription.subscribe_data_change(
                        batch, queuesize=self.queue_size, sampling_interval=self.sampling_ms)
                except ua.UaStatusCodeError as exc:
                    if exc.code == ua.StatusCodes.BadTooManyOperations and len(batch) > 1:
                        batch_size = max(1, len(batch) // 2)
                        continue
                    if exc.code != ua.StatusCodes.BadTooManyMonitoredItems:
                        raise
                    handles = [ua.StatusCode(exc.code)] * len(batch)
                for node, handle in zip(batch, handles):
                    address = node.nodeid.to_string()
                    tag = self._node_tags.get(address)
                    if isinstance(handle, ua.StatusCode):
                        if tag:
                            # Creating the monitored item failed; no sample arrived.
                            self.samples[tag["identifier"]] = {"quality": handle.name, "status_code": handle.value}
                        if address == self._heartbeat_node:
                            self.heartbeat_error = handle.name
                        continue
                    if tag:
                        self.subscription_count += 1
                # Monitored items receive an initial DataChange as well as subsequent changes.
                start += len(batch)
            return subscription
        except BaseException:
            with contextlib.suppress(Exception):
                await subscription.delete()
            raise

    async def _run(self):
        retry = 1.0
        revisit = None
        try:
            while True:
                self.state = "Connecting" if not self.connections else "Reconnecting"
                try:
                    if self.diagnostics:
                        client = self.diagnostics.new_client(self.url)
                    else:
                        client = Client(self.url, timeout=4, auto_reconnect=False)
                    await secure_client(client, self.security)
                    async with client:
                        self.namespaces = await client.get_namespace_array()
                        self._unit_nodes.clear()
                        self._start_units.clear()
                        self.catalog = None
                        self.direct_keys.clear()
                        for tag in self.tags:
                            tag.update(unit="", server_unit="", data_type="", paths=[], paths_json="[]",
                                       path_text="", search_paths=[])
                        if revisit is not None:
                            # Rebuild paths before subscriptions or either UI can see the new session.
                            catalog = Catalog(client, self.namespaces, self.tags)
                            self.restoring = True
                            try:
                                await catalog.scan(recursive=True, revisit=revisit)
                            finally:
                                self.restoring = False
                            self.catalog = catalog
                        self.client = client
                        self.samples.clear()
                        self.heartbeat_at = None
                        self.connections += 1
                        self.state = "Connected"
                        self.error = ""
                        retry = 1.0
                        LOG.info("Connected to %s; %s namespaces", self.url, len(self.namespaces))
                        subscription = None
                        verifier = None
                        revision = -1
                        try:
                            while True:
                                if verifier and verifier.done():
                                    await verifier
                                if revision != self._revision:
                                    if verifier:
                                        verifier.cancel()
                                        await asyncio.gather(verifier, return_exceptions=True)
                                    self._selection_changed.clear()
                                    requested_revision = self._revision
                                    if self.diagnostics:
                                        self.diagnostics.subscribing(len(self.selected))
                                    subscription = await self._subscribe(client, subscription)
                                    verifier = asyncio.create_task(self._verify_units(client)) if subscription else None
                                    if self.diagnostics:
                                        self.diagnostics.subscribed(self.subscription_count, self.samples)
                                    revision = requested_revision
                                try:
                                    await asyncio.wait_for(self._selection_changed.wait(), .5)
                                except asyncio.TimeoutError:
                                    pass
                                await client.check_connection()
                        finally:
                            if verifier:
                                verifier.cancel()
                                await asyncio.gather(verifier, return_exceptions=True)
                            self._unit_nodes.clear()
                            self._pending_units.clear()
                            self.state = "Reconnecting"
                            self.client = None
                            if self.catalog:
                                revisit = self.catalog.browsed_groups(self.selected if self._restore_selected_only else None)
                            self.catalog = None
                            self.subscription_count = 0
                            self._previous_samples.update((k, v) for k, v in self.samples.items()
                                                          if k in self.selected and v.get("received_at"))
                            self.samples.clear()
                            if self._on_session_lost:
                                self._on_session_lost()
                            if subscription:
                                with contextlib.suppress(Exception):
                                    await subscription.delete()
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    if self.diagnostics:
                        self.diagnostics.failed(exc)
                    self.error = f"{type(exc).__name__}: {exc}"
                    self.state = "Reconnecting"
                    LOG.warning("Connection lost: %s", self.error)
                await asyncio.sleep(retry)
                retry = min(retry * 2, 10)
        finally:
            self.client = None
            self.catalog = None
            self.state = "Disconnected"
            self.subscription_count = 0

    def _accept_sample(self, tag, dv):
        self.notification_count += 1
        identifier = tag["identifier"]
        if identifier not in self.selected:
            return
        raw = dv.Value.Value if dv.Value else None
        self.samples[identifier] = {
            "unit": tag.get("server_unit") or tag["unit"],
            "data_type": tag["data_type"],
            "value_type": dv.Value.VariantType.name if dv.Value else "",
            "dimensions": dv.Value.Dimensions if dv.Value else None,
            "value": raw if dv.StatusCode.is_good() else None,
            "raw_value": raw,
            "quality": dv.StatusCode.name,
            "status_code": dv.StatusCode.value,
            "source_timestamp": dv.SourceTimestamp.isoformat() if dv.SourceTimestamp else "",
            "server_timestamp": dv.ServerTimestamp.isoformat() if dv.ServerTimestamp else "",
            "received_at": utc_now(),
        }
        if self.diagnostics and self.diagnostics.awaiting_sample:
            self.diagnostics.first_sample(dv.StatusCode.name)
        self.samples_changed()

    def _accept_node(self, address, dv):
        if address == self._heartbeat_node:
            raw = dv.Value.Value if dv.Value else None
            if dv.StatusCode.is_good():
                if self.heartbeat_at is None or raw != self._heartbeat_value:
                    self.heartbeat_at = time.monotonic()
                self._heartbeat_value = copy.deepcopy(raw)
                self.heartbeat_error = ''
            else:
                self.heartbeat_error = dv.StatusCode.name
        tag = self._node_tags.get(address)
        if tag and tag["identifier"] in self._unit_nodes:
            self._pending_units[tag["identifier"]] = (tag, dv)
            self._unit_ready.set()
        elif tag:
            self._accept_sample(tag, dv)

    def datachange_notification(self, node, value, data):
        if self.client and node.session is self.client.uaclient.session:
            self._accept_node(node.nodeid.to_string(), data.monitored_item.Value)

    def status_change_notification(self, status):
        LOG.warning("Subscription status: %s", status)
        code = getattr(status, 'Status', status)
        if isinstance(code, ua.StatusCode) and not code.is_good():
            self._revision += 1

    @property
    def freshness(self):
        if self.state != "Connected":
            return "Unknown"
        if not self.heartbeat[0]:
            return 'Not monitored'
        if self.heartbeat_error:
            return 'Heartbeat unavailable'
        if self.heartbeat_at is None:
            return 'Waiting for heartbeat'
        return "Stale" if time.monotonic() - self.heartbeat_at > self.stale_seconds else "Fresh"

    def snapshot(self, *, for_excel=False):
        stamp = utc_now()
        by_id = {tag["identifier"]: tag for tag in self.tags}
        rows = []
        for identifier in sorted(self.selected):
            tag = by_id[identifier]
            sample = self.samples.get(identifier, {})
            connection = self.state
            if for_excel and not sample.get("received_at") and identifier in self._previous_samples:
                # A connected transport alone does not make the previous sample live.
                sample = self._previous_samples[identifier]
                if connection == "Connected":
                    connection = "Reconnecting"
            rows.append({
                "saved_at": stamp, "source": self.url, "asset": tag["asset"],
                "metric": tag["metric"], "unit": sample.get("unit", tag["unit"]), "identifier": tag['node_id'],
                "namespace_uri": tag['namespace_uri'], 'data_type': sample.get("data_type", tag['data_type']),
                "browse_paths": tag.get("paths_json", "[]"), "path_text": tag.get("path_text", ""),
                "browse_name": tag.get("browse_name", ""), "browse_uri": tag.get("browse_uri", ""),
                "server_display_name": tag.get("server_display_name", tag["metric"]),
                "server_unit": tag.get("server_unit", tag["unit"]),
                "unit_changed": identifier in self._start_units and self._start_units[identifier] != tag.get("server_unit", ""),
                "value_type": sample.get("value_type", ""), "dimensions": sample.get("dimensions"),
                "value": sample.get("value"), "raw_value": sample.get("raw_value"),
                "quality": sample.get("quality", "Missing"), "status_code": sample.get("status_code"),
                "source_timestamp": sample.get("source_timestamp", ""),
                "server_timestamp": sample.get("server_timestamp", ""),
                "received_at": sample.get("received_at", ""),
                "connection": connection, "freshness": self.freshness,
            })
        return rows

    async def disconnect(self):
        if self.task and not self.task.done():
            self.task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.task


def excel_value(value):
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return str(value) if abs(value) > 2**53 - 1 else value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, datetime):
        value = value.isoformat()
    elif isinstance(value, bytes):
        value = 'base64:' + base64.b64encode(value).decode('ascii')
    elif isinstance(value, (dict, list, tuple)):
        value = json.dumps(value, ensure_ascii=False, default=str)
    else:
        value = str(value)
    value = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', lambda m: f'\\u{ord(m[0]):04x}', value)
    if len(value) > 32767:
        raise ValueError('Value exceeds the Excel 32,767 character cell limit')
    return value


def load_tags():
    tags = json.loads((ROOT / "data.json").read_text(encoding="utf-8"))["tags"]
    identifiers = [tag["identifier"] for tag in tags]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("Duplicate data identifiers")
    for tag in tags:
        if not math.isfinite(tag["baseline"]):
            raise ValueError("Non-finite baseline")
    return tags
