# Bridge 측정값을 기존 설비 화면에 연결하기

그래픽 확장과 `hd.opcua.bridge`를 **같은 Kit 앱**에서 실행한다. 서버 연결과 태그 변환은 Bridge가 담당한다. 그래픽 확장은 Bridge가 메모리에 보관한 최근 측정값을 읽어 기존 화면에 표시한다.

## 기존 화면에서 설정 창 열기

그래픽 확장에서 Bridge를 의존성에 추가한 뒤, 기존 도구 모음의 버튼에 `show_settings`를 연결한다.

```python
import omni.ui as ui
from hd_opcua_bridge import show_settings

ui.Button("OPC UA 연동", clicked_fn=show_settings)
```

처음 열면 **직접 연결 설정**과 **기존 설정 불러오기**가 보인다. 창을 닫아도 수신은 계속된다. 수신 중에 다시 열면 현재 매핑에 따라 **변환 결과**나 **태그 매핑**으로 돌아간다.

## 화면에 연결할 이름 찾기

1. [Bridge 사용 방법](README.md)에 따라 수신을 시작한다. **변환 결과**에서 **매핑 완료** 행의 측정 대상·측정 항목·값·단위를 확인한다.
2. 그래픽 확장의 `config/extension.toml`에서 기존 `[dependencies]` 아래에 다음 한 줄을 추가한다.

```toml
"hd.opcua.bridge" = {}
```

3. **측정 대상**과 **측정 항목**을 한 쌍으로 화면의 라벨과 연결한다. 대소문자와 공백까지 같아야 한다. 아래 이름과 값은 예시다.

| 측정 대상 | 측정 항목 | 변환값 | 단위 | 연결할 라벨 |
|---|---|---:|---|---|
| Stream 1 | Pressure | 4.575 | barG | `pressure_label` |
| Stream 1 | Temperature | 0.57 | degC | `temperature_label` |
| Stream 10 | Pressure | 5.25 | barG | `other_pressure_label` |

같은 압력이라도 대상이 다르면 서로 다른 칸에 표시된다. 원본 태그의 코드나 행 순서가 달라져도 Bridge에서 같은 이름으로 매핑하면 화면 코드는 그대로 쓸 수 있다.

## 한 번 호출한 결과

```python
from hd_opcua_bridge import get_latest_measurements

rows = get_latest_measurements()
for m in rows:
    print(m.target, m.quantity, m.value, m.unit, m.status, m.received_at)
```

`rows`는 `tuple[Measurement, ...]`이다. 수신한 태그 한 개가 객체 한 개에 해당한다. 각 객체의 값은 `m.value`로 읽는다. 위 예에서 첫 행의 네 필드는 `"Stream 1"`, `"Pressure"`, `4.575`, `"barG"`다. 실제 목록의 순서는 바뀔 수 있다. 표에서 필터로 숨긴 행, 미매핑과 제외 행도 함수 결과에 들어간다.

## 여러 칸을 함께 갱신하기

아래 코드를 그래픽 확장의 Python 모듈에 둔다. 먼저 전체 목록을 한 번 읽고, 대상과 항목으로 각 칸에 들어갈 내용을 찾는다. 500개를 표시하더라도 호출은 갱신 한 번에 한 번이다.

```python
import asyncio
from hd_opcua_bridge import get_latest_measurements, get_reception_state


def refresh(labels):
    texts = {}
    for m in get_latest_measurements():
        key = (m.target, m.quantity)
        if key not in labels:
            continue
        if key in texts:
            texts[key] = "태그 중복"
        elif m.status != "Live" or m.value is None:
            texts[key] = m.status
        else:
            value = format(m.value, ".8g") if isinstance(m.value, float) else str(m.value)
            texts[key] = f"{value} {m.unit}".strip()

    for key, label in labels.items():
        label.text = texts.get(key, "매핑 없음")


async def update_labels(labels):
    loop = asyncio.get_running_loop()
    next_read = 0
    previous = None
    while True:
        state = get_reception_state()
        if state != "Live":
            if state != previous:
                for label in labels.values():
                    label.text = state
            next_read = 0
        elif loop.time() >= next_read:
            refresh(labels)
            next_read = loop.time() + 1
        previous = state
        await asyncio.sleep(0.1)
```

기존 레이아웃에 라벨을 만든 뒤 한 번만 실행한다. 오른쪽의 세 변수는 실제 화면에서 생성한 `omni.ui.Label`로 바꾼다.

```python
labels = {
    ("Stream 1", "Pressure"): pressure_label,
    ("Stream 1", "Temperature"): temperature_label,
    ("Stream 10", "Pressure"): other_pressure_label,
}
self._readings_task = asyncio.ensure_future(update_labels(labels))
```

화면을 다시 만들거나 확장을 종료할 때는 라벨을 없애기 전에 기존 갱신 작업을 취소한다. 아래 코드를 기존 `on_shutdown`과 화면을 교체하는 위치에 넣는다.

```python
task = getattr(self, "_readings_task", None)
if task is not None:
    task.cancel()
    self._readings_task = None
```

## 화면에서 대조할 항목

- **수신 중**에는 1초마다 전체 측정값을 읽는다. 구독 상태만 0.1초마다 확인한다. 두 주기는 화면 예제의 설정이다. OPC UA 샘플링과 발행 주기는 Bridge의 **구독 정보**에서 확인한다.
- **0**은 유효한 값이다. `m.value is None`이거나 상태가 `Live`가 아니면 이전 숫자를 지우고 상태를 보여 준다. 색상·입자 속도에 쓰는 값도 같은 검사를 거친다.
- **매핑 없음**은 수신 중인데 일치하는 대상·항목이 없다는 뜻이다. 예를 들어 `Mass Flow`와 `MassFlow`는 다르다. 같은 쌍이 두 번 오면 중복으로 표시하고 Bridge의 매핑을 확인한다.
- **수신 중지** 후 함수는 빈 튜플을 돌려준다. 재연결 중에는 상태를 표시하고 수신이 돌아오면 새 값으로 갱신한다. 화면끼리 숫자가 다를 때는 `m.received_at`과 표의 수신 시각을 같은 시간대로 맞춰 비교한다.
- 화면에 연결하는 키는 `(m.target, m.quantity)`다. 원본을 추적할 때는 `m.namespace_uri`, `m.identifier`, `m.quality`를 함께 확인한다.
