# OPC UA Data Bridge

OPC UA 서버에서 태그를 받아 설비별로 값과 단위를 표시한다. 예를 들어 `PT101`에 `Stream 1`, `Pressure`, `barG`를 지정하면 **변환 결과**에서 Stream 1의 압력과 단위를 확인할 수 있다.

| 작업 | 다운로드 | 사용 방법 |
|---|---|---|
| Windows PC에서 접속과 매핑을 시험한다 | [Windows Bridge 0.6.0](https://github.com/ljw-8888/opcua-receiver/releases/download/v0.6.0/OPCUA-Data-Bridge.exe) | [화면 따라 하기](docs/windows-bridge.md) · [기능과 빌드](bridge/README.md) |
| Omniverse에서 수신한 값을 설비 화면에 연결한다 | [Kit Bridge 0.7.0](https://github.com/ljw-8888/opcua-receiver/releases/download/v0.7.0/opcua.bridge-0.7.0.zip) | [설치와 사용 순서](docs/kit-bridge.md) · [기능 안내](exts/opcua.bridge/docs/README.md) · [그래픽 연동](exts/opcua.bridge/docs/graphics.md) |

**Omniverse에는 Kit Bridge만 설치한다.** Kit에서 바로 서버에 연결해 태그를 고르고 매핑할 수 있다. Windows에서 미리 작업했다면 저장한 프로젝트 JSON을 Kit에서 열면 된다.

## 서버에 처음 연결할 때

서버 주소와 인증 정보를 준비한다. 시험 서버를 쓴다면 [현재 모드와 태그 경로](#시험-서버에서-태그-찾기)를 확인한다.

| 순서 | Windows Bridge | Kit Bridge |
|---|---|---|
| 연결 | **서버 연결**에서 주소와 보안 설정을 확인하고 **연결** | [확장 설치](#kit-bridge-설치와-연결) 후 **직접 연결 설정**에서 주소와 보안 설정을 확인하고 **연결** |
| 수신 | [수신 태그](docs/windows-bridge.md#수신-목록-만들기)에서 설비 선택 → **하위 태그 조회** → 태그 체크 → **수신 시작** | [수신 태그](docs/kit-bridge.md#수신-목록에-태그-추가하기)에서 같은 순서로 수신 시작 |
| 매핑 | [태그 한 건 직접 입력](docs/windows-bridge.md#압력-한-건-직접-매핑하기) 또는 [Excel로 일괄 입력](docs/windows-bridge.md#여러-태그를-excel로-매핑하기) | [태그 한 건 직접 입력](docs/kit-bridge.md#압력-한-건-직접-매핑하기) 또는 [Excel로 일괄 입력](docs/kit-bridge.md#여러-태그를-excel로-매핑하기) |
| 결과 확인 | **변환 결과**에서 원본 태그별로 값과 단위 확인 | **변환 결과**에서 측정 대상별로 값과 단위 확인 |
| 설정 보관 | [프로젝트 저장](docs/windows-bridge.md#프로젝트-저장하기) | [연결 설정 저장](docs/kit-bridge.md#연결-설정-저장하기) |

## 저장한 설정으로 다시 시작할 때

프로젝트 JSON 한 파일에 서버 주소, 보안 방식, 수신 목록과 매핑이 들어 있다. 계정, 암호와 인증서 경로는 필요한 경우 다시 입력한다.

- [Windows](docs/windows-bridge.md#저장한-프로젝트로-다시-수신하기)에서 **프로젝트 열기 → 연결**을 누른다. 태그가 일치하면 **목록에 추가 → 수신 시작**을 누른다.
- [Kit](docs/kit-bridge.md#기존-설정-불러오기)에서 **기존 설정 불러오기**로 연다. 태그가 모두 일치하면 바로 수신한다. 매핑이 있으면 **변환 결과**가 열린다.

## 매핑 Excel 작성 예

여러 태그를 한꺼번에 입력하려면 **태그 매핑 → 매핑 Excel 만들기**로 양식을 저장한다. 현장 태그 정의서에서 서버 경로와 태그 코드를 대조하고 이 양식에 이름과 단위를 적는다.

| C열 원본 단위 | D열 측정 대상 | E열 측정 항목 | F열 출력 단위 | G열 설명 | H열 데이터 출처 |
|---|---|---|---|---|---|
| barG | Stream 1 | Pressure | | 입구 압력 | HYCONIS |
| barG | Stream 1 | Pressure | | 입구 압력 | HYSYS |
| fraction | Stream 1 | Liquid Fraction | % | 액상 비율 | HYSYS |

- **A·B열**과 **I열부터 마지막 열**까지는 Bridge가 채운 원본 정보다. 서버 경로, 태그 코드, NodeId, Namespace URI 등은 그대로 둔다.
- **C열**이 비었으면 원본 단위를 확인해 적는다. **D·E열**에는 그래픽에서 사용할 이름을 적는다. **F열**을 비우면 원본 단위를 쓴다. 예를 들어 원본이 `fraction`이고 출력이 `%`이면 `0.125`가 `12.5 %`로 바뀐다. **G열**은 선택 사항이다.
- **H열**에는 실측이면 `HYCONIS`, 해석이면 `HYSYS`를 지정한다. 같은 배관의 압력도 출처가 다르면 두 값을 따로 읽을 수 있다. 출처를 구분하지 않는 경우에는 비워 둔다.

Windows에서는 **매핑 Excel 불러오기**, Kit에서는 **작성한 Excel 불러오기**를 누른다. 적용할 행을 체크한 뒤 결과를 확인한다. 다음에도 같은 설정으로 연결하려면 프로젝트를 저장한다.

수신 목록 JSON은 태그만, 매핑 JSON은 규칙만 옮길 때 쓴다. 조회 목록과 변환 결과를 내보낸 Excel은 확인용이다. 파일별 메뉴는 [Windows](bridge/README.md#파일별-용도)와 [Kit](exts/opcua.bridge/docs/README.md#파일별-용도)에서 확인한다.

## 시험 서버에서 태그 찾기

시험 서버 주소는 `opc.tcp://218.52.73.150:4840`이다. 보안 정책은 `None`, 사용자 인증은 `Anonymous`를 선택한다. 서버는 한 번에 한 모드로 동작한다. **수신 태그 → Objects** 아래에 보이는 폴더에 맞춰 진행한다.

사용 가이드의 화면은 별도 연습용 서버에서 촬영했다. 화면 속 `PT101` 대신 아래 경로에서 태그를 고른다.

| 시험 서버 모드 | 태그를 찾는 경로 |
|---|---|
| Plant Tags | **Objects → DCS → 하위 태그 조회**. 서버 경로에서 HYCONIS 실측과 HYSYS 해석을 구분한다. 같은 설비의 압력도 출처에 따라 값이 다르다. |
| Equipment Code | **Objects → D07 → 하위 태그 조회**. [태그 정의서](translator/test-server/OPCUA_태그_정의서.xlsx)에서 경로와 코드를 함께 찾는다. |
| Telemetry | **Objects → Telemetry**에서 `Stream/1/Pressure`를 고른다. |

### 압력 한 건 확인하기

`D07`이 보이면 `C31 → R042` 아래의 `X17`(NodeId `i=32041`)을 체크한다. 다른 설비에도 `X17`이 있으므로 경로를 확인한다.

1. **수신 시작**을 누른다. **수신 태그**에서 선택한 태그의 값이 들어오고 품질이 `Good`인지 본다.
2. **태그 매핑**에서 해당 행을 누른다. 측정 대상은 `Stream 1`, 측정 항목은 `Pressure`, 원본 단위는 `barG`로 입력한다. 출처는 기본값(Windows의 **출처 미지정**, Kit의 **미지정**)으로 두고 **매핑 적용**을 누른다.
3. **변환 결과**에서 `Stream 1 Pressure`를 검색한다. 행을 눌러 원본값과 압력이 같고 단위가 `barG`인지 확인한다.

`DCS`나 `Telemetry`가 보이면 그 모드에서 압력 태그를 선택하고 해당 태그의 정의에 맞춰 같은 순서로 확인한다. 서버 모드가 바뀌면 이전 프로젝트의 태그가 **미조회**로 나올 수 있다.

<a id="2-omniverse에서-수신시각화"></a>

## Omniverse에서 수신·시각화

<a id="omniverse-kit에서-시작하기"></a>

### Kit Bridge 설치와 연결

[Kit Bridge ZIP](https://github.com/ljw-8888/opcua-receiver/releases/download/v0.7.0/opcua.bridge-0.7.0.zip)을 풀고 **Window → Extensions → 설정 → Extension Search Paths**에 압축을 푼 폴더 안의 `exts`를 추가한다. 목록에서 `opcua.bridge`를 검색해 **OPC UA Data Bridge**를 켜고 **Window → OPC UA Data Bridge**를 연다.

Bridge 창에서 **직접 연결 설정** 또는 **기존 설정 불러오기**를 선택한다. **변환 결과**에 값이 보이면 Kit에서 수신과 매핑을 확인한 것이다. [Kit 화면 따라 하기](docs/kit-bridge.md)

### 그래픽 확장에서 측정값 읽기

플랜트 화면의 **OPC UA 연결**, **연결 해제** 버튼과 상태 표시는 그래픽 확장에서 구현한다. Bridge에서 `PT101`을 `HYCONIS / Stream 1 / Pressure`로 매핑했다면 그래픽 확장은 이 세 이름으로 행을 찾아 해당 배관의 압력 표시에 연결한다.

그래픽 확장의 `extension.toml`에서 `[dependencies]`에 `"opcua.bridge" = {}`를 추가한다. Python에서는 다음과 같이 불러온다.

```python
import opcua_bridge

rows = opcua_bridge.get_latest_measurements()
```

Kit를 시작할 때는 확장만 로드한다. **OPC UA 연결**을 누르면 `opcua_bridge.show_settings()`로 설정 창을 연다. **연결 해제**는 `opcua_bridge.request_disconnect()`를 호출한다.

그래픽 확장이 시작될 때 [갱신 작업을 한 번 등록](exts/opcua.bridge/docs/graphics.md#매핑-후-자동-반영)한다. 사용자가 압력을 매핑하면 다음 조회부터 화면에 값이 들어온다. 별도 연동 버튼이나 파일 저장 절차는 없다.

| 읽을 값 | 같은 Kit 앱에서 호출할 함수 |
|---|---|
| HYCONIS 실측 | `opcua_bridge.get_latest_measurements("HYCONIS")` |
| HYSYS 해석 | `opcua_bridge.get_latest_measurements("HYSYS")` |
| 전체 측정값 | `opcua_bridge.get_latest_measurements()` |
| 출처 미지정 | `opcua_bridge.get_latest_measurements("")` |

위의 `D07` 압력 예제는 출처가 미지정이므로 `get_latest_measurements("")`로 읽는다. 한 출처만 조회했다면 `("Stream 1", "Pressure")`처럼 대상과 항목으로 찾는다. 전체 목록에서는 `(m.origin, m.target, m.quantity)`로 구분한다. [연결·해제와 측정값 자동 반영 예제](exts/opcua.bridge/docs/graphics.md)

Kit에서 수신을 시작한 뒤 Script Editor에서 [측정값 확인 스크립트](kit-tools/check_running_bridge.py)를 실행하면 5초간 측정값 수와 상태별 개수가 표시된다. Bridge 창을 숨긴 상태에서도 확인할 수 있다.

### 현장 서버에 연결한 뒤 확인할 것

대표 설비 하나에서 실측과 해석 태그를 각각 골라 서버 경로, Namespace URI, NodeId, 자료형, 단위를 태그 정의서와 대조한다. 실측과 해석을 함께 쓴다면 **변환 결과 → 실측 · 해석 비교**에서 두 출처의 값이 맞는지 확인한다. 시험 서버와 현장 서버의 태그 경로, 이름, 단위는 다를 수 있다.

<a id="데스크톱-수신기-실행"></a>
<a id="1-데스크톱-수신기로-opc-ua-연결-테스트"></a>
<a id="데스크톱-수신기로-opc-ua-연결-테스트"></a>
<a id="windows-데스크톱-실행"></a>
<a id="asyncua-rebuild"></a>
<a id="테스트와-빌드"></a>
<a id="데스크톱-소스-실행-및-빌드"></a>

<details>
<summary>참고 자료 · 원본 파일 저장과 USDA 검토</summary>

Windows Bridge와 Kit Bridge는 측정값을 메모리에서 갱신한다. **변환 결과**에서 Excel로 내보내면 그 시점의 값만 저장된다.

- 원본값을 주기적으로 Excel이나 USDA에 기록하려면 [Windows 수신기](opcua-test/receiver-guide.md)를 사용한다. [수신기 빌드 방법](opcua-test/receiver-guide.md#수신기-빌드)
- 저장한 USDA에서 원본값과 변환 결과를 대조하려면 [Windows Translator](translator/README.md)를 사용한다. [USDA 데이터 형식](opcua-test/usda-format.md)

</details>

기존 Kit 프로젝트에 연동할 경우 [개발 및 검증 지침](AGENTS.md)을 참고한다.

## 라이선스

통신 라이브러리의 소스와 라이선스는 [Windows Bridge 배포 페이지](https://github.com/ljw-8888/opcua-receiver/releases/tag/v0.6.0)와 [Kit Bridge 배포 페이지](https://github.com/ljw-8888/opcua-receiver/releases/tag/v0.7.0)에서 받을 수 있다. [Windows Bridge 사용 고지](licenses/bridge-asyncua-NOTICE.txt)

수신기에 포함한 `asyncua 2.1.0`의 라이선스는 LGPL v3 이상이다. [사용 고지](licenses/asyncua-NOTICE.txt) · [LGPL v3](licenses/LGPL-3.0.txt) · [GPL v3](licenses/GPL-3.0.txt) · [글꼴 라이선스](opcua-test/fonts/LICENSE.txt)
