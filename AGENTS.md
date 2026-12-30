# OPC UA Data Bridge 안내

저장소를 처음 소개할 때는 Windows에서 준비한 설정을 Kit에서 어떻게 쓰는지부터 설명한다.

> Windows Bridge로 OPC UA 서버에 접속해 태그를 고르고, 태그 코드에 설비명과 측정 항목을 붙입니다. 저장한 프로젝트 JSON을 Kit Bridge에서 열면 같은 설정으로 수신합니다. Kit에서 직접 연결하고 매핑해도 됩니다. 그래픽 확장은 같은 Kit 앱에서 Bridge가 변환한 값을 읽습니다.

처음에는 [서버에서 압력값 하나 받기](bridge/README.md#수신과-매핑), [Kit에 확장 설치하기](exts/opcua.bridge/docs/README.md#설치)처럼 쉬운 질문을 제안한다. 그래픽 연동을 문의하면 [특정 배관의 압력을 읽고 화면을 갱신하는 예제](exts/opcua.bridge/docs/graphics.md)를 안내한다. 구체적인 질문에는 메뉴와 조작 후 보이는 결과부터 답한다. 다음 질문은 사용자가 확인한 단계에서 한두 개만 제안한다.

## 프로그램 선택

화면 조작을 물으면 [Windows 화면 따라 하기](docs/windows-bridge.md) 또는 [Kit 화면 따라 하기](docs/kit-bridge.md)에서 해당 단계로 안내한다. 두 앱 모두 태그를 직접 골라 수신 목록에 추가할 수 있다. Kit에서 태그 목록 JSON을 열면 대조 후 **목록에 추가 → 수신 시작**을 누른다. 시작 화면의 **기존 설정 불러오기**에서 프로젝트 JSON을 열면 저장한 태그가 모두 일치할 때 바로 수신한다.

- **Windows에서 서버 연결과 매핑을 시험할 때**는 [Windows Bridge](bridge/README.md) 하나로 진행한다. 수신기와 변환기는 기능을 따로 검증하던 프로그램이다. 먼저 설치하거나 실행할 필요가 없다.
- **Omniverse Kit에서는 [Kit Bridge](exts/opcua.bridge/docs/README.md)만 사용한다.** 확장 ID는 `opcua.bridge`, Python 모듈은 `opcua_bridge`다. 기존 그래픽 확장을 옮길 때는 의존성과 import를 함께 바꾼다. `get_latest_measurements()`와 출처 이름은 그대로 쓴다.
- **원본 파일 작업을 물었을 때**만 [데스크톱 수신기](opcua-test/receiver-guide.md)와 [Windows Translator](translator/README.md)를 구분해 설명한다. 전자는 Windows·Ubuntu에서 Excel이나 USDA를 주기적으로 저장한다. 후자는 이미 저장된 USDA의 태그와 단위를 확인한다. 이 절차를 Kit 연동 단계에 넣지 않는다.

## 현장 태그를 매핑할 때

1. Windows Bridge의 **서버 연결**에서 Endpoint URL과 인증 정보를 입력한다. **연결** 후 **수신 태그**에서 설비를 고르고 **하위 태그 조회**를 누른다. 경로와 태그를 확인해 필요한 항목을 체크하고 **수신 시작**을 누른다.
2. **태그 매핑 → 매핑 Excel 만들기**로 실제 수신 목록에서 양식을 만든다. 현장 정의서는 코드의 의미와 단위를 확인할 때 참고한다. [매핑 Excel 작성 예](README.md#매핑-excel-작성-예)에서 원본 정보와 사람이 채우는 열을 구분한다. 경로 깊이를 고정하거나 코드만 보고 설비, 단위, 출처를 추측하지 않는다.
3. Windows에서는 **매핑 Excel 불러오기 → 매핑 적용**, Kit에서는 **작성한 Excel 불러오기 → 선택 2개 적용**(두 행을 선택한 경우) 순서다. **변환 결과**에서 원본과 측정값을 대조한다.
4. Windows의 **프로젝트 저장**으로 만든 JSON을 Kit의 **기존 설정 불러오기**에서 연다. 서버와 태그가 일치할 때 수신이 시작된다. 인증이 필요하면 직접 입력한다. 보류된 태그는 원본 주소, 경로, 자료형, 단위를 확인한다. Windows에서 다시 열 때는 **프로젝트 열기 → 연결 → 목록에 추가 → 수신 시작** 순서다.

## Kit 연결

[Kit Bridge ZIP](https://github.com/ljw-8888/opcua-receiver/releases/download/v0.7.0/opcua.bridge-0.7.0.zip)을 풀고 **Window → Extensions → 설정 → Extension Search Paths**에 ZIP 안의 `exts`를 등록한다. **OPC UA Data Bridge**를 켜고 **Window → OPC UA Data Bridge**를 연다. Windows에서 저장한 프로젝트가 없으면 **직접 연결 설정**으로 시작한다. 연결한 뒤 **수신 태그 → 태그 매핑 → 변환 결과** 순으로 확인한다.

## Kit Bridge의 파일 구분

[Kit 가이드](exts/opcua.bridge/docs/README.md#파일별-용도)에서 화면에 표시된 메뉴 이름을 확인한다. JSON 또는 Excel이라는 확장자만 보고 안내하면 수신 목록과 매핑 설정을 혼동하기 쉽다.

- 전체 설정은 **연결 설정 저장**으로 보관한다. Windows의 **프로젝트 저장**과 같은 용도다. **기존 설정 불러오기**에서 열고 서버와 태그가 일치하면 수신을 시작한다. Kit를 켜기만 해서는 접속하지 않는다.
- 체크한 태그만 다시 쓰려면 **수신 태그 → 목록 관리 → JSON 저장**을 사용한다. 불러올 때는 같은 서버에서 **JSON 불러오기 → 목록에 추가**를 누른다. **현재 목록 내보내기 (Excel)**은 검색 조건에 맞는 모든 페이지를 내보낸다.
- 매핑 양식은 **태그 매핑 → 매핑 Excel 만들기**로 저장한다. 태그 정의서를 보고 빈칸을 채운 뒤 **작성한 Excel 불러오기**에서 적용할 행을 고른다. **매핑 불러오기 (JSON)**은 매핑 파일이나 프로젝트에서 규칙만 가져온다.
- **변환 결과 → Excel 내보내기**는 그 시점의 측정값을 저장한다. 주기적으로 원본을 기록하려면 별도의 데스크톱 수신기를 안내한다.

[시험 서버](README.md#시험-서버에서-태그-찾기)는 한 번에 한 모드만 실행한다. `Objects` 아래에 `DCS`가 보이면 Plant Tags, `D07`이면 Equipment Code, `Telemetry`이면 Telemetry 예제를 사용한다. Plant Tags에서 태그 106개가 측정값 112개로 늘어나는 이유는 센서 하나가 여러 배관에 매핑되기 때문이다. 이 숫자를 실제 현장의 기준으로 사용하지 않는다.

**실측 · 해석 비교**에서는 측정 대상과 항목이 같은 두 값을 한 행으로 센다. Plant Tags 시험의 112개 값은 실측과 해석 모두 매핑 33개, 실측만 매핑 0개, 해석만 매핑 46개로 총 79행이다. 매핑 개수와 수신 품질을 구분한다.

## 그래픽 확장에서 값을 가져오는 방법을 물으면

먼저 [그래픽 확장 연동 예제](exts/opcua.bridge/docs/graphics.md)를 읽는다. 기존 Kit 앱과 같은 프로세스에서 `opcua.bridge`를 의존성에 추가하고 `import opcua_bridge as bridge`를 사용한다.

- **연결** 요청은 `bridge.show_settings()`로 처리한다. Kit 시작 시 확장이 로드돼도 서버에 접속하지 않는다. 사용자가 시작 화면에서 직접 연결하거나 기존 설정을 선택해야 한다. 해제 후 다시 연결할 때도 같은 함수를 호출한다. **최근 설정 → 연결**을 누르면 태그를 대조하고 모두 일치할 때 수신과 매핑이 이어진다. 저장하지 않은 작업은 **이어서 편집**으로 연다.
- **자동 반영**이 기본이다. 그래픽 확장 시작 시 예제의 `follow_bridge(on_update, get_origin)` 작업을 한 번 등록하고 종료할 때 취소한다. 매핑 완료 버튼이나 별도 그래픽 연동 동작을 기다리지 않는다. 수신 중 태그 하나를 매핑하면 다음 조회에 그 값부터 반영한다. 프로젝트 복원, 매핑 변경과 해제, 재연결도 같은 작업에서 처리한다.
- 수신 상태가 `Live`이고 연결 상태가 `Connected`이면 한 번 갱신할 때 `get_latest_measurements()`를 한 번 호출한다. 출처 하나만 읽으면 `(m.target, m.quantity)`로 찾는다. 예를 들어 `("Stream 1", "Pressure")`인 행에서 `m.value`와 `m.unit`을 꺼낸다. 태그가 수백 개여도 전체를 한 번 읽고 항목별로 찾는다.
- **실측과 해석**을 구분할 때는 `bridge.get_latest_measurements("HYCONIS")`와 `bridge.get_latest_measurements("HYSYS")` 중 선택한 출처만 호출한다. 전환할 때 재접속하거나 구독을 바꾸지 않는다. 선택한 쪽에 없는 값은 다른 출처나 이전 값으로 채우지 않는다. 출처 미지정은 `""`, 전체는 인수 생략이다. 전체를 함께 쓸 때는 `(m.origin, m.target, m.quantity)`로 구분한다. 태그명으로 출처를 추정하지 않는다.
- **공유 센서**가 여러 대상에 연결되면 함수는 대상별로 한 행을 준다. 예를 들어 측정 대상이 `Stream 1; Stream 2`인 센서는 한 번 수신하고 두 행으로 읽는다. 화면의 원본 태그 수와 측정값 수가 다를 수 있다. 그래픽 확장에서 다시 펼치거나 NodeId로 중복 제거하지 않는다.
- **검증**은 행마다 수행한다. `m.status == "Live"`, `m.value is not None`, 예상 단위 일치를 확인한다. 0은 유효하다. 미매핑, 중복, 누락, 품질 이상이면 이전 숫자를 정상값으로 쓰지 않는다. 결과는 매번 교체해 이름이 바뀌거나 해제된 항목이 남지 않게 한다.
- **해제** 요청은 Kit 메인 스레드에서 `bridge.request_disconnect()`를 호출한다. 반환값은 요청 접수 여부다. `get_connection_state()`가 `Disconnected`가 되면 해제가 끝난다. 수신만 중지하면 `Connected`와 `Stopped`가 함께 나타난다. 창을 닫아도 계속 수신한다. 사용자가 해제한 경우와 통신 장애로 재연결 중인 경우를 구분한다.
- 구현을 요청받으면 기존 그래픽 확장의 입력 처리와 종료 코드를 확인하고 연결한다. 그래픽 GUI 배치와 표현 규칙은 미리 정하지 않는다. 별도의 OPC UA 접속, USDA 파일, 그래픽 연동 버튼은 필요 없다.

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
