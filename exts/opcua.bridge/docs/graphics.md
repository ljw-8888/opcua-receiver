# 그래픽 확장에서 Bridge 측정값 사용하기

Bridge에서 압력 태그를 매핑하면 **변환 결과**에 값이 보인다. 같은 Kit 앱에서 설비 화면까지 갱신하려면 그래픽 확장에 [연결·해제 동작](#연결과-해제)과 [측정값을 읽는 작업](#매핑-후-자동-반영)을 한 번 등록한다.

| 작업 위치 | Stream 1의 실측 압력을 표시하는 예 |
|---|---|
| Bridge의 **태그 매핑** | 원본 태그 `PT101`에 출처 `HYCONIS`, 대상 `Stream 1`, 항목 `Pressure`를 지정한다. |
| 그래픽 확장 | 이 세 이름으로 행을 찾는다. 상태와 단위를 확인한 뒤 `m.value`를 기존 압력 표시에 반영한다. |

사용자가 **매핑 적용**을 누르면 다음 조회부터 값이 들어온다. 이때 파일을 저장하거나 연동 버튼을 따로 누를 필요는 없다.

Kit 확장 ID는 `opcua.bridge`, Python 모듈은 `opcua_bridge`다. 이미 수신 중이라면 같은 Kit 앱에서 아래 두 줄로 전체 측정값을 읽는다.

```python
from opcua_bridge import get_latest_measurements

rows = get_latest_measurements()
```

## 연결과 해제

Bridge와 그래픽 확장을 같은 Kit 앱에서 실행한다. 그래픽 확장의 `config/extension.toml`에 있는 `[dependencies]` 아래에 다음 한 줄을 추가한다.

```toml
"opcua.bridge" = {}
```

기존 앱의 **OPC UA 연결** 버튼 옆에 **연결 해제** 버튼을 둔다. 두 버튼 근처나 앱의 상태 영역에 [연동 상태](#상태-판단)를 표시한다. 사용자가 Bridge 설정 창을 닫은 뒤에도 상태를 확인할 수 있어야 한다.

**OPC UA 연결**에는 `connect_opcua`, **연결 해제**에는 `disconnect_opcua`를 연결한다. 두 함수 모두 버튼을 누를 때 Kit 메인 스레드에서 실행한다.

```python
import opcua_bridge as bridge

def connect_opcua():
    bridge.show_settings()

def disconnect_opcua():
    return bridge.request_disconnect()
```

- Kit 시작 시에는 [갱신 작업](#매핑-후-자동-반영)만 한 번 등록한다. **Autoload**로 Bridge를 켜도 설정 창을 띄우거나 최근 서버에 자동 접속하지 않는다.
- **OPC UA 연결**을 누르면 `show_settings()`로 [시작 화면](README.md#opc-ua-연동)을 연다. **직접 연결 설정**에서는 수신할 태그를 선택해 수신을 시작하고 매핑한다. **기존 설정 불러오기**에서는 저장한 태그가 모두 일치하면 바로 수신하고 기존 매핑을 적용한다. 이미 수신 중이면 현재 작업으로 돌아간다.
- **창 닫기**는 수신과 변환에 영향을 주지 않는다. **수신 중지**는 구독만 멈추고 서버 접속을 유지한다.
- **해제**는 진행 중인 연결이나 재연결을 취소하고 구독과 세션을 종료한다. 같은 Bridge를 사용하는 모든 확장에 적용된다. 설정 창을 열 필요가 없다. 저장한 프로젝트와 매핑은 유지한다.
- `request_disconnect()`가 `True`를 반환하면 요청을 접수한 것이다. 이때부터 측정값 조회는 빈 튜플을 반환한다. 종료 완료는 `get_connection_state() == "Disconnected"`로 확인한다. 이미 해제했거나 해제 중이면 `False`다.
- 해제 후 **연결**을 다시 누르면 시작 화면이 열린다. **최근 설정 → 연결**을 선택하고 태그가 모두 일치하면 기존 갱신 작업에서 새 값을 받는다. 통신 장애가 발생하면 Bridge가 재접속을 시도하므로 그래픽 확장에서 별도로 연결을 시도하지 않는다.

## 한 번 호출한 결과

```python
from opcua_bridge import get_latest_measurements

rows = get_latest_measurements()
for m in rows:
    print(m.origin, m.target, m.quantity, m.value, m.unit, m.status)
```

반환값은 읽기 전용 객체를 담은 `tuple[Reading, ...]`이다. 한 번 호출하면 메모리에서 최근 변환을 마친 전체 목록을 읽는다. 미매핑·제외된 행과 검색 필터로 숨긴 행도 포함된다. 수신 전이나 중지 후에는 `()`가 반환된다.

| m.origin | m.target | m.quantity | m.value | m.unit | m.status |
|---|---|---|---:|---|---|
| HYCONIS | Stream 1 | Pressure | 4.575 | barG | Live |
| HYSYS | Stream 1 | Pressure | 4.6 | barG | Live |
| HYSYS | Stream 1 | Liquid Fraction | 12.5 | % | Live |
| (빈 문자열) | (빈 문자열) | (빈 문자열) | None | (빈 문자열) | Unmapped |

첫 두 행은 같은 배관의 압력이다. `m.origin`으로 실측과 해석을 구분하고 `m.value`와 `m.unit`을 함께 읽는다. 원본 태그를 확인할 때는 `m.namespace_uri`, `m.identifier`, `m.quality`, `m.received_at`을 쓴다. `m.number_format`은 숫자 표시 형식이다.

## 실측과 해석 구분

| 호출 | 반환 범위 |
|---|---|
| `get_latest_measurements("HYCONIS")` | 실측으로 매핑한 행 |
| `get_latest_measurements("HYSYS")` | 해석으로 매핑한 행 |
| `get_latest_measurements("")` | 출처 미지정 행. 기존 단일 출처 프로젝트 포함 |
| `get_latest_measurements()` | 전체. 각 행의 `m.origin`으로 출처를 구분 |

데이터 출처는 사용자가 매핑할 때 지정한다. 인수로 `"HYCONIS"`, `"HYSYS"`, `""` 이외의 문자열을 넘기면 `ValueError`가 발생한다. Bridge 창에서 검색하거나 출처를 바꿔도 함수의 반환 범위는 그대로다.

두 출처를 함께 쓰면 `(m.origin, m.target, m.quantity)`로 찾는다. Plant Tags 시험에서는 태그 106개에서 실측 33개와 해석 79개를 읽었다. 유량계 하나를 네 배관에 연결하면 같은 NodeId로 네 행이 나오기 때문이다. NodeId로 중복을 제거하면 그중 세 배관의 값이 빠진다.

```python
rows = get_latest_measurements()
index = {(m.origin, m.target, m.quantity): m for m in rows if m.target and m.quantity}
sensor = index.get(("HYCONIS", "Stream 1", "Pressure"))
model = index.get(("HYSYS", "Stream 1", "Pressure"))
```

예를 들어 해석 압력만 있으면 `sensor`는 `None`이다. 행이 있어도 상태와 단위를 확인한다. 실측이 빠진 자리에 해석값을 대신 표시하지 않는다.

## 매핑 후 자동 반영

아래 코드는 1초마다 한 출처의 측정값을 한 번에 읽는다. 화면에 표시할 항목이 500개여도 조회는 한 번이다. 각 항목은 `(측정 대상, 측정 항목)`으로 찾는다. `Mass Flow`와 `MassFlow`처럼 공백이나 대소문자가 다르면 서로 다른 항목으로 처리한다.

예제의 `read_values(origin)`에는 출처를 꼭 넘긴다. `read_values("HYCONIS")`는 실측, `read_values("HYSYS")`는 해석, `read_values("")`는 출처를 지정하지 않은 항목만 읽는다. 두 출처를 한 화면에 표시할 때는 [전체 조회 예제](#실측과-해석-구분)처럼 `get_latest_measurements()`를 호출하고 출처까지 포함해 찾는다.

```python
import asyncio
import opcua_bridge as bridge

def read_values(origin):
    values = {}
    for m in bridge.get_latest_measurements(origin):
        if not m.target or not m.quantity:
            continue
        key = (m.target, m.quantity)
        if key in values:
            values[key] = (None, "", "Duplicate")
        elif m.status == "Live" and m.value is not None:
            values[key] = (m.value, m.unit, "Live")
        else:
            status = "Missing" if m.status == "Live" else m.status
            values[key] = (None, m.unit, status)
    return values

async def follow_bridge(on_update, get_origin):
    loop = asyncio.get_running_loop()
    next_read = 0
    previous = None
    while True:
        state = (bridge.get_connection_state(), bridge.get_reception_state())
        origin = get_origin()
        current = (*state, origin)
        if state == ("Connected", "Live"):
            if current != previous or loop.time() >= next_read:
                on_update(*state, read_values(origin))
                next_read = loop.time() + 1.0
        elif current != previous:
            on_update(*state, {})
        previous = current
        await asyncio.sleep(0.1)
```

`read_values("HYCONIS")`가 위 표의 압력을 읽으면 `values[("Stream 1", "Pressure")]`는 `(4.575, "barG", "Live")`다.

`follow_bridge`는 연결 상태, 수신 상태, 이번에 읽은 측정값을 `on_update`에 넘긴다. 아래에서는 `on_readings`가 이 세 값을 받아 `self.pressure`를 갱신한다. 기존 화면의 압력 표시에는 이 값을 연결한다. 매핑을 해제했거나 단위가 맞지 않으면 `None`이 되므로 이전 숫자를 현재값으로 표시하지 않는다.

```python
def on_readings(self, connection, reception, values):
    self.connection = connection
    self.reception = reception
    self.readings = values
    self.pressure = None
    if reception != "Live":
        return
    value, unit, status = values.get(("Stream 1", "Pressure"), (None, "", "Unmapped"))
    if status == "Live" and unit == "barG":
        self.pressure = value
```

`on_readings`와 아래 두 메서드는 같은 그래픽 확장 클래스에 둔다. 기존 `on_startup`과 `on_shutdown`이 있으면 각 메서드 안에 해당 코드를 넣는다. 설정 창을 다시 열 때마다 갱신 작업을 추가하면 조회가 중복된다.

```python
def on_startup(self, ext_id):
    self.readings = {}
    self.pressure = None
    self.origin = "HYCONIS"
    self._readings_task = asyncio.ensure_future(
        follow_bridge(self.on_readings, lambda: self.origin)
    )

def on_shutdown(self):
    self._readings_task.cancel()
    self._readings_task = None
```

`self.origin`은 Bridge에서 지정한 출처와 맞춘다. 위 예제는 실측(`"HYCONIS"`)으로 시작한다. 해석값을 보려면 `"HYSYS"`로 바꾼다. `D07`의 `X17`처럼 매핑할 때 출처를 비워 둔 태그는 `self.origin = ""`로 읽는다. 이 경우 `"HYCONIS"`를 선택하면 압력값이 나오지 않는다. 다음 조회부터 선택한 출처의 값만 들어온다. 서버에 다시 연결하거나 매핑을 바꿀 필요는 없다.

예제의 1초는 측정값 조회 간격이고 0.1초는 상태 확인 간격이다. Bridge는 서버에서 데이터가 들어오거나 매핑이 바뀔 때 메모리의 결과를 갱신한다. 그래픽 확장은 OPC UA에 다시 접속하거나 USDA를 읽을 필요가 없다.

## 상태 판단

서버에 연결된 뒤에도 수신할 태그를 고르거나 매핑을 작성하는 동안에는 화면에 값이 없을 수 있다. 위 예제의 `on_readings`에서 받은 두 상태와 그래픽에 실제로 반영한 항목 수를 함께 사용한다.

| 화면에 표시할 문구 예 | get_connection_state() | get_reception_state() |
|---|---|---|
| 연결 안 됨 | Disconnected | Stopped |
| 연결 중 | Connecting | Stopped |
| 연결됨 · 수신 대기 | Connected | Stopped |
| 연결됨 · 첫 값 대기 | Connected | Waiting |
| 수신 중 · 화면 반영 대기 | Connected | Live |
| 연동 중 · 2/3개 표시 | Connected | Live |
| 재연결 중 | Reconnecting | Reconnecting 또는 Stopped |
| 연결 해제 중 | Disconnecting | Stopped |

수신 상태가 `Live`여도 **지금 화면에 반영한 항목**이 없으면 대기로 표시한다. 예를 들어 현재 출처에서 압력·온도·유량을 표시하는데 압력과 온도만 정상이라면 `2/3개 표시`다. `total`은 현재 화면에 연결할 항목 수, `shown`은 그중 이번 갱신에서 유효한 값을 표시한 항목 수다. 서버 태그 수나 Bridge의 전체 매핑 수를 쓰면 다른 화면의 값까지 포함된다.

```python
def status_text(connection, reception, shown, total):
    if connection != "Connected":
        return {
            "Disconnected": "연결 안 됨",
            "Connecting": "연결 중",
            "Reconnecting": "재연결 중",
            "Disconnecting": "연결 해제 중",
        }.get(connection, "상태 확인 중")
    if reception == "Stopped":
        return "연결됨 · 수신 대기"
    if reception == "Waiting":
        return "연결됨 · 첫 값 대기"
    if reception != "Live":
        return "상태 확인 중"
    if shown == 0:
        return "수신 중 · 화면 반영 대기"
    return f"연동 중 · {shown}/{total}개 표시"
```

화면 갱신이 끝날 때마다 `status_text(connection, reception, shown, total)`의 반환값으로 상태 표시를 바꾼다. 연결 상태가 바뀌면 측정값이 비어도 즉시 갱신한다. 상태를 그리기 위해 측정값을 다시 조회할 필요는 없다.

- 수신 상태가 `Live`여도 개별 행의 상태는 다르다. `m.status == "Live"`이고 `m.value is not None`인 행만 사용한다. 숫자 0은 유효하다.
- 항목이 없거나 중복되면 이전 값을 쓰지 않는다. 단위가 다르거나 품질에 문제가 있을 때도 마찬가지다. 매핑 변경 직후에는 새 변환이 끝날 때까지 목록이 잠시 비어 있을 수 있다.
- 사용자가 해제한 뒤 마지막 정상값을 유지하려면 그래픽 확장에서 별도로 보관하고 수신 중인 값과 구분한다. 통신 장애로 재연결 중일 때도 마지막 값을 현재값으로 처리하지 않는다. 정상 수신으로 돌아오면 갱신 작업이 다시 읽는다.

## 연동 확인

1. 앱을 다시 실행한다. 최근 설정이 있어도 Bridge 창은 닫혀 있고 **연결 안 됨**으로 표시돼야 한다.
2. 앱의 **OPC UA 연결 → 직접 연결 설정**에서 서버에 연결한다. **연결됨 · 수신 대기**를 확인한 뒤 매핑하지 않은 태그를 수신한다. 원본값이 들어와도 아직 화면에 압력이 표시되지 않아야 한다.
3. 선택한 출처에 압력을 매핑한다. 추가 조작 없이 다음 조회부터 `("Stream 1", "Pressure")`의 값과 단위가 **변환 결과**와 일치하고 상태가 **연동 중**으로 바뀌는지 확인한다. 압력이 0이어도 표시해야 한다.
4. 매핑을 변경하거나 해제하면 이전 항목이 사라지는지 확인한다. 매핑을 복원하고 **연결 설정 저장**으로 프로젝트를 저장한다. 창을 닫아도 화면은 계속 갱신돼야 한다.
5. 앱의 **연결 해제**를 누른다. `get_latest_measurements()`가 빈 튜플을 반환하는지 확인한다. `Disconnected`가 되면 **연결 안 됨**으로 표시한다. 통신 장애에 따른 **재연결 중**과 구분한다.
6. **OPC UA 연결 → 기존 설정 불러오기**에서 저장한 프로젝트를 연다. 모든 태그가 일치하면 수신과 화면 갱신이 다시 시작돼야 한다. 창을 여러 번 열어도 갱신 작업은 한 개만 실행돼야 한다.
