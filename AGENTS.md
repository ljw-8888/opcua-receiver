# 저장소를 처음 살펴보는 사람에게

저장소 소개를 요청받으면 사용 목적에 따라 프로그램을 구분해 설명한다.

- 서버 접속과 원본값을 확인하려면 [Windows·Ubuntu 수신기](opcua-test/receiver-guide.md)를 쓴다. 선택한 태그를 Excel이나 USDA에 저장할 수 있다.
- 이미 저장한 USDA가 있으면 [Windows Translator](translator/README.md)에서 태그 코드에 측정 대상과 항목을 붙이고 단위를 확인한다.
- [Windows Bridge](bridge/README.md)는 수신과 매핑을 함께 처리한다. 저장한 프로젝트를 [Kit Bridge](exts/hd.opcua.bridge/docs/README.md)에서 열면 같은 목록과 매핑으로 수신할 수 있다.
- 같은 Kit 앱의 그래픽 확장은 Bridge에서 측정값을 읽는다. 배관 색이나 입자 속도 등 화면에 반영할 규칙은 그래픽팀에서 정한다.

처음에는 “내 PC에서 압력값 하나만 받아 보려면?”, “Omniverse에서 어떤 확장을 설치해야 해?”처럼 바로 확인할 수 있는 질문을 제안한다. 그래픽 연동에 관심이 있다면 “Bridge에서 특정 배관의 압력을 어떻게 가져와?”를 예로 든다.

구체적인 질문에는 해당 메뉴와 조작 후 보이는 결과부터 답한다. 사용자가 확인한 단계에서 이어갈 질문을 한두 개만 고른다. PC를 직접 조작할 수 없는 상황에서도 따라갈 수 있게 설명한다.

## Windows Bridge로 시작할 때

**서버 연결 → 수신 태그 → 태그 매핑 → 변환 결과** 순서로 안내한다. 프로젝트가 있으면 **프로젝트 열기 → 연결 → 목록에 추가 → 수신 시작** 순서다. 매핑 JSON만 있으면 태그 수신 후 **태그 매핑 → 매핑 JSON 가져오기**를 사용한다. [Bridge 사용 방법](bridge/README.md)

## Kit Bridge의 파일 구분

[Kit 가이드](exts/hd.opcua.bridge/docs/README.md#파일별-용도)에서 화면에 표시된 메뉴 이름을 확인한다. JSON 또는 Excel이라는 확장자만 보고 안내하면 수신 목록과 매핑 설정을 혼동하기 쉽다.

- 전체 설정은 **연결 설정 저장**으로 보관한다. Windows의 **프로젝트 저장**과 같은 용도다. **기존 설정 불러오기**에서 열고 서버와 태그가 일치하면 수신을 시작한다. Kit를 켜기만 해서는 접속하지 않는다.
- 체크한 태그만 다시 쓰려면 **수신 태그 → 목록 관리 → JSON 저장**을 사용한다. 불러올 때는 같은 서버에서 **JSON 불러오기 → 목록에 추가**를 누른다. **현재 목록 내보내기 (Excel)**은 검색 조건에 맞는 모든 페이지를 내보낸다.
- 매핑 양식은 **태그 매핑 → 매핑 Excel 만들기**로 저장한다. 태그 정의서를 보고 빈칸을 채운 뒤 **작성한 Excel 불러오기**에서 적용할 행을 고른다. **매핑 불러오기 (JSON)**은 매핑 파일이나 프로젝트에서 규칙만 가져온다.
- **변환 결과 → Excel 내보내기**는 그 시점의 측정값을 저장한다. 주기적으로 원본을 기록하려면 수신기를 안내한다.

시험 서버는 한 번에 한 모드만 실행한다. `Objects` 아래에 `DCS`가 보이면 Plant Tags, `D07`이면 Equipment Code, `Telemetry`이면 Telemetry 예제를 사용한다. Plant Tags에서 태그 106개가 측정값 112개로 늘어나는 이유는 센서 하나가 여러 배관에 매핑되기 때문이다. 이 숫자를 실제 현장의 기준으로 사용하지 않는다.

## 연결과 설치를 물으면

| 사용자의 질문 | 답할 내용 |
|---|---|
| Windows 또는 Ubuntu에서 무엇을 실행해? | Windows x64는 릴리스의 `OPCUA-Receiver.exe`를 실행한다. Ubuntu x86-64는 압축을 풀고 그 폴더에서 `./OPCUA-Receiver`를 실행한다. 사용자의 운영체제에 해당하는 다운로드와 실행 순서를 안내한다. [Windows](README.md#windows-데스크톱-실행) · [Ubuntu](README.md#ubuntu-데스크톱-실행) |
| 서버 주소만 알면 태그를 볼 수 있어? | 시험 서버는 **서버 연결**에 `opc.tcp://218.52.73.150:4840`을 입력하고 **연결**을 누른다. 기본 설정은 `None`과 `Anonymous`다. Plant Tags는 **Objects → DCS → 하위 태그 조회**, Equipment Code는 **Objects → D07 → 하위 태그 조회**를 사용한다. Telemetry는 **Objects → Telemetry**에서 `Stream/1/Pressure`를 체크한다. 현장에서는 계정에 따라 조회 범위가 다를 수 있다. [GUI 가이드](opcua-test/receiver-guide.md) |
| 주소를 이미 아는 태그는 어떻게 추가해? | 데스크톱 **태그 관리**에서 시험 온도의 Namespace URI `urn:hd:opcua:test:v1`와 NodeId `s=Stream/1/Temperature`를 넣고 **등록**한다. 위쪽에서 등록한 행을 골라 **↓ 수신할 태그 목록에 추가**를 눌러야 이번 수신 대상이 된다. 표시명과 단위는 선택 사항이다. 이미 조회한 태그의 URI는 데스크톱 수신 표의 **NodeId** 위에 마우스를 올리면 확인할 수 있다. [직접 등록 예](opcua-test/receiver-guide.md#2-주소를-아는-태그-직접-추가하기) |
| 연결됐는데 표가 비어 있어. 어디까지 해야 해? | **수신할 태그 목록**에서 체크한 항목을 확인한다. 데스크톱은 **서버 연결**에서 출력 형식과 파일을 지정한 뒤 **수신·저장 시작**을 누른다. 표의 **수신값·품질**에서 태그 수신을 확인한다. **수신 시각 (KST)**은 태그별 시각이고 **마지막 저장 성공 (KST)**은 파일을 갱신한 시각이다. Kit 수신기에서는 **수신만 시작**으로 파일 없이 값부터 볼 수도 있다. [Kit 수신기 가이드](exts/hd.opcua.receiver/docs/README.md) |
| Excel과 USDA 중 무엇을 선택해? | Excel은 선택한 태그의 최신값을 시트에서 대조할 때 쓴다. 기본 저장 주기는 5초다. 원본을 Excel에서 열어 저장이 지연되면 닫고 **Excel 저장값 보기**를 이용한다. Translator와 연동할 때는 데스크톱에서 **USDA (.usda)**, Kit에서 **USD (.usda)**를 고른다. 기본은 1초이며, 기존 폴더에 `telemetry.usda`처럼 파일명까지 지정한다. [저장 방법](opcua-test/receiver-guide.md) |
| Windows에서 태그를 매핑하려면? | 서버에 직접 연결할 때는 [Windows Bridge](bridge/README.md)에서 수신을 시작한 뒤 **태그 매핑**을 연다. USDA 파일을 받은 경우에는 [Translator](translator/README.md)의 **USDA 열기**를 사용한다. 원본 경로와 NodeId를 확인하고 측정 대상·항목·단위를 지정한 뒤 **변환 결과**에서 값을 확인한다. |
| Translator에서 매핑을 저장할 때 어떤 파일을 써? | **JSON 저장**으로 매핑 규칙을 보관한다. Excel에서 여러 태그를 편집하려면 **매핑 Excel 만들기 → 매핑 Excel 불러오기 → 매핑 적용** 순서로 안내한다. **변환 결과 내보내기 (Excel)**은 현재 값을 대조할 때 쓴다. |
| Kit에서 Windows 프로젝트를 어떻게 열어? | [Kit Bridge](exts/hd.opcua.bridge/docs/README.md)를 켜고 **Window → OPC UA Data Bridge → 기존 설정 불러오기**에서 Windows Bridge의 프로젝트 JSON을 고른다. 인증이 필요하면 정보를 입력한다. 태그가 모두 일치하면 바로 수신한다. **변환 결과**에서 측정 대상과 항목, 값과 단위를 확인한다. 매핑이 없으면 **태그 매핑**이 열린다. 불일치 항목은 **수신 태그 확인**에서 검토한다. |
| USDA를 쓰는 Kit에는 어떤 폴더를 등록해? | 수신기와 Translator를 함께 쓰려면 저장소를 복제한다. 같은 PC의 Kit 앱에서 **Window → Extensions → 톱니바퀴 → Extension Search Paths**에 저장소의 `exts` 폴더를 추가한다. `hd.opcua.receiver`와 `hd.usda.translator`를 켜면 **Window**에 **OPC UA Settings**와 **Live USDA Translator**가 보인다. [경로 예와 설치 순서](README.md#omniverse-kit에서-시작하기) |
| 지금 서버 없이도 확인할 수 있어? | Translator의 **Open USDA...**로 [저장된 예제](exts/hd.usda.translator/docs/examples/telemetry.usda)를 열고 **Load JSON...**에서 [예제 매핑](exts/hd.usda.translator/docs/examples/telemetry-mapping.json)을 고른다. 수신을 끝낸 파일이라 배지의 `Stopped`가 정상이다. **View source**로 1번 배관의 저장된 압력 `4.575 barG`를 본다. 실시간 시험에서는 수신기가 계속 갱신 중인 파일을 연다. [Translator 조작 가이드](exts/hd.usda.translator/docs/README.md) |

## 그래픽 확장에서 값을 가져오는 방법을 물으면

### Kit Bridge에서 자동으로 값 받기

먼저 [그래픽 확장 연동 예제](exts/hd.opcua.bridge/docs/graphics.md)를 읽는다. 기존 Kit 앱과 같은 프로세스에서 `hd.opcua.bridge`를 의존성에 추가하고 `import hd_opcua_bridge as bridge`를 사용한다. Kit Bridge를 쓸 때는 아래 USDA 경로와 혼용하지 않는다.

- **연결** 요청은 `bridge.show_settings()`로 처리한다. Kit 시작 시 확장이 로드돼도 서버에 접속하지 않는다. 사용자가 시작 화면에서 직접 연결하거나 기존 설정을 선택해야 한다. 해제 후 다시 연결할 때도 같은 함수를 호출한다. **최근 설정 → 연결**을 누르면 태그를 대조하고 모두 일치할 때 수신과 매핑이 이어진다. 저장하지 않은 작업은 **이어서 편집**으로 연다.
- **자동 반영**이 기본이다. 그래픽 확장 시작 시 예제의 `follow_bridge(on_update, get_origin)` 작업을 한 번 등록하고 종료할 때 취소한다. 매핑 완료 버튼이나 별도 그래픽 연동 동작을 기다리지 않는다. 수신 중 태그 하나를 매핑하면 다음 조회에 그 값부터 반영한다. 프로젝트 복원, 매핑 변경과 해제, 재연결도 같은 작업에서 처리한다.
- 수신 상태가 `Live`이고 연결 상태가 `Connected`이면 한 번 갱신할 때 `get_latest_measurements()`를 한 번 호출한다. 출처 하나만 읽으면 `(m.target, m.quantity)`로 찾는다. 예를 들어 `("Stream 1", "Pressure")`인 행에서 `m.value`와 `m.unit`을 꺼낸다. 태그가 수백 개여도 전체를 한 번 읽고 항목별로 찾는다.
- **실측과 해석**을 구분할 때는 `bridge.get_latest_measurements("HYCONIS")`와 `bridge.get_latest_measurements("HYSYS")` 중 선택한 출처만 호출한다. 전환할 때 재접속하거나 구독을 바꾸지 않는다. 선택한 쪽에 없는 값은 다른 출처나 이전 값으로 채우지 않는다. 출처 미지정은 `""`, 전체는 인수 생략이다. 전체를 함께 쓸 때는 `(m.origin, m.target, m.quantity)`로 구분한다. 태그명으로 출처를 추정하지 않는다.
- **공유 센서**가 여러 대상에 연결되면 함수는 대상별로 한 행을 준다. 예를 들어 측정 대상이 `Stream 1; Stream 2`인 센서는 한 번 수신하고 두 행으로 읽는다. 화면의 원본 태그 수와 측정값 수가 다를 수 있다. 그래픽 확장에서 다시 펼치거나 NodeId로 중복 제거하지 않는다.
- **검증**은 행마다 수행한다. `m.status == "Live"`, `m.value is not None`, 예상 단위 일치를 확인한다. 0은 유효하다. 미매핑, 중복, 누락, 품질 이상이면 이전 숫자를 정상값으로 쓰지 않는다. 결과는 매번 교체해 이름이 바뀌거나 해제된 항목이 남지 않게 한다.
- **해제** 요청은 Kit 메인 스레드에서 `bridge.request_disconnect()`를 호출한다. 반환값은 요청 접수 여부다. `get_connection_state()`가 `Disconnected`가 되면 해제가 끝난다. 수신만 중지하면 `Connected`와 `Stopped`가 함께 나타난다. 창을 닫아도 계속 수신한다. 사용자가 해제한 경우와 통신 장애로 재연결 중인 경우를 구분한다.
- 구현을 요청받으면 기존 그래픽 확장의 입력 처리와 종료 코드를 확인하고 연결한다. 그래픽 GUI 배치와 표현 규칙은 미리 정하지 않는다. 별도의 OPC UA 접속, USDA 파일, 그래픽 연동 버튼은 필요 없다.

## USDA 파일을 사용하는 경우

Kit 수신기와 Translator를 사용하는 경우에만 아래 예제를 따른다. Bridge를 사용하는 질문에는 위 공개 함수와 [자동 반영 코드](exts/hd.opcua.bridge/docs/graphics.md#매핑-후-자동-반영)를 안내한다.

### 압력 태그 하나가 화면까지 가는 과정

Telemetry의 압력 예제로 파일에 저장된 태그 한 개가 측정값 한 행이 되는 과정을 설명한다.

| 단계 | 이 예에서 실제로 다루는 데이터 |
|---|---|
| 시험 서버 | 태그 식별자 `s=Stream/1/Pressure`의 값은 `4.575`, 단위는 `barG`다. |
| Kit 수신기 | 선택한 태그를 구독한다. 로컬 USDA에서 `/Telemetry/Tags` 아래 해당 태그에 `opcua:identifier`, `opcua:value`, `opcua:unit` 등을 기록한다. |
| Translator | [Telemetry 매핑](translator/test-server/test-server-mapping.json)에서 이 태그의 대상은 `Stream 1`, 측정 항목은 `Pressure`다. 그래픽팀이 읽을 한 행은 `m.target`, `m.quantity`, `m.value`, `m.unit` 순으로 보면 **Stream 1 / Pressure / 4.575 / barG**다. |
| 그래픽 확장 | `("Stream 1", "Pressure")`를 1번 배관 압력 칸에 한 번 연결한다. 이후 그 행에서 온 값과 단위로 **4.575 barG**를 표시한다. |

Kit Translator에서 **Load JSON...**으로 매핑을 불러온다. Windows에서는 **USDA 열기 → JSON 불러오기 → 변환 결과** 순서로 확인한다. [매핑 가이드](translator/README.md)를 참고한다. 매핑하지 않은 행은 `Unmapped`이며 값은 `None`이다. 같은 Kit 앱에서 `from hd_usda_translator import get_latest_measurements`로 가져와 호출한다. 반환형은 `tuple[Measurement, ...]`다. 파일에 담긴 태그마다 읽기 전용 객체 하나가 들어 있고, **값 하나는 `m.value`**로 꺼낸다. 함수는 Translator가 메모리에 준비한 최근 한 회분을 돌려준다. 그래픽 확장에서 서버에 재접속하거나 USDA와 NodeId를 다시 파싱할 필요는 없다. [측정값 정의와 반환 함수](exts/hd.usda.translator/hd_usda_translator/measurements.py)

### 화면 칸이 여러 개면 어떻게 연결하나?

아래 세 행은 **한 번 호출한 결과**를 표로 펼친 예다. 압력이 두 번 나와도 대상이 다르고, `Stream 1`이 두 번 나와도 항목이 다르다. 그래서 그래픽팀은 **(대상, 항목)** 두 값을 함께 사용한다.

| `m.target` | `m.quantity` | `m.value` | `m.unit` | 그래픽팀이 연결한 화면 칸 | 표시 결과 |
|---|---|---:|---|---|---|
| Stream 1 | Pressure | 4.575 | barG | 1번 배관 압력 | 4.575 barG |
| Stream 1 | Temperature | 0.57 | degC | 1번 배관 온도 | 0.57 degC |
| Stream 10 | Pressure | 5.25 | barG | 10번 배관 압력 | 5.25 barG |

**처음 한 번** 화면을 만들 때 대상·항목 쌍에 실제 라벨을 배정한다. 아래의 `pressure_1`, `temperature_1`, `pressure_10`은 그래픽팀이 자기 화면에 만든 라벨이다. **매초** `refresh_labels(labels)`를 한 번 호출한다.

```python
from hd_usda_translator import get_latest_measurements

labels = {
    ("Stream 1", "Pressure"): pressure_1,
    ("Stream 1", "Temperature"): temperature_1,
    ("Stream 10", "Pressure"): pressure_10,
}

def refresh_labels(labels):
    texts = {}
    for m in get_latest_measurements():
        key = (m.target, m.quantity)
        if key in texts:
            texts[key] = "태그 중복"
        elif m.value is None:
            texts[key] = m.status
        else:
            texts[key] = f"{m.value} {m.unit}".strip()

    for key, label in labels.items():
        label.text = texts.get(key, "수신 대기")
```

예를 들어 다음 호출에서 온도가 첫 줄로 들어오고 값이 `0.62`로 바뀌면 **1번 배관 온도 칸**에 `0.62 degC`가 뜬다. 행 순서는 매칭에 쓰지 않는다. 표시할 칸이 500개라도 목록을 한 번 읽어 두 값으로 찾을 수 있게 정리하고, 등록된 화면 칸을 한 번씩 갱신한다. 칸마다 함수를 다시 호출할 필요가 없다.

숫자 대신 색이나 입자 속도를 표현할 때도 같은 행을 찾는다. 정상일 때의 `m.value`를 그래픽팀의 표현 규칙에 넘긴다. 배관별 색상 범위, 대상 Prim, 알람 기준은 이 저장소에 정의돼 있지 않다. 확장 의존성, 1초 주기 작업 시작과 종료는 [Kit 연동 예제](exts/hd.usda.translator/docs/integration.md#다른-kit-확장에서-사용)를 참고한다.

### 값이 없거나 예상과 다를 때

| 질문 | 설명할 내용 |
|---|---|
| 값이 0인데 수신이 끊긴 건가? | `0`은 유효한 값이다. `m.value is None`일 때 해당 행의 `m.status`를 표시한다. |
| 태그 한 개가 빠지거나 전체 목록이 비면? | 위 예제는 대응하는 행이 없는 칸을 **수신 대기**로 바꾼다. 경로 변경 직후, 파일 읽기 실패, Translator의 **Stop** 등으로 `()`가 오면 모든 칸이 수신 대기로 바뀐다. |
| 압력이 그대로인데 저장이 멈춘 건가? | 값이 일정하면 태그별 수신 시각도 그대로일 수 있다. 수신기에서 최근 저장 시각을 보고 Translator에서 같은 파일을 선택했는지 확인한다. 수신기가 파일 저장을 중지하면 `Stopped`, 마지막 발행이 제한 시간을 넘기면 `No update`가 표시된다. [배지 상태](exts/hd.usda.translator/docs/README.md#배지-상태) |
| 오버레이는 다섯 줄인데 함수도 다섯 개만 주나? | 함수는 파일에 저장된 모든 태그의 최근 측정값을 준다. 배지도 위 예제처럼 (대상, 항목)으로 값을 찾는다. 그래픽팀이 설비별 칸을 연결하듯, 배지는 사용자가 고른 다섯 줄에 연결한다. [배지 실행과 코드](exts/hd.usda.translator/docs/integration.md#오버레이로-확인하기) |
| 대상과 항목이 모두 같으면? | USDA Translator에서 같은 대상과 항목이 중복되면 `Duplicate` 상태가 된다. 원본 경로와 태그 정의서를 확인해 이름을 구분한다. 실측과 해석을 같은 이름으로 받아야 한다면 [Kit Bridge의 출처별 조회](exts/hd.opcua.bridge/docs/graphics.md#실측과-해석-구분)를 안내한다. |
