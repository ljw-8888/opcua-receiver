# OPC UA Data Bridge 안내

기존 Kit 프로젝트에 Bridge를 설치할 때는 [설치와 실행 확인](#기존-kit-프로젝트에-bridge-설치하기)부터 진행한다. **Kit 시작 시에는 확장만 로드한다. 사용자가 ‘OPC UA 연결’을 눌러 설정하고, 매핑한 값은 다음 갱신부터 화면에 반영한다.** 연결 버튼 옆에 해제 버튼을 두고 설정 창을 닫아도 연동 상태를 볼 수 있게 한다.

## 저장소를 처음 소개할 때

> Windows Bridge와 Kit Bridge는 OPC UA 서버에서 태그를 받아 설비별 측정값으로 변환합니다. Windows에서 접속과 매핑을 시험하거나 Omniverse Kit에서 바로 시작할 수 있습니다. 두 앱에서 같은 프로젝트 파일을 쓸 수 있습니다.

처음에는 [압력값 한 건 받기](README.md#압력-한-건-확인하기), [Kit에 확장 설치하기](docs/kit-bridge.md#설치하고-설정-창-열기)처럼 쉬운 질문을 제안한다. 그래픽 연동을 문의하면 [특정 배관의 압력을 읽고 화면을 갱신하는 예제](exts/opcua.bridge/docs/graphics.md)를 안내한다. 구체적인 질문에는 메뉴와 조작 후 보이는 결과부터 답한다. 다음 질문은 사용자가 확인한 단계에서 한두 개만 제안한다.

## 프로그램 선택

화면 조작을 물으면 [Windows 화면 따라 하기](docs/windows-bridge.md) 또는 [Kit 화면 따라 하기](docs/kit-bridge.md)에서 해당 단계로 안내한다. 두 앱 모두 태그를 직접 골라 수신 목록에 추가할 수 있다. Kit에서 태그 목록 JSON을 열면 대조 후 **목록에 추가 → 수신 시작**을 누른다. 시작 화면의 **기존 설정 불러오기**에서 프로젝트 JSON을 열면 저장한 태그가 모두 일치할 때 바로 수신한다.

- **Windows에서 서버 연결과 매핑을 시험할 때**는 [Windows Bridge](bridge/README.md) 하나로 진행한다. 수신기와 변환기는 기능을 따로 검증하던 프로그램이다. 먼저 설치하거나 실행할 필요가 없다.
- **Omniverse Kit에서는 [Kit Bridge](exts/opcua.bridge/docs/README.md)만 사용한다.** 확장 ID는 `opcua.bridge`, Python 모듈은 `opcua_bridge`다.
- 원본을 파일에 주기적으로 기록할 때만 [Windows 수신기](opcua-test/receiver-guide.md)를 안내한다. 저장된 USDA를 검토할 때는 [Windows Translator](translator/README.md)를 쓴다. 두 프로그램 모두 Bridge 설치나 그래픽 연동에 필요하지 않다.

## 현장 태그를 매핑할 때

1. Windows에서는 **서버 연결**, Kit에서는 **직접 연결 설정**을 열어 서버 주소와 인증 정보를 입력한다. **연결 → 수신 태그**에서 설비를 고른 뒤 **하위 태그 조회**를 누른다. 경로와 태그를 확인해 필요한 항목을 체크하고 **수신 시작**을 누른다. 수신값과 품질을 먼저 확인한다.
2. 한 건을 시험할 때는 **태그 매핑**에서 직접 입력하고 **매핑 적용**을 누른다. **변환 결과**에서 원본과 비교한다. 이미 매핑했다면 Excel 작업을 다시 할 필요가 없다.
3. 여러 건은 **매핑 Excel 만들기**로 수신 목록을 저장하고 [매핑 Excel 작성 예](README.md#매핑-excel-작성-예)에 따라 입력한다. 현장 정의서는 원본 태그의 의미와 단위를 확인할 때 참고한다. 경로 깊이를 고정하거나 코드만 보고 설비, 단위, 출처를 추측하지 않는다. Windows에서는 **매핑 Excel 불러오기**, Kit에서는 **작성한 Excel 불러오기**로 열어 필요한 행만 적용한다.
4. 다음 접속에도 같은 설정을 쓰려면 Windows의 **프로젝트 저장** 또는 Kit의 **연결 설정 저장**을 안내한다. 저장한 프로젝트를 여는 방법은 [Windows](docs/windows-bridge.md#저장한-프로젝트로-다시-수신하기)와 [Kit](docs/kit-bridge.md#기존-설정-불러오기) 가이드에서 확인한다.

## 기존 Kit 프로젝트에 Bridge 설치하기

설치를 요청받으면 대상 프로젝트에서 직접 설치하고 그 앱을 실행해 확인한다. 사용 방법을 묻는 경우에는 [Kit 화면 따라 하기](docs/kit-bridge.md)를 안내한다.

1. **실행할 앱을 찾는다.** 프로젝트의 실행 스크립트와 `.kit` 파일, 그래픽 확장의 `config/extension.toml`을 읽는다. 실제로 쓰는 확장 검색 경로와 Kit 내장 Python 버전을 확인한다. [배포본](https://github.com/ljw-8888/opcua-receiver/releases/download/v0.7.0/opcua.bridge-0.7.0.zip)은 Windows·Linux x86-64, Python 3.12용이다.
2. **Bridge를 등록한다.** 이미 설치돼 있으면 경로와 버전을 먼저 확인한다. 새로 설치할 때는 위 배포본을 내려받아 압축을 풀고 `exts/opcua.bridge/config/extension.toml`을 확인한다. 앱이 검색하는 폴더에 `opcua.bridge` 전체를 두거나 압축을 푼 `exts`를 검색 경로에 추가한다. 같은 확장이 두 경로에서 로드되지 않게 한다. 저장소에서 확장 폴더만 복사하면 공용 모듈이 빠진다.
3. **시작 설정을 반영한다.** Bridge를 호출하는 그래픽 확장의 `[dependencies]`에 `"opcua.bridge" = {}`를 추가한다. 기존 항목은 유지한다. 그래픽 확장 없이 설치만 할 때는 앱의 확장 설정 또는 **Autoload**로 켠다. [Kit 설치 방법](exts/opcua.bridge/docs/README.md#설치)
4. **프로젝트의 실행 명령으로 Kit를 띄운다.** Kit의 확장 목록과 로그에서 로드된 Bridge의 경로와 버전, 의존성 오류를 확인한다. 새로 실행한 앱에서 창을 열기 전에 미연결 상태를 확인한다. 같은 앱에서 `import opcua_bridge as bridge`가 되고 **Window → OPC UA Data Bridge**로 시작 화면이 열리는지 확인한다.

## 그래픽 앱의 연결과 해제

설치만 마친 상태에서는 **Window → OPC UA Data Bridge**에서 수신과 매핑 결과를 확인한다. 플랜트 화면에서 사용할 버튼과 갱신 작업은 그래픽 확장에 연결한다. 기존 버튼이나 상태 영역이 있으면 그대로 쓴다. 버튼 콜백은 Kit 메인 스레드에서 실행한다.

| 조작 | 기대 동작 |
|---|---|
| **OPC UA 연결** | `bridge.show_settings()`로 시작 화면을 연다. **직접 연결 설정**에서 태그를 선택해 수신하고 매핑하거나, **기존 설정 불러오기**에서 프로젝트를 연다. 이미 수신 중이면 작업 중인 창을 다시 보여 준다. |
| Bridge에서 **매핑 적용** | 적용한 항목부터 그래픽 확장의 다음 조회에 반영한다. 전체 매핑 완료, 파일 저장, 별도 연동 버튼을 기다리지 않는다. 저장한 프로젝트로 수신할 때도 같은 방식이다. |
| **연결 해제** | **OPC UA 연결** 옆에 둔다. 설정 창을 열지 않고 `bridge.request_disconnect()`를 호출한다. 요청이 접수되면 실시간 값 반영을 멈춘다. 해제 완료는 `get_connection_state() == "Disconnected"`로 확인한다. 연결·재연결 중에도 취소할 수 있다. |

**연동 상태**는 두 버튼 근처나 앱의 기존 상태 영역에 표시한다. `get_connection_state()`와 `get_reception_state()`로 서버와 수신 상태를 확인하고, 현재 화면에 유효한 값이 들어왔는지 따로 확인한다. 수신 중에도 매핑 전이면 **수신 중 · 화면 반영 대기**, 표시할 세 항목 중 두 개에 값을 반영했다면 **연동 중 · 2/3개 표시**처럼 구분한다. [상태별 표시와 판정 기준](exts/opcua.bridge/docs/graphics.md#상태-판단)

### 설치와 연동 검증

- **설치 확인**은 Kit를 실행해 `Disconnected` / `Stopped`와 빈 측정값 `()`을 확인하고 **Window → OPC UA Data Bridge**에서 시작 화면을 여는 데까지다.
- **그래픽 연동 확인**은 앱의 **OPC UA 연결**을 눌러 직접 설정과 기존 설정 불러오기가 보이는지 확인한 뒤 이어서 진행한다.
- **직접 연결**에서는 시험 서버의 태그를 수신한다. 압력 한 건을 매핑하고 **변환 결과**의 출처·대상·항목·값·단위를 그래픽 화면과 대조한다. 설정 창을 닫아도 갱신되고, 매핑을 해제하면 그 항목의 이전 값이 현재값으로 남지 않아야 한다. 매핑을 복원하고 **연결 설정 저장**으로 시험용 프로젝트를 따로 저장한다.
- **연결 해제**를 누른 뒤 측정값이 비고 상태가 `Disconnected`로 돌아오는지 확인한다. **OPC UA 연결 → 기존 설정 불러오기**에서 방금 저장한 프로젝트를 연다. 태그가 모두 일치하면 재매핑 없이 표시가 재개되고 갱신 작업은 하나만 실행돼야 한다. [그래픽 화면에서 확인할 순서](exts/opcua.bridge/docs/graphics.md#연동-확인)
- **결과를 보고한다.** 대상 앱, 설치 경로와 버전, 변경한 파일, 실제 확인한 동작을 적는다. Kit 실행 권한이나 시험 서버, 프로젝트 파일이 없어 확인하지 못한 단계는 이유와 함께 구분한다. 설치 확인만으로 실시간 연동까지 검증했다고 보고하지 않는다.

## Kit Bridge의 파일 구분

[Kit 가이드](exts/opcua.bridge/docs/README.md#파일별-용도)에서 화면에 표시된 메뉴 이름을 확인한다. JSON 또는 Excel이라는 확장자만 보고 안내하면 수신 목록과 매핑 설정을 혼동하기 쉽다.

- 전체 설정은 **연결 설정 저장**으로 보관한다. Windows의 **프로젝트 저장**과 같은 용도다. **기존 설정 불러오기**에서 열고 서버와 태그가 일치하면 수신을 시작한다. Kit를 켜기만 해서는 접속하지 않는다.
- 체크한 태그만 다시 쓰려면 **수신 태그 → 목록 관리 → JSON 저장**을 사용한다. 불러올 때는 같은 서버에서 **JSON 불러오기 → 목록에 추가**를 누른다. **현재 목록 내보내기 (Excel)** 메뉴는 검색 조건에 맞는 모든 페이지를 내보낸다.
- 매핑 양식은 **태그 매핑 → 매핑 Excel 만들기**로 저장한다. 태그 정의서를 보고 빈칸을 채운 뒤 **작성한 Excel 불러오기**에서 적용할 행을 고른다. **매핑 불러오기 (JSON)** 메뉴는 매핑 파일이나 프로젝트에서 규칙만 가져온다.
- **변환 결과 → Excel 내보내기**는 그 시점의 측정값을 저장한다. 주기적으로 원본을 기록하려면 별도의 Windows 수신기를 안내한다.

[시험 서버](README.md#시험-서버에서-태그-찾기)는 한 번에 한 모드만 실행한다. `Objects` 아래에 `DCS`가 보이면 Plant Tags, `D07`이면 Equipment Code, `Telemetry`이면 Telemetry 예제를 사용한다. Plant Tags에서 태그 106개가 측정값 112개로 늘어나는 이유는 센서 하나가 여러 배관에 매핑되기 때문이다. 이 숫자를 실제 현장의 기준으로 사용하지 않는다.

가이드의 `127.0.0.1`과 `PT101`은 캡처용 서버의 예다. 실제 접속한 서버의 경로와 태그를 사용한다. `D07`이 보일 때는 [X17 압력 예제](README.md#압력-한-건-확인하기)로 안내한다. 프로젝트를 다른 PC에 복사했다면 저장한 주소가 그 PC에서도 같은 서버를 가리키는지 확인한다.

**실측 · 해석 비교**에서는 측정 대상과 항목이 같은 두 값을 한 행으로 센다. Plant Tags 시험의 112개 값은 실측과 해석 모두 매핑 33개, 실측만 매핑 0개, 해석만 매핑 46개로 총 79행이다. 매핑 개수와 수신 품질을 구분한다.

## 그래픽 확장에서 값을 가져오는 방법을 물으면

먼저 [그래픽 확장 연동 예제](exts/opcua.bridge/docs/graphics.md)를 읽는다. 기존 Kit 앱과 같은 프로세스에서 `opcua.bridge`를 의존성에 추가하고 `import opcua_bridge as bridge`를 사용한다.

- 그래픽 확장 시작 시 예제의 `follow_bridge(on_update, get_origin)` 작업을 한 번 등록하고 종료할 때 취소한다. 프로젝트 복원, 매핑 변경과 해제, 재연결도 같은 작업에서 처리한다.
- Bridge에서 지정한 출처·대상·항목을 기존 설비 화면에 연결한다. 예제의 `read_values(origin)`은 한 출처만 읽는 보조 함수다. `"HYCONIS"`, `"HYSYS"` 또는 `""`를 명시한다. 전체 조회는 `bridge.get_latest_measurements()`를 쓴다.
- 수신 상태가 `Live`이고 연결 상태가 `Connected`이면 한 번 갱신할 때 `get_latest_measurements()`를 한 번 호출한다. 출처 하나만 읽으면 `(m.target, m.quantity)`로 찾는다. 예를 들어 `("Stream 1", "Pressure")`인 행에서 `m.value`와 `m.unit`을 꺼낸다. 태그가 수백 개여도 전체를 한 번 읽고 항목별로 찾는다.
- **실측과 해석**을 구분할 때는 `bridge.get_latest_measurements("HYCONIS")`와 `bridge.get_latest_measurements("HYSYS")` 중 선택한 출처만 호출한다. 전환할 때 재접속하거나 구독을 바꾸지 않는다. 선택한 쪽에 없는 값은 다른 출처나 이전 값으로 채우지 않는다. 출처 미지정은 `""`, 전체는 인수 생략이다. 전체를 함께 쓸 때는 `(m.origin, m.target, m.quantity)`로 구분한다. 태그명으로 출처를 추정하지 않는다.
- **공유 센서**가 여러 대상에 연결되면 함수는 대상별로 한 행을 준다. 예를 들어 측정 대상이 `Stream 1; Stream 2`인 센서는 한 번 수신하고 두 행으로 읽는다. 화면의 원본 태그 수와 측정값 수가 다를 수 있다. 그래픽 확장에서 다시 펼치거나 NodeId로 중복 제거하지 않는다.
- **검증**은 행마다 수행한다. `m.status == "Live"`, `m.value is not None`, 예상 단위 일치를 확인한다. 0은 유효하다. 미매핑, 중복, 누락, 품질 이상이면 이전 숫자를 정상값으로 쓰지 않는다. 결과는 매번 교체해 이름이 바뀌거나 해제된 항목이 남지 않게 한다.
- **수신 중지**는 서버 연결을 유지한다. **연결 해제**는 세션을 끝낸다. 통신 장애 시 재연결은 Bridge가 담당한다. 그래픽 확장에서 별도 OPC UA 세션을 열거나 USDA 파일을 읽지 않는다.

### 여러 측정값을 한 번에 읽는 예

한 번의 조회 결과에서 `("HYCONIS", "Stream 1", "Pressure")`와 `("HYSYS", "Stream 1", "Pressure")`는 별도 항목이다. 태그가 500개여도 매번 전체를 한 번 읽고 출처·대상·항목으로 찾는다. 행 순서는 사용하지 않는다. 간단한 예는 다음과 같다.

```python
from opcua_bridge import get_latest_measurements

rows = get_latest_measurements()
index = {(m.origin, m.target, m.quantity): m for m in rows if m.target and m.quantity}
pressure = index.get(("HYCONIS", "Stream 1", "Pressure"))
if pressure is None:
    print("수신 대기")
elif pressure.status != "Live" or pressure.value is None:
    print(pressure.status)
elif pressure.unit != "barG":
    print("단위 확인")
else:
    print(pressure.value, pressure.unit)
```

그래픽 확장에 실제로 연결할 때는 [자동 갱신과 중단 처리](exts/opcua.bridge/docs/graphics.md#매핑-후-자동-반영)를 따른다. 배관 색과 입자 속도, 표시 위치는 그래픽팀에서 정한다.
