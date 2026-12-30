# 그래픽 확장에서 Bridge 측정값 사용하기

같은 Kit 앱에서 Bridge가 **수신과 변환**을 맡고, 그래픽 확장은 **측정값을 읽어 화면을 갱신**한다. 그래픽 확장을 시작할 때 갱신 작업을 한 번 등록한다. 사용자가 Bridge에서 압력을 매핑하면 다음 조회부터 압력값이 들어온다. 나중에 온도를 추가해도 같은 작업이 온도값까지 읽는다.

별도로 매핑 파일을 저장하거나 연동 버튼을 누를 필요가 없다. 다음에 같은 서버에 연결할 때 쓸 설정은 Bridge의 **연결 설정 저장**으로 보관한다.

Kit 확장 ID는 `opcua.bridge`, Python 모듈 이름은 `opcua_bridge`다. 측정값만 읽을 때는 아래 두 줄이면 된다. 실측값과 해석값을 따로 읽는 방법은 [출처별 조회](#실측과-해석-구분)를 참고한다.

```python
from opcua_bridge import get_latest_measurements

rows = get_latest_measurements()
```

## 연결과 해제

Bridge와 그래픽 확장을 같은 Kit 앱에서 실행한다. 그래픽 확장의 `config/extension.toml`에 있는 `[dependencies]` 아래에 다음 한 줄을 추가한다.

```toml
"opcua.bridge" = {}
```

기존 앱의 연결·해제 동작에서 각각 아래 함수를 호출한다. 두 함수 모두 Kit 메인 스레드에서 실행한다.

```python
import opcua_bridge as bridge

def connect_opcua():
    bridge.show_settings()

def disconnect_opcua():
    return bridge.request_disconnect()
```

- Kit 시작 시에는 측정값을 읽는 작업만 등록한다. 확장을 로드하거나 측정값을 조회해도 서버에 접속하지 않는다.
- 사용자가 **연결**을 누르면 `show_settings()`로 [시작 화면](README.md#opc-ua-연동)을 연다. 직접 연결하거나 저장한 설정을 선택해야 접속한다. 이미 수신 중이면 현재 작업으로 돌아간다.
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

| m.target | m.quantity | m.value | m.unit | m.status |
|---|---|---:|---|---|
| Stream 1 | Pressure | 4.575 | barG | Live |
| Stream 1 | Temperature | 0.57 | degC | Live |
| Stream 10 | Pressure | 5.25 | barG | Live |
| (빈 문자열) | (빈 문자열) | None | (빈 문자열) | Unmapped |

예를 들어 시험 태그 `D07 › C31 › R042 › X17`을 `Stream 1`, `Pressure`로 매핑했다면 첫 번째 예시 행처럼 읽는다. 값은 `m.value`이고 단위는 `m.unit`이다. 원본 확인에는 `m.namespace_uri`, `m.identifier`, `m.quality`, `m.received_at`을 쓴다. `m.number_format`은 숫자 표시 형식이다.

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

아래 예제는 1초마다 선택한 출처의 측정값을 한 번에 읽어 `(측정 대상, 측정 항목)`으로 찾을 수 있게 정리한다. 화면에 500개를 표시해도 함수는 한 번만 호출한다. 이름은 대소문자와 공백까지 일치해야 한다. 예를 들어 `Mass Flow`와 `MassFlow`는 서로 다른 항목이다.

```python
import asyncio
import opcua_bridge as bridge

def read_values(origin=""):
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

그래픽 확장에서 정의한 `on_update`는 연결 상태, 수신 상태, 이번에 읽은 측정값을 받는다. 매번 목록을 통째로 교체하면 매핑을 해제하거나 이름을 바꾼 항목에 이전 값이 남지 않는다. 다음은 Stream 1의 압력을 읽는 예다.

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

해석값을 볼 때는 `self.origin = "HYSYS"`, 실측으로 돌아갈 때는 `self.origin = "HYCONIS"`로 바꾼다. 출처를 지정하지 않은 프로젝트에서는 처음부터 `self.origin = ""`로 둔다. 출처가 바뀌면 다음 상태 확인 때 목록을 교체한다. 재접속이나 매핑 재적용은 필요 없다.

예제의 1초는 측정값 조회 간격이고 0.1초는 상태 확인 간격이다. Bridge는 서버에서 데이터가 들어오거나 매핑이 바뀔 때 메모리의 결과를 갱신한다. 그래픽 확장은 OPC UA에 다시 접속하거나 USDA를 읽을 필요가 없다.

## 상태 판단

| 상황 | get_connection_state() | get_reception_state() |
|---|---|---|
| 미연결 또는 해제 완료 | Disconnected | Stopped |
| 최초 접속 중 | Connecting | Stopped |
| 연결 후 태그 선택 전, 수신 중지 | Connected | Stopped |
| 첫 변환 대기 | Connected | Waiting |
| 측정값 조회 가능 | Connected | Live |
| 수신 중 통신 단절 | Reconnecting | Reconnecting |
| 해제 요청 처리 중 | Disconnecting | Stopped |

구독이 없어도 서버 연결은 유지될 수 있다. 이때 수신 상태는 `Stopped`다. 연결 전환 중에는 두 함수를 따로 읽은 결과가 잠시 다를 수 있다. 연결과 수신이 모두 정상일 때 최신 목록을 확인한다.

- 수신 상태가 `Live`여도 개별 행의 상태는 다르다. `m.status == "Live"`이고 `m.value is not None`인 행만 사용한다. 숫자 0은 유효하다.
- 항목이 없거나 중복되면 이전 값을 쓰지 않는다. 단위가 다르거나 품질에 문제가 있을 때도 마찬가지다. 매핑 변경 직후에는 새 변환이 끝날 때까지 목록이 잠시 비어 있을 수 있다.
- 사용자가 해제한 뒤 마지막 정상값을 유지하려면 그래픽 확장에서 별도로 보관하고 수신 중인 값과 구분한다. 통신 장애로 재연결 중일 때도 마지막 값을 현재값으로 처리하지 않는다. 정상 수신으로 돌아오면 갱신 작업이 다시 읽는다.

## 연동 확인

1. Bridge 창을 열고 수신을 시작한다. 아직 매핑이 없으면 `read_values(self.origin)`에 압력이 없어야 한다.
2. 선택한 출처에 압력 하나를 매핑한다. 다음 조회에서 `("Stream 1", "Pressure")`의 값과 단위를 **변환 결과**와 대조한다.
3. 매핑을 변경하거나 해제하고 이전 키가 사라지는지 확인한다. 설정 창을 닫아도 수신은 계속돼야 한다.
4. 외부에서 해제를 요청한다. 측정값이 비고 연결이 종료되는지 확인한다. 기존 설정으로 다시 연결하면 갱신 작업을 재등록하지 않아도 값이 들어와야 한다.
