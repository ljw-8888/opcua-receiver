# USDA 데이터 형식

[Windows 수신기](receiver-guide.md)가 저장하고 [Windows Translator](../translator/README.md)가 읽는 파일의 구조다. [Windows Bridge와 Kit Bridge](../README.md)는 메모리에서 값을 변환하므로 이 파일이 필요 없다.

한 파일에는 OPC UA 서버 한 곳의 데이터를 담는다. 파일 형식은 레이어의 `customLayerData["opcuaFormat"]`에서 확인한다. `/Telemetry` 아래에는 연결 정보가 있고, `/Telemetry/Tags` 아래에는 구독한 태그마다 Prim이 하나씩 있다.

| Prim | Custom attribute | 의미 |
|---|---|---|
| `/Telemetry` | `opcua:source`, `opcua:connection` | Endpoint URL과 현재 연결 상태(`Connected`, `Reconnecting`, `Connecting`, `Disconnected`) |
| `/Telemetry` | `opcua:publishing`, `opcua:publishedAt`, `opcua:periodSeconds` | 저장 중 여부, 마지막 저장 시각(UTC), 저장 주기(초) |
| 태그 | `opcua:unitChanged` | 현재 서버 단위가 구독 시작 시점과 다르면 `true`로 기록 |
| `/Telemetry/Tags`의 자식 하나 | `opcua:namespaceUri`, `opcua:identifier`, `opcua:displayName` | Namespace URI, 인덱스를 제외한 NodeId(예: `s=Stream/1/Pressure`), 표시명 |
| 같은 태그 | `opcua:dataType`, `opcua:valueType`, `opcua:value`, `opcua:unit` | 서버가 선언한 OPC UA 자료형, 수신한 Variant 자료형, 값, 표시 단위. 수동 단위 설정이 있으면 그 단위를 쓴다. |
| 같은 태그 | `opcua:browsePaths` | 조회한 경로들을 담은 JSON 문자열. 각 경로는 Objects부터 태그까지 순서대로 담은 배열이다. 경로를 확인하지 못한 직접 등록 태그는 `[]`다. |
| 같은 태그 | `opcua:browseName`, `opcua:browseNamespaceUri`, `opcua:serverDisplayName`, `opcua:serverUnit` | 서버의 BrowseName, 이름의 Namespace URI, 원래 표시명과 단위. 수동으로 입력한 별칭과 단위는 여기에 적용되지 않는다. |
| 같은 태그 | `opcua:quality`, `opcua:sampleState` | OPC UA 품질명 및 이 값을 현재값으로 쓸 수 있는지 나타내는 상태 |
| 같은 태그 | `opcua:sourceTimestamp`, `opcua:receivedAt` | 서버가 제공한 측정 시각과 수신기가 실제로 받은 시각(ISO 8601 UTC). 제공되지 않은 시각은 빈 문자열이다. |

경로의 각 단계에는 `kind`, `display_name`, `browse_name`, `browse_uri`, `namespace_uri`, `identifier`가 있다. 이름에 `/`가 들어갈 수 있으므로 경로는 JSON 배열의 순서대로 읽는다. 같은 주소가 여러 경로에 있어도 Prim은 하나다. 기존 파일에는 경로 속성이 없을 수 있다.

태그는 `(source, namespaceUri, identifier)`로 식별한다. Prim 이름에는 NodeId에서 따온 이름과 이 세 항목의 해시가 들어간다. 표시명을 바꾸거나 재연결로 Namespace 인덱스가 바뀌어도 경로는 같다. 다시 저장을 시작하면 현재 선택한 태그만 파일에 남는다.

숫자·불리언·문자열과 그 1차원 배열은 USD 자료형으로 기록한다. 예를 들어 압력은 `double`, UInt64 카운터는 `uint64`다. DateTime 스칼라는 ISO 8601 문자열이다. 구조체·다차원 배열 등은 `opcua:encoding = "UaBinaryVariantBase64"`와 함께 OPC UA Binary Variant를 Base64 문자열로 기록한다. 샘플이 없거나 품질 문제로 값이 없으면 `opcua:value` 속성을 생략한다.

| `opcua:sampleState` | 의미 |
|---|---|
| `Waiting` | 첫 샘플을 기다리는 중 |
| `Current` | 현재 연결에서 받은 유효값 |
| `Stale` | 연결이 끊겼거나 저장을 중지하기 전에 받은 값. 마지막 단위와 수신 시각도 유지한다. |
| `Unavailable` | 구독 오류 등으로 사용할 수 있는 값이 없음 |

값이 일정하면 태그의 `receivedAt`은 그대로여도 파일의 `publishedAt`은 저장 주기마다 바뀐다. 수신기가 비정상 종료됐는지 판단할 때는 `publishedAt`을 확인한다.

파일 형식을 점검할 때는 OpenUSD를 설치한 Python 환경에서 아래 예제의 경로를 저장한 파일로 바꾼다. 실행할 때마다 디스크에 저장된 한 회분을 읽는다. 저장 종료 후에도 마지막 숫자는 남을 수 있어 발행 여부와 태그 상태를 함께 출력한다.

```python
from pxr import Sdf, Usd

stage = Usd.Stage.Open(Sdf.Layer.OpenAsAnonymous("/shared/telemetry.usda"))
root = stage.GetPrimAtPath("/Telemetry")
print(root.GetAttribute("opcua:publishing").Get(), root.GetAttribute("opcua:publishedAt").Get())
for tag in root.GetChild("Tags").GetChildren():
    print(tag.GetAttribute("opcua:identifier").Get(),
          tag.GetAttribute("opcua:value").Get(), tag.GetAttribute("opcua:unit").Get(),
          tag.GetAttribute("opcua:sampleState").Get(), tag.GetAttribute("opcua:quality").Get())
```
