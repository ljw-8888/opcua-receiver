"""A bounded, shareable record of the desktop client's actual connection attempts."""

import asyncio
import os
import platform
import socket
import time
from collections import Counter, deque
from datetime import datetime
from importlib.metadata import version
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

from asyncua import Client


TIMEOUT = 15
TCP = "TCP 연결"
HELLO = "OPC UA 응답 (HEL/ACK)"
CHANNEL = "보안 채널 (OpenSecureChannel)"
SESSION = "세션 생성 (CreateSession)"
AUTH = "사용자 인증 (ActivateSession)"
NAMESPACE = "Namespace 조회"
ONLINE = "연결 유지"
SUBSCRIBE = "태그 구독"
SETUP = "보안 설정 확인"

CHECKS = {
    TCP: "서버 주소와 포트, 서버 실행 상태, 방화벽 허용 여부를 확인하세요.",
    HELLO: "TCP 연결은 됐습니다. 서버의 OPC UA 설정을 확인하세요.",
    CHANNEL: "서버의 보안 정책과 모드, 인증서 신뢰 설정을 확인하세요.",
    SESSION: "서버의 Endpoint URL, 인증서와 세션 제한을 확인하세요.",
    AUTH: "서버에서 허용한 인증 방식과 계정 권한을 확인하세요.",
    NAMESPACE: "서버의 NamespaceArray 읽기 권한과 응답 상태를 확인하세요.",
    ONLINE: "서버와 통신이 끊겼습니다. 같은 시각의 서버 로그를 확인하세요.",
    SUBSCRIBE: "태그 읽기 권한과 서버의 구독 한도를 확인하세요.",
    SETUP: "보안 정책, 인증서, 개인 키와 암호 설정을 확인하세요.",
}


def error_code(exc):
    # Exception messages may contain usernames, certificate paths or server-provided text.
    parts = [type(exc).__name__]
    if isinstance(getattr(exc, "code", None), int):
        parts.append(f"0x{exc.code:08X}")
    if getattr(exc, "winerror", None) is not None:
        parts.append(f"WinError {exc.winerror}")
    elif getattr(exc, "errno", None) is not None:
        parts.append(f"errno {exc.errno}")
    return " ".join(parts)


class ConnectionLog:
    def __init__(self, backup):
        self.backup = backup
        self.events = deque(maxlen=240)
        self.header = ""
        self.failure = ""
        self.stage = ""
        self.awaiting_sample = False
        self.attempt = 0
        self.timeout = TIMEOUT

    def begin(self, url, mode, auth):
        self.events.clear()
        self.attempt = 0
        self.failure = ""
        self.awaiting_sample = False
        self.stage = "입력 확인"
        self.started = time.monotonic()
        self.header = (
            f"OPC UA 수신기  |  {platform.system()} {platform.release()}  |  asyncua {version('asyncua')}\n"
            f"보안 정책 / 모드  {mode}    사용자 인증  {auth}    응답 대기  {self.timeout}초\n"
        )
        if url:
            endpoint = urlsplit(url)
            # Only validated URLs reach here. Never export credentials, paths or query strings.
            self.header += f"서버  {endpoint.scheme}://{endpoint.netloc}    경로  {'있음' if endpoint.path else '없음'}\n"
        self.record("연결 요청")

    def record(self, message):
        now = datetime.now().astimezone().isoformat(timespec="milliseconds")
        self.events.append(f"{now}  [{self.attempt}]  {message}")

    def text(self):
        return self.header + "\n" + "\n".join(self.events) + "\n"

    def save(self, path):
        path = Path(path)
        f = NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8-sig", delete=False)
        tmp = Path(f.name)
        try:
            with f:
                f.write(self.text())
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)

    def checkpoint(self):
        try:
            self.save(self.backup)
        except OSError:
            # A read-only profile must not prevent a connection or a manual export.
            pass

    def new_client(self, url):
        self.attempt += 1
        self.stage = SETUP
        self.started = time.monotonic()
        self.awaiting_sample = False
        self.record("연결 시도")
        return DiagnosticClient(url, self)

    def start(self, stage):
        self.stage = stage
        self.started = time.monotonic()
        self.record(f"{stage} 시작")

    def success(self, detail=""):
        elapsed = time.monotonic() - self.started
        self.record(f"{self.stage} 성공  {elapsed:.3f}초  {detail}".rstrip())

    def failed(self, exc):
        stage = self.stage
        reason = "실패"
        check = CHECKS.get(stage, "")
        if isinstance(exc, socket.gaierror):
            stage, check = "서버 이름 조회", "서버 이름과 DNS 설정을 확인하세요."
        elif isinstance(exc, TimeoutError):
            reason = "시간 초과"
        elif isinstance(exc, ConnectionRefusedError):
            reason = "거부"
        elif isinstance(exc, ConnectionResetError):
            reason = "중단"
        elif type(exc).__name__.startswith("BadCertificate"):
            check = "서버와 클라이언트의 인증서 유효 기간과 신뢰 설정을 확인하세요."
        self.failure = f"{stage} {reason} ({error_code(exc)}). {check}".strip()
        self.record(f"{self.failure}  경과 {time.monotonic() - self.started:.3f}초")
        self.checkpoint()

    def subscribing(self, count):
        self.awaiting_sample = bool(count)
        if count:
            self.start(SUBSCRIBE)
            self.record(f"구독 요청 {count}개")
        else:
            self.stage = ONLINE

    def subscribed(self, count, samples):
        if self.stage == SUBSCRIBE:
            errors = Counter(s["quality"] for s in samples.values() if not s.get("received_at"))
            details = ", ".join(f"{code} {n}개" for code, n in errors.items())
            self.record(f"구독 결과  승인 {count}개  {details}".rstrip())
            if not count:
                self.awaiting_sample = False
            self.stage = ONLINE
            self.started = time.monotonic()
            self.checkpoint()

    def first_sample(self, quality):
        self.awaiting_sample = False
        self.record(f"첫 데이터 수신  품질 {quality}")
        self.checkpoint()


class DiagnosticClient(Client):
    """Observe asyncua's normal handshake without opening a second connection."""

    def __init__(self, url, log):
        super().__init__(url, timeout=log.timeout, auto_reconnect=False)
        self.log = log

    async def __aenter__(self):
        try:
            return await super().__aenter__()
        except asyncio.CancelledError:
            self.disconnect_socket()
            raise

    async def connect_socket(self):
        self.log.start(TCP)
        await super().connect_socket()
        transport = getattr(self.uaclient.protocol, "transport", None)
        peer = transport.get_extra_info("peername") if transport else None
        self.log.success(f"상대 IP {peer[0]}" if peer else "")

    async def send_hello(self):
        self.log.start(HELLO)
        await super().send_hello()
        self.log.success()

    async def open_secure_channel(self, renew=False):
        if renew:
            return await super().open_secure_channel(renew=True)
        self.log.start(CHANNEL)
        await super().open_secure_channel()
        self.log.success()

    async def create_session(self):
        self.log.start(SESSION)
        result = await super().create_session()
        self.log.success()
        return result

    async def activate_session(self, username=None, password=None, certificate=None):
        self.log.start(AUTH)
        result = await super().activate_session(username, password, certificate)
        self.log.success()
        return result

    async def get_namespace_array(self):
        self.log.start(NAMESPACE)
        namespaces = await super().get_namespace_array()
        self.log.success(f"{len(namespaces)}개")
        self.log.stage = ONLINE
        self.log.started = time.monotonic()
        self.log.failure = ""
        self.log.checkpoint()
        return namespaces
