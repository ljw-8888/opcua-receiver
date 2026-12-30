# OPC UA Data Bridge

OPC UA 서버에서 태그를 받아 `Stream 1 / Pressure`처럼 설비와 측정 항목으로 매핑한다. Windows에서 연결과 매핑을 시험한 뒤 프로젝트 JSON을 Kit에서 그대로 열 수 있다. Kit에서 바로 설정해도 된다.

| 사용 환경 | 프로그램 | 사용 방법 |
|---|---|---|
| Windows에서 서버 연결, 태그 수신, 매핑과 변환 결과 확인 | [Windows Bridge 다운로드](https://github.com/ljw-8888/opcua-receiver/releases/download/v0.6.0/OPCUA-Data-Bridge.exe) | [Windows 화면 따라 하기](docs/windows-bridge.md) · [기능 안내](bridge/README.md) |
| Omniverse에서 실시간 측정값을 받아 설비 화면에 표시 | [Kit Bridge 다운로드](https://github.com/ljw-8888/opcua-receiver/releases/download/v0.7.0/opcua.bridge-0.7.0.zip) | [Kit 화면 따라 하기](docs/kit-bridge.md) · [설치와 기능](exts/opcua.bridge/docs/README.md) · [그래픽 확장 연동](exts/opcua.bridge/docs/graphics.md) |

두 프로그램 모두 서버에서 태그를 골라 수신 목록에 추가하고 직접 매핑할 수 있다. 저장한 프로젝트가 있다면 [Windows에서 다시 열기](docs/windows-bridge.md#저장한-프로젝트로-다시-수신하기) 또는 [Kit에서 기존 설정 불러오기](docs/kit-bridge.md#기존-설정-불러오기)로 시작한다.

**Omniverse Kit에는 OPC UA Data Bridge(`opcua.bridge`)만 설치한다.** 이전 확장인 OPC UA Receiver와 Live USDA Translator는 사용하지 않는다. Windows 프로그램을 함께 실행하거나 데이터를 USDA 파일로 저장할 필요도 없다.

Windows 수신기와 변환기(USDA Translator)는 서버 연결과 태그 매핑을 각각 시험하기 위해 만들었다. 두 기능을 Windows Bridge에 통합해 검증한 뒤 Kit Bridge로 옮겼다.

## Windows Bridge에서 수신과 매핑

1. Windows x64에서 `OPCUA-Data-Bridge.exe`를 실행한다. **서버 연결**에서 담당자가 알려 준 Endpoint URL과 보안 설정을 입력하고 **연결**을 누른다.
2. **수신 태그**에서 설비를 고르고 **하위 태그 조회**를 누른다. 필요한 태그를 체크하고 **수신 시작**을 누른다. 수신값과 품질을 확인한다.
3. **태그 매핑 → 매핑 Excel 만들기**를 누르고 파일을 저장한다. 수신 목록에 있는 태그가 한 행씩 들어간다. 같은 태그 코드가 여러 설비에 쓰이면 서버 경로와 NodeId로 구분한다.
4. 현장 태그 정의서를 참고해 [매핑 Excel](#매핑-excel-작성-예)을 작성하고 저장한다. **매핑 Excel 불러오기**에서 원본과 대조한 뒤 반영할 행을 체크하고 **매핑 적용**을 누른다.
5. **변환 결과**에서 측정값과 단위를 확인한다. Kit에 설정을 옮기려면 **프로젝트 저장**으로 만든 JSON을 Kit가 실행되는 PC에 복사한다.

### 매핑 Excel 작성 예

| C열 원본 단위 | D열 측정 대상 | E열 측정 항목 | F열 출력 단위 | G열 설명 | H열 데이터 출처 |
|---|---|---|---|---|---|
| barG | Stream 1 | Pressure | | 입구 압력 | HYCONIS |
| barG | Stream 1 | Pressure | | 입구 압력 | HYSYS |
| fraction | Stream 1 | Liquid Fraction | % | 액상 비율 | HYSYS |

- **A·B열과 I열 이후**는 Bridge가 채운 원본 정보다. 서버 경로, 태그 코드, NodeId, Namespace URI 등은 그대로 둔다.
- **C열**이 비었으면 원본 단위를 확인해 적는다. **D·E열**에는 그래픽에서 사용할 이름을 적는다. **F열**을 비우면 원본 단위를 쓴다. 예를 들어 원본이 `fraction`이고 출력이 `%`이면 `0.125`가 `12.5 %`로 바뀐다. **G열**은 선택 사항이다.
- **H열**에는 실측이면 `HYCONIS`, 해석이면 `HYSYS`를 지정한다. 같은 배관의 압력도 출처가 다르면 두 값을 따로 읽을 수 있다. 출처를 구분하지 않는 경우에는 비워 둔다.

**매핑 Excel 만들기**로 저장한 파일에 작성한다. 현장 태그 정의서, 조회 목록 Excel, 변환 결과 Excel은 매핑 양식으로 쓸 수 없다.

Bridge는 수신한 값을 메모리에서 변환한다. 프로젝트 JSON에는 서버 주소, 보안 설정, 수신 목록과 매핑이 들어 있다. 계정, 암호, 인증서 경로는 따로 입력한다. 측정값을 파일로 남기려면 **변환 결과 내보내기 (Excel)**을 사용한다. [Windows Bridge 빌드 방법](bridge/README.md#실행과-빌드)

### 시험 서버에서 태그 찾기

시험 서버 주소는 `opc.tcp://218.52.73.150:4840`이다. 보안 정책은 `None`, 사용자 인증은 `Anonymous`를 사용한다. 연결한 뒤 **Objects** 아래에 보이는 폴더에 따라 태그를 고른다.

| 시험 서버 모드 | 태그를 찾는 경로 |
|---|---|
| Plant Tags | **Objects → DCS → 하위 태그 조회**. 서버 경로를 보고 HYCONIS 실측과 HYSYS 해석을 구분한다. |
| Equipment Code | **Objects → D07 → 하위 태그 조회**. 같은 코드가 여러 설비에 있으므로 경로와 NodeId를 함께 확인한다. |
| Telemetry | **Objects → Telemetry**. 예를 들어 `Stream/1/Pressure`를 체크한다. |

<a id="2-omniverse에서-수신시각화"></a>

## Omniverse에서 수신·시각화

<a id="omniverse-kit에서-시작하기"></a>

### Kit Bridge 설치와 연결

[Kit Bridge ZIP](https://github.com/ljw-8888/opcua-receiver/releases/download/v0.7.0/opcua.bridge-0.7.0.zip)을 풀고 **Window → Extensions → 설정 → Extension Search Paths**에 압축을 푼 폴더 안의 `exts`를 추가한다. 목록에서 `opcua.bridge`를 검색해 **OPC UA Data Bridge**를 켜고 **Window → OPC UA Data Bridge**를 연다.

- **직접 연결 설정**을 선택하면 Kit에서도 태그를 조회하고 수신할 수 있다. **태그 매핑 → 매핑 Excel 만들기**로 위와 같은 양식을 저장한다. 작성한 파일은 **작성한 Excel 불러오기**에서 열어 적용한다. **변환 결과**를 확인하고 **연결 설정 저장**을 누른다.
- **기존 설정 불러오기**에서 Windows Bridge 또는 Kit의 프로젝트 JSON을 선택한다. 인증이 필요하면 정보를 입력한다. 태그가 모두 일치하면 수신이 시작되고, 매핑된 태그가 있으면 **변환 결과**가 열린다. [Kit Bridge 사용 방법](exts/opcua.bridge/docs/README.md)

### 그래픽 확장에서 측정값 읽기

그래픽 확장의 `extension.toml`에서 `[dependencies]`에 `"opcua.bridge" = {}`를 추가한다. Python에서는 다음과 같이 불러온다.

```python
import opcua_bridge

rows = opcua_bridge.get_latest_measurements()
```

그래픽 확장에서 갱신 작업을 한 번 등록해 두면 압력 하나만 매핑해도 다음 조회부터 그 값이 들어온다. 온도를 추가하면 같은 함수가 두 값을 모두 돌려준다.

Kit를 시작하면 Bridge는 연결을 기다린다. 사용자가 **OPC UA 연결**을 누르면 `opcua_bridge.show_settings()`로 시작 화면을 연다. 해제할 때는 `opcua_bridge.request_disconnect()`를 호출한다. 다시 연결할 때는 **최근 설정 → 연결**로 수신 목록과 매핑을 복원할 수 있다. 같은 배관의 실측값과 해석값을 함께 받을 때는 **태그 매핑**에서 데이터 출처를 지정한다.

| 읽을 값 | 같은 Kit 앱에서 호출할 함수 |
|---|---|
| HYCONIS 실측 | `opcua_bridge.get_latest_measurements("HYCONIS")` |
| HYSYS 해석 | `opcua_bridge.get_latest_measurements("HYSYS")` |
| 전체 측정값 | `opcua_bridge.get_latest_measurements()` |

출처를 골랐다면 `("Stream 1", "Pressure")`처럼 대상과 항목으로 찾는다. 전체 목록에서는 `(m.origin, m.target, m.quantity)`로 구분한다. [연결·해제와 측정값 자동 반영 예제](exts/opcua.bridge/docs/graphics.md)

Kit에서 수신을 시작한 뒤 Script Editor에서 [측정값 확인 스크립트](kit-tools/check_running_bridge.py)를 실행하면 5초간 측정값 수와 상태별 개수가 표시된다. Bridge 창을 숨긴 상태에서도 확인할 수 있다.

### 현장 서버에 연결한 뒤 확인할 것

대표 설비 하나에서 실측과 해석 태그를 각각 골라 서버 경로, Namespace URI, NodeId, 자료형, 단위를 태그 정의서와 대조한다. 실측과 해석을 함께 쓴다면 **변환 결과 → 실측 · 해석 비교**에서 두 출처의 값이 맞는지 확인한다. 시험 서버와 현장 서버의 태그 경로, 이름, 단위는 다를 수 있다.

<a id="데스크톱-수신기-실행"></a>
<a id="1-데스크톱-수신기로-opc-ua-연결-테스트"></a>
<a id="데스크톱-수신기로-opc-ua-연결-테스트"></a>
<a id="windows-데스크톱-실행"></a>
<a id="ubuntu-데스크톱-실행"></a>

## 원본 파일을 다루는 경우

다음 두 프로그램은 파일 작업용으로 남겨 두었다. Windows Bridge의 **변환 결과 내보내기 (Excel)**은 내보낸 시점의 측정값 한 회분을 저장한다.

| 작업 | 사용할 도구 |
|---|---|
| 서버에서 받은 원본값을 Excel 또는 USDA에 주기적으로 저장 | [Windows·Ubuntu 수신기](opcua-test/receiver-guide.md) |
| 수신기가 저장한 USDA를 열어 원본값과 매핑 결과 대조 | [Windows용 USDA Translator](translator/README.md) |

<a id="asyncua-rebuild"></a>
<a id="테스트와-빌드"></a>
<a id="데스크톱-소스-실행-및-빌드"></a>

<details>
<summary>파일 저장용 수신기 빌드 방법 (Windows·Ubuntu)</summary>

저장소 전체를 복제한 뒤 `opcua-test` 폴더에서 실행한다. 수신기와 Bridge가 함께 쓰는 코드는 `shared` 폴더에 있다.

#### Windows · PowerShell

```powershell
py -3.12 -m venv .venv
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install -r requirements-receiver.txt
& $python receiver_gui.py
```

실행한 창을 닫고 아래 명령으로 빌드한다. 릴리스에 첨부된 `asyncua` 소스를 사용할 때는 압축을 푼 폴더를 지정해 먼저 `& $python -m pip install --force-reinstall --no-deps "C:\src\asyncua-2.1.0"`를 실행한다.

```powershell
& $python -m pip install PyInstaller==6.22.3
& $python -m PyInstaller --clean --noconfirm --distpath ../dist --workpath ../build receiver.spec
```

#### Ubuntu · 터미널

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-receiver.txt
bash run-receiver.sh
```

실행한 창을 닫고 아래 명령으로 빌드한다. 릴리스에 첨부된 `asyncua` 소스를 사용할 때는 압축을 푼 폴더를 지정해 먼저 `.venv/bin/python -m pip install --force-reinstall --no-deps "/path/to/asyncua-2.1.0"`를 실행한다.

```bash
.venv/bin/python -m pip install PyInstaller==6.22.3
.venv/bin/python -m PyInstaller --clean --noconfirm --distpath ../dist --workpath ../build receiver.spec
tar -czf ../dist/OPCUA-Receiver-Ubuntu-x86_64.tar.gz -C ../dist OPCUA-Receiver -C ../opcua-test install-launcher.sh icons/opcua-receiver.svg
```

GitHub Actions의 **Desktop receiver build**에서도 Windows·Ubuntu 배포본을 만들 수 있다.

</details>

기존 Kit 프로젝트에 연동할 경우 [개발 및 검증 지침(AGENTS.md)](AGENTS.md)을 참고한다.
## 라이선스

통신 라이브러리의 소스와 라이선스는 [Windows Bridge 배포 페이지](https://github.com/ljw-8888/opcua-receiver/releases/tag/v0.6.0)와 [Kit Bridge 배포 페이지](https://github.com/ljw-8888/opcua-receiver/releases/tag/v0.7.0)에서 받을 수 있다. [Windows Bridge 사용 고지](licenses/bridge-asyncua-NOTICE.txt)

수신기에 포함한 `asyncua 2.1.0`의 라이선스는 LGPL v3 이상이다. [사용 고지](licenses/asyncua-NOTICE.txt) · [LGPL v3](licenses/LGPL-3.0.txt) · [GPL v3](licenses/GPL-3.0.txt) · [글꼴 라이선스](opcua-test/fonts/LICENSE.txt)
