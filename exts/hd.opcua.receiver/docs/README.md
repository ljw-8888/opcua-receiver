# OPC UA 수신기 · Omniverse Kit

수신기에서 서버에 접속하면 씬을 열기 전에도 태그 값을 볼 수 있다. 원본은 Excel이나 USDA로 저장한다. 그래픽 확장에서 실시간 측정값을 바로 읽으려면 [Kit Bridge](../../hd.opcua.bridge/docs/README.md)를 사용한다.

## 확장 등록

Python 3.12를 내장한 x86-64용 Kit 앱에서 **Window → Extensions → 설정 → Extension Search Paths**에 저장소의 `exts` 폴더를 추가한다. **OPC UA Receiver**를 켠다. USDA를 읽어 값을 변환할 때는 **Live USDA Translator**도 함께 켠다. [Kit 확장 등록 순서](../../../README.md#omniverse-kit에서-시작하기)

수신기 설정은 **Window → OPC UA Settings**에서 다시 열 수 있다. 수신기만 개별 설치하려면 [Kit 수신기 ZIP](https://github.com/ljw-8888/opcua-receiver/releases/download/v0.3.1/hd.opcua.receiver-0.3.1.zip)을 풀고 그 안의 `exts`를 등록한다.

터미널에서 **저장소의 두 확장**을 함께 켜려면 GUI Kit 앱 실행 명령 끝에 다음 옵션을 붙인다. 경로는 복제한 저장소의 실제 위치로 바꾼다.

```text
--ext-folder "/absolute/path/to/opcua-receiver/exts" --enable hd.opcua.receiver --enable hd.usda.translator
```

처음 켜면 필요한 Python 패키지를 Kit 캐시에 푼다. 설정 창이 영어로 열리면 **Autoload**를 켜고 Kit를 다시 시작해 한글 글꼴을 불러온다.

## 서버 연결과 태그 선택

**서버 연결**에 Endpoint URL을 입력하고 **연결**을 누른다. 시험 서버 주소는 `opc.tcp://218.52.73.150:4840`이다. 아래 화면에서는 Kit와 같은 PC에서 서버를 실행했다. 인증서나 계정이 필요하면 먼저 **보안 및 인증**에서 보안 정책과 인증 방식을 선택한다.

![Kit의 보안 및 인증 탭. 시험 서버의 보안 정책은 None, 사용자 인증은 Anonymous다.](security.png)

접속 후 **서버 항목 → Objects**를 펼친다. Plant Tags는 **DCS**, Equipment Code는 **D07**을 고르고 **하위 포함**을 켠다. 아래 화면은 Telemetry에서 `Stream/1/`을 검색해 `Stream/1/Pressure`를 체크한 예다.

![Objects / Telemetry 그룹의 검색 결과에서 압력을 선택한 Kit 설정 창](browse.png)

**하위 포함**을 켜면 선택한 그룹 아래의 모든 설비에서 태그를 찾는다. 끄면 바로 아래의 태그만 보인다. **수신 태그 검색**에서 경로·표시명·BrowseName·Namespace URI·NodeId를 검색할 수 있다. 예를 들어 `EQ_002 A001`은 두 단어를 모두 포함하는 항목을 찾는다. 서버 경로에 마우스를 올리면 전체 경로를 확인할 수 있다.

**전체 선택**은 현재 검색 결과를 다른 페이지까지 모두 선택한다. **전체 선택 해제**도 같은 범위에 적용된다. **조회 중지**를 누르면 지금까지 찾은 태그만 표시된다. **다시 조회**는 선택한 그룹과 그 아래를 다시 읽는다.

수신 중 서버에 자동으로 재연결하면 수신 대상까지의 경로를 먼저 복원한다. 다른 설비까지 찾으려면 **조회한 태그 → 다시 조회**를 누른다.

| 메뉴 | 파일 | 동작 |
|---|---|---|
| 목록 내보내기 | Excel | 현재 검색 결과와 경로 상세를 저장한다. |
| 선택 저장 | JSON | 수신할 태그로 체크한 목록을 저장한다. |
| 선택 불러오기 | JSON | 저장한 목록을 서버와 대조한다. **목록에 추가**를 누르면 일치한 태그만 기존 선택에 추가된다. |

데스크톱 수신기에서 저장한 수신 목록도 같은 서버에 연결한 뒤 불러올 수 있다.

### 태그 주소로 추가하기

**태그 관리**에서 Namespace URI와 NodeId를 입력하고 **등록**을 누른다. Telemetry의 온도 태그는 `urn:hd:opcua:test:v1`과 `s=Stream/1/Temperature`다. 표시명과 단위는 선택 사항이다. 서버에서 단위를 제공하면 그대로 쓴다. 직접 입력한 단위는 표시용이며 수신값은 달라지지 않는다.

위쪽 등록 목록에서 온도를 체크한 뒤 **선택한 등록 태그를 수신 목록에 추가**를 누른다. 아래쪽에 압력과 온도가 함께 보인다. 이번 수신에서 빼려면 아래쪽 체크를 푼다. 위쪽 등록 정보는 서버 주소별로 보관된다.

![Kit 태그 관리 탭. 위쪽의 등록한 온도를 아래쪽 압력과 온도 수신 목록에 추가한 화면](register.png)

## 실시간 수신과 파일 저장

**서버 연결** 탭의 **수신만 시작**을 누르면 파일을 지정하지 않고도 값·단위·품질·수신 시각을 볼 수 있다. 파일에도 쓰려면 **저장 형식**, **결과 파일**, `저장 주기 (초)`를 정하고 **수신·저장 시작**을 누른다.

### Excel 통합문서

`Excel (.xlsx)`을 고르고 **파일 선택**에서 통합문서를 지정한다. 기본 저장 주기는 5초다. 아래 화면에서는 압력 `4.575 barG`와 온도 `0.57 degC`를 받아 `telemetry.xlsx`에 저장했다. 각 행의 **수신 시각**은 태그 값을 받은 시각이고, 오른쪽 아래 **최근 저장**은 파일을 갱신한 시각이다. 0.4.5부터 화면과 Excel에 한국 시간(KST)을 표시한다. 아래는 UTC를 쓰던 버전의 화면이다.

![Kit에서 압력과 온도를 구독하며 telemetry.xlsx를 5초 간격으로 저장한 화면](receiving.png)

**Excel 저장값 보기**를 누르면 마지막으로 저장한 시트를 확인할 수 있다. 태그별 값은 `최신값` 시트에, HYSYS 항목과 연결된 값은 `HYSYS` 시트에도 기록된다.

### USDA 데이터 파일

`USD (.usda)`를 고르고 **파일 선택**에서 수신 데이터용 로컬 파일을 지정한다. 새 파일을 만들거나 같은 서버의 수신 데이터를 담은 USDA를 다시 사용할 수 있다. **수신·저장 시작**을 누르면 기본 1초마다 태그별 최신값을 기록한다. 같은 앱에서 **Window → Live USDA Translator**를 열고 `Open USDA...`로 이 파일을 고른다.

![Kit의 USDA 저장 설정과 telemetry.usda 저장 완료 상태. 저장 주기는 1초다.](usda.png)

Excel과 USDA 사이를 바꿀 때는 **파일 저장 중지**를 누르고 형식과 파일을 다시 고른다. 화면의 수신은 계속된다. 태그를 바꾸려면 **수신 중지**, 서버 접속까지 끝내려면 **연결 해제**를 누른다. 설정 창만 닫으면 수신은 계속된다.

## USDA 데이터 형식

한 파일에는 OPC UA 서버 한 곳의 데이터를 담는다. 형식 식별자는 `customLayerData["opcuaFormat"]`의 `hd.opcua.receiver/telemetry/1`이다. `/Telemetry` 아래에는 연결 정보가 있고, `/Telemetry/Tags` 아래에는 구독한 태그마다 Prim이 하나씩 있다.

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

그래픽팀은 **Live USDA Translator**에서 이 파일을 열고 변환된 측정값을 받는다. [Translator 실행](https://github.com/ljw-8888/opcua-receiver/blob/v0.3.1/exts/hd.usda.translator/docs/README.md#실행) · [시각화 연동 가이드](https://github.com/ljw-8888/opcua-receiver/blob/v0.3.1/exts/hd.usda.translator/docs/integration.md)

파일 형식을 점검할 때는 Script Editor에서 아래 예제의 경로를 저장한 파일로 바꾼다. 실행할 때마다 디스크에 저장된 한 회분을 읽는다. 저장 종료 후에도 마지막 숫자는 남을 수 있어 발행 여부와 태그 상태를 함께 출력한다.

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

## 수신기 설정 창과 원본 구독값 API

설정 버튼을 넣을 확장의 의존성에 `hd.opcua.receiver`를 추가한다. 버튼을 누르면 `show_settings()`가 수신기 창을 연다.

```python
import omni.ui as ui
from hd_opcua_receiver import show_settings, get_latest_samples

ui.Button("OPC UA Settings", clicked_fn=show_settings)

# Kit 메인 스레드에서 현재 구독값을 읽는다.
for row in get_latest_samples():
    tag = row["source"], row["namespace_uri"], row["identifier"]
    value, unit, quality = row["value"], row["unit"], row["quality"]
```

같은 Kit 앱에서 수신기를 직접 사용하는 코드용 API다. 연결이 끊기거나 구독을 중지하면 `get_latest_samples()`는 빈 목록을 반환한다. USDA의 태그를 설비·항목으로 변환한 값은 Translator의 `get_latest_measurements()`에서 받는다.

## 패키지 유지보수

저장소 루트에서 `python3 kit-tools/package_extension.py`를 실행하면 `dist/`에 배포용 ZIP이 생긴다. ZIP에는 확장과 패키지 메타데이터, 라이선스(`licenses/`, `data/FONT-LICENSE.txt`)가 들어 있다.

Windows·Linux용 Python 패키지를 다시 묶으려면 Linux x86-64에서 Python 3.12로 같은 명령에 `--rebuild-bundles`를 붙인다. 로컬 wheel을 쓰려면 `--wheelhouse <폴더>`도 지정한다.
