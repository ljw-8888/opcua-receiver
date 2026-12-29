# USDA Translator에서 측정값 읽기

수신기가 저장한 USDA를 Translator에서 열면 같은 Kit 앱의 그래픽 확장이 `hd_usda_translator.get_latest_measurements()`로 최신 측정값을 읽을 수 있다. [Kit Bridge에서 직접 수신하는 경우](../../hd.opcua.bridge/docs/graphics.md)에는 `hd_opcua_bridge` 모듈을 사용한다.

![시각화 확장이 1초마다 전체 측정값을 요청하고 받은 목록을 화면에 적용하는 과정](measurement-api.svg)

## 오버레이로 확인하기

1. **Window → Live USDA Translator → Open USDA...**에서 수신기가 갱신하는 파일을 고른다. **Load JSON...**에서 같은 서버의 매핑을 연다. [Telemetry 매핑 JSON](../../../translator/test-server/test-server-mapping.json)
2. **Badge tags**에서 첫 줄을 누르고 압력 태그를 고른다. 시험 서버의 `s=Stream/1/Pressure`가 `4.575 barG`이면 첫 줄에 **Stream 1 Pressure: 4.575 barG**가 뜬다.
3. 다른 줄에 온도를 고르면 두 값을 함께 볼 수 있다. 배지에서 어떤 줄을 바꿔도 시각화 확장이 받는 목록에는 파일의 모든 태그가 들어 있다.

배지도 아래 그래픽 확장 예제와 같은 방식으로 값을 찾는다. 매초 한 번 받은 목록을 `(m.target, m.quantity)`로 묶고, 첫 줄에 연결한 `("Stream 1", "Pressure")`의 값·단위를 쓴다. 파일에 같은 대상·항목이 여럿이면 그 줄에 **태그 중복**이 뜬다. **Badge tags**에서 원하는 출처를 직접 고르면 그 줄은 해당 출처만 표시한다. [전체 목록을 받는 코드](../hd_usda_translator/extension.py) · [배지의 줄을 갱신하는 코드](../hd_usda_translator/overlay.py)

실시간 수신값을 보려면 수신기가 갱신 중인 파일을 연다. 저장소에 포함된 예제는 수신 종료 후 저장한 파일이므로 **Stopped**로 표시된다. [배지 가이드](README.md)

## 다른 Kit 확장에서 사용

1. 같은 Kit 앱에서 그래픽 확장을 실행한다. 그래픽 확장의 `extension.toml`에 아래 의존성을 추가한다.
2. Translator에서 수신기가 갱신하는 USDA를 연다. **Load JSON...**으로 매핑을 적용하고 배지에서 값을 확인한다.
3. 시각화 확장의 갱신 루프에서 `get_latest_measurements()`를 한 번 호출한다.

```toml
[dependencies]
"hd.usda.translator" = { version = "0.5.1" }
```

다음은 그래픽팀 화면에 이미 만들어 둔 설비별 라벨을 갱신하는 예다. `labels`에는 `("Stream 1", "Pressure")`처럼 대상과 항목을 키로, 해당 위치의 라벨을 값으로 넣는다.

```python
import asyncio
from hd_usda_translator import get_latest_measurements

async def update_labels(labels, key_for=lambda m: (m.target, m.quantity)):
    while True:
        texts = {}
        for m in get_latest_measurements():
            key = key_for(m)
            if key in texts:
                texts[key] = "태그 중복"
            else:
                texts[key] = m.status if m.value is None else f"{m.value} {m.unit}".strip()
        for key, label in labels.items():
            label.text = texts.get(key, "수신 대기")
        await asyncio.sleep(1)
```

확장의 `on_startup()`에서 라벨을 만든 뒤 `self.task = asyncio.ensure_future(update_labels(labels))`로 시작한다. `on_shutdown()`에서는 `self.task.cancel()`로 끝낸다.

USDA Translator에서 실측과 해석 두 태그를 모두 `Stream 1 / Pressure`로 매핑하면 두 행 모두 `Duplicate`로 표시되고 값은 `None`이다. 태그 정의서를 확인해 대상과 항목을 구분한다. 같은 이름으로 두 출처를 함께 쓰려면 [Kit Bridge의 출처별 조회](../../hd.opcua.bridge/docs/graphics.md#실측과-해석-구분)를 사용한다.

## 반환값

정상 수신 중인 한 행의 예는 `Stream 1 / Pressure / 4.575 / barG`다. `target`은 대상, `quantity`는 측정 항목, `value`는 값, `unit`은 단위다. `status`, `quality`, `received_at`도 함께 읽을 수 있다.

| 상황 | 시각화 확장에서 받는 값 |
|---|---|
| 정상 수신 | 읽기 전용 튜플에 태그마다 `Measurement` 한 건이 들어 있다. 숫자 `0`도 유효한 값이다. |
| 다음 갱신 전 | 같은 한 회분을 다시 받는다. 반환 순서에 의존하지 말고 대상과 항목으로 매칭한다. |
| 수신 도중 서버 단위 변경 | 기존 매핑과 달라지면 `Mapping changed`, 미매핑 태그의 단위가 바뀌면 `Check unit`이 된다. 두 경우 모두 값은 `None`이다. |
| 수신기가 저장 종료 / 연결 끊김 / 품질 이상 | 해당 행의 `value`는 `None`이며 `status`로 이유를 확인한다. 파일의 발행 시각이 제한 시간을 넘으면 `No update`다. |
| 파일 선택 전 / 경로 변경 직후 / 읽기 실패 / Translator에서 **Stop** | 빈 튜플 `()`을 받는다. 이전 값을 화면에서 현재값으로 유지하지 않는다. |

목록에는 태그마다 가장 최근에 수신한 값이 담긴다. 같은 호출에서 받은 행도 수신 시각은 다를 수 있다. [태그 구조가 달라졌을 때 확인할 항목](updating-the-parser.md)

## 저장된 샘플 확인

Kit에서 확장을 켜고 **Window → Script Editor**에서 실행하면 함께 제공한 예제 파일을 읽을 수 있다.

```python
from pathlib import Path
import hd_usda_translator
from hd_usda_translator.telemetry import read_snapshot

extension_dir = Path(hd_usda_translator.__file__).resolve().parents[1]
path = extension_dir / "docs/examples/telemetry.usda"
snapshot = read_snapshot(path)

key = (snapshot.source, "urn:hd:opcua:test:v1", "s=Stream/1/Pressure")
sample = snapshot.tags[key]
print(sample.value, sample.unit, sample.quality, sample.state)
```

결과는 `4.575 barG Good Stale`다. `Good`은 마지막 수신 당시의 품질이고 `Stale`은 그 값이 더 이상 현재값이 아니라는 뜻이다.

`read_snapshot()`은 `Sdf.Layer.OpenAsAnonymous()`로 USDA를 열고 레이어의 `opcuaFormat`을 확인한다. `/Telemetry`에서 Endpoint와 연결·발행 상태를 읽은 뒤, `/Telemetry/Tags`의 자식 Prim을 `(Endpoint, Namespace URI, 식별자)`로 찾아볼 수 있게 한다. 각 샘플에는 값·단위 외에 표시명, 자료형, 측정 시각과 수신 시각도 들어 있다. 파일을 읽는 코드는 [telemetry.py](../hd_usda_translator/telemetry.py)에 있다.
