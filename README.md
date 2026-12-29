# OPC UA 수신과 Omniverse 연동

OPC UA 서버에서 태그를 골라 수신하고, 설비마다 다른 태그 코드를 `Stream 1 / Pressure`처럼 읽기 쉬운 이름으로 매핑한다. Omniverse에서는 같은 Kit 앱의 그래픽 확장이 Bridge에서 측정값을 읽는다.

| 하려는 작업 | 사용할 프로그램 | 사용법 |
|---|---|---|
| 서버에 접속해 태그를 확인하고 원본값을 Excel이나 USDA로 저장 | [Windows 수신기](#windows-데스크톱-실행) · [Ubuntu 수신기](#ubuntu-데스크톱-실행) | [수신기 GUI 가이드](opcua-test/receiver-guide.md) |
| 저장한 USDA로 매핑과 단위 변환 확인 | [Windows Translator](https://github.com/ljw-8888/opcua-receiver/releases/download/v0.4.0/USDA-Translator.exe) | [USDA 열기와 매핑](translator/README.md) |
| Windows에서 수신과 매핑을 함께 처리하고 Kit에서 쓸 설정 저장 | [Windows Bridge](https://github.com/ljw-8888/opcua-receiver/releases/download/v0.6.0/OPCUA-Data-Bridge.exe) | [수신과 매핑](bridge/README.md) |
| Omniverse에서 실시간 측정값 사용 | [Kit Bridge 0.6.5](https://github.com/ljw-8888/opcua-receiver/releases/download/v0.6.5/hd.opcua.bridge-0.6.5.zip) | [설치와 연결](exts/hd.opcua.bridge/docs/README.md) · [그래픽 확장 연동](exts/hd.opcua.bridge/docs/graphics.md) |

Kit에서 직접 연결할 때는 **Kit Bridge** 하나만 설치한다. 수신기가 저장한 파일을 읽어야 할 때는 [Kit 수신기와 Translator](#수신기와-translator로-usda-파일-연동)를 사용한다.

<a id="데스크톱-수신기-실행"></a>

<a id="1-데스크톱-수신기로-opc-ua-연결-테스트"></a>

## 데스크톱 수신기로 OPC UA 연결 테스트

Windows 또는 Ubuntu에서 수신기를 실행해 서버에 접속하고 태그 값이 들어오는지 확인한다. 선택한 태그의 최신값은 Excel이나 USDA로 저장할 수 있다.

### Windows 데스크톱 실행

Windows x64에서 `OPCUA-Receiver.exe`를 내려받아 실행한다. [Windows 수신기 다운로드](https://github.com/ljw-8888/opcua-receiver/releases/download/v0.4.0/OPCUA-Receiver.exe)

### Ubuntu 데스크톱 실행

배포 파일을 내려받은 폴더에서 압축을 풀고 실행한다. [Ubuntu x86-64 수신기 v0.3.2 다운로드](https://github.com/ljw-8888/opcua-receiver/releases/download/v0.3.2/OPCUA-Receiver-Ubuntu-x86_64.tar.gz)

```bash
mkdir -p opcua-receiver-app
tar -xzf OPCUA-Receiver-Ubuntu-x86_64.tar.gz -C opcua-receiver-app
cd opcua-receiver-app
./OPCUA-Receiver
```

앱 메뉴에 등록하려면 같은 폴더에서 `bash install-launcher.sh`를 실행한다.

### 태그 수신과 저장

1. **서버 연결**에 담당자가 알려 준 Endpoint URL을 입력하고 **연결**을 누른다. 시험 서버 주소는 `opc.tcp://218.52.73.150:4840`이며 보안 정책은 `None`, 사용자 인증은 `Anonymous`다.
2. **연결됨 · 수신 대기**가 뜨면 **서버 항목 → Objects**를 펼친다. 아래 표에서 화면에 보이는 경로를 찾아 태그를 체크한다.
3. **수신할 태그 목록**을 확인한다. 저장 형식과 결과 파일을 지정하고 **수신·저장 시작**을 누른다. 표에 수신값과 품질이 표시되고 **마지막 저장 성공** 시각이 바뀌면 파일을 열어 확인할 수 있다.

| 시험 서버 모드 | 태그를 찾는 경로 |
|---|---|
| Plant Tags | **Objects → DCS → 하위 태그 조회**. 서버 경로를 보고 HYCONIS 실측과 HYSYS 해석을 구분한다. |
| Equipment Code | **Objects → D07 → 하위 태그 조회**. 같은 코드가 여러 설비에 있으므로 경로와 NodeId를 함께 확인한다. |
| Telemetry | **Objects → Telemetry**. 예를 들어 `Stream/1/Pressure`를 체크한다. |

태그 주소를 알고 있다면 **태그 관리**에서 Namespace URI와 NodeId로 [직접 등록](opcua-test/receiver-guide.md#2-주소를-아는-태그-직접-추가하기)할 수 있다. 등록한 행을 선택하고 **↓ 수신할 태그 목록에 추가**를 누른다.

| 저장 형식 | 기본 저장 주기 | 저장 예 |
|---|---|---|
| Excel (`.xlsx`) | 5초 | `telemetry.xlsx`에 태그별 최신값을 기록한다. **Excel 저장값 보기**에서 마지막으로 저장한 시트를 확인할 수 있다. |
| USDA (`.usda`) | 1초 | `telemetry.usda`에 태그별 값·단위·품질·수신 시각을 기록한다. |

연결에 실패하면 **서버 연결 → 진단 기록 저장**을 눌러 오류가 발생한 단계와 오류 코드를 확인한다. [진단 기록 읽는 법](opcua-test/receiver-guide.md#연결이-안-될-때)

[Windows·Ubuntu 수신기 GUI 가이드](opcua-test/receiver-guide.md)

### Windows에서 변환 결과 확인

[Windows Translator 다운로드](https://github.com/ljw-8888/opcua-receiver/releases/download/v0.4.0/USDA-Translator.exe)

수신기가 저장한 USDA를 확인하려면 `USDA-Translator.exe`를 실행하고 **USDA 열기**에서 파일을 고른다. Equipment Code 서버의 D07 태그는 [태그 정의서](translator/test-server/OPCUA_태그_정의서.xlsx)를 참고해 매핑한다. Telemetry 서버는 **JSON 불러오기**에서 [Telemetry 매핑](translator/test-server/test-server-mapping.json)을 선택한다.

**매핑 Excel 만들기**를 누르면 수신한 태그의 경로와 주소가 양식에 채워진다. 측정 대상과 항목, 빠진 원본 단위를 적고 **매핑 Excel 불러오기**를 누른다. 반영할 행만 체크하고 **매핑 적용**을 누르면 **변환 결과**에 값과 단위가 표시된다. 매핑은 **JSON 저장**으로 보관한다. [Windows 매핑 가이드](translator/README.md) · [Telemetry 매핑 Excel](translator/test-server/test-server-mapping.xlsx)

## Windows Bridge에서 수신과 매핑

1. [OPCUA-Data-Bridge.exe](https://github.com/ljw-8888/opcua-receiver/releases/download/v0.6.0/OPCUA-Data-Bridge.exe)를 실행한다. **서버 연결**에서 `opc.tcp://서버주소:포트` 형식으로 주소를 입력하고 **연결**을 누른다.
2. **수신 태그**에서 설비를 선택하고 **하위 태그 조회**를 누른다. 필요한 태그를 체크하고 **수신 시작**을 누르면 수신값과 품질이 표시된다.
3. **태그 매핑 → 매핑 Excel 만들기**를 눌러 양식을 저장한다. 원본 단위, 측정 대상, 측정 항목을 채운 뒤 **매핑 Excel 불러오기 → 매핑 적용**을 누른다.
4. **변환 결과**에서 측정값을 선택해 하단의 원본 태그와 대조한다. **프로젝트 저장**으로 설정을 보관하면 다음에는 **프로젝트 열기 → 연결 → 목록에 추가 → 수신 시작** 순으로 진행할 수 있다.

Bridge는 수신한 값을 메모리에서 변환한다. 프로젝트에는 연결 설정, 수신 목록, 매핑을 저장한다. 측정값을 파일로 남기려면 **변환 결과 내보내기 (Excel)**을 사용한다. [빌드 방법](bridge/README.md#실행과-빌드)

<a id="2-omniverse에서-수신시각화"></a>

## Omniverse에서 수신·시각화

### OPC UA Data Bridge로 직접 수신

[Kit Bridge ZIP](https://github.com/ljw-8888/opcua-receiver/releases/download/v0.6.5/hd.opcua.bridge-0.6.5.zip)을 풀고 **Window → Extensions → 설정 → Extension Search Paths**에 압축을 푼 폴더 안의 `exts`를 추가한다. **OPC UA Data Bridge**를 켜고 **Window → OPC UA Data Bridge**를 연다.

- **직접 연결 설정**에서 서버에 연결하고 **수신 태그 → 태그 매핑 → 변환 결과** 순으로 확인한다. **연결 설정 저장**을 누르면 서버 주소와 수신 목록, 매핑이 프로젝트 JSON에 저장된다.
- **기존 설정 불러오기**에서 Windows Bridge 또는 Kit의 프로젝트 JSON을 선택한다. 인증이 필요하면 정보를 입력한다. 태그가 모두 일치하면 수신이 시작되고, 매핑된 태그가 있으면 **변환 결과**가 열린다. [Kit Bridge 사용 방법](exts/hd.opcua.bridge/docs/README.md)

그래픽 확장에서 갱신 작업을 한 번 등록해 두면 압력 하나만 매핑해도 다음 조회부터 그 값이 들어온다. 온도를 추가하면 같은 함수가 두 값을 모두 돌려준다.

Kit를 시작하면 Bridge는 연결을 기다린다. 사용자가 **OPC UA 연결**을 누르면 `hd_opcua_bridge.show_settings()`로 시작 화면을 연다. 해제할 때는 `request_disconnect()`를 호출한다. 다시 연결할 때는 **최근 설정 → 연결**로 수신 목록과 매핑을 복원할 수 있다. 같은 배관의 실측값과 해석값을 함께 받을 때는 **태그 매핑**에서 데이터 출처를 지정한다.

| 읽을 값 | 같은 Kit 앱에서 호출할 함수 |
|---|---|
| HYCONIS 실측 | `hd_opcua_bridge.get_latest_measurements("HYCONIS")` |
| HYSYS 해석 | `hd_opcua_bridge.get_latest_measurements("HYSYS")` |
| 전체 측정값 | `hd_opcua_bridge.get_latest_measurements()` |

출처를 골랐다면 `("Stream 1", "Pressure")`처럼 대상과 항목으로 찾는다. 전체 목록에서는 `(m.origin, m.target, m.quantity)`로 구분한다. [연결·해제와 측정값 자동 반영 예제](exts/hd.opcua.bridge/docs/graphics.md)

Kit에서 수신을 시작한 뒤 Script Editor에서 [측정값 확인 스크립트](kit-tools/check_running_bridge.py)를 실행하면 5초간 측정값 수와 상태별 개수가 표시된다. Bridge 창을 숨긴 상태에서도 확인할 수 있다.

### 현장 연결 전 확인할 것

대표 설비 하나에서 실측과 해석 태그를 각각 골라 서버 경로, Namespace URI, NodeId, 자료형, 단위를 태그 정의서와 대조한다. 실측과 해석을 함께 쓴다면 **변환 결과 → 실측 · 해석 비교**에서 두 출처의 값이 맞는지 확인한다. 시험 서버의 경로와 태그 수는 현장마다 달라질 수 있다.

### 수신기와 Translator로 USDA 파일 연동

<details>
<summary>USDA를 저장하고 Translator에서 측정값을 읽는 방법</summary>

![압력 태그가 시험 서버에서 Kit 수신기의 USDA를 거쳐 Translator의 측정값이 되고, 그래픽팀의 배관 압력 칸에 표시되는 과정](exts/hd.usda.translator/docs/receiver-to-display.png)

[태그를 화면 항목에 연결하는 전체 그림 보기](exts/hd.usda.translator/docs/graphics-handoff.png)

### Omniverse Kit에서 시작하기

USDA 파일을 거쳐 값을 전달할 때는 아래 두 확장을 사용한다. 수신기 확장은 Python 3.12를 내장한 Windows·Linux x86-64용 GUI Kit 앱에서 사용할 수 있다.

수신기만 설치할 때는 [Kit 수신기 ZIP](https://github.com/ljw-8888/opcua-receiver/releases/download/v0.3.1/hd.opcua.receiver-0.3.1.zip)을 풀고 그 안의 `exts`를 등록한다. Translator까지 사용하려면 아래처럼 저장소를 복제한다.

```bash
git clone https://github.com/ljw-8888/opcua-receiver.git
```

1. Kit에서 **Window → Extensions**를 연다. 톱니바퀴를 눌러 **Extension Search Paths**를 연다.
2. **+**를 누르고 새 경로 칸을 더블클릭한다. 저장소 안의 `exts` 폴더 절대 경로를 입력하고 Enter를 누른다. 예를 들어 Windows에서는 `C:\work\opcua-receiver\exts`, Ubuntu에서는 `/home/user/opcua-receiver/exts`다. 이 폴더 바로 아래에 `hd.opcua.receiver`와 `hd.usda.translator`가 있어야 한다.
3. 확장 목록에서 `hd.opcua.receiver`를 검색해 **OPC UA Receiver**를 켠다. 검색어를 `hd.usda.translator`로 바꾸고 **Live USDA Translator**도 켠다. **Window** 메뉴에 **OPC UA Settings**와 **Live USDA Translator**가 보이면 등록이 끝났다.

Kit를 다시 열 때도 두 확장을 사용하려면 각각 **Autoload**를 켠다. 서버 연결과 파일 선택은 앱을 연 뒤 진행한다. [NVIDIA 확장 등록 화면 안내](https://docs.omniverse.nvidia.com/workflows/latest/extensions/ui_window_tutorial.html#step-2-add-the-extension-to-omniverse-code)

### Kit 수신기에서 로컬 USDA 저장

1. **Window → OPC UA Settings**를 연다. **서버 연결** 탭에 사용할 Endpoint를 입력하고 **연결**을 누른다. 시험 서버는 `opc.tcp://218.52.73.150:4840`이며, `None`과 `Anonymous`로 연결한다.
2. Plant Tags는 **Objects → DCS**에서 하위 태그를 조회한다. Equipment Code 서버에서는 **Objects → D07**에서 하위 태그를 선택한다. Telemetry 서버에서는 **Objects → Telemetry**에서 `Stream/1/Pressure`와 `Stream/1/Temperature`를 선택한다.
3. **저장 형식**에서 `USD (.usda)`를 선택하고, Kit를 실행 중인 PC의 기존 폴더에 `telemetry.usda`를 지정한다. **수신·저장 시작**을 눌러 최근 저장 시각이 갱신되는지 확인한다. [Kit 수신기 가이드](exts/hd.opcua.receiver/docs/README.md)

### Translator에서 측정값 확인

같은 Kit 앱에서 **Window → Live USDA Translator → Open USDA...**로 수신기가 쓰고 있는 파일을 연다. 매핑을 불러오기 전까지 각 태그에 `Unmapped`가 표시된다.

- **Equipment Code**에서는 **Load JSON...**으로 Windows Translator에서 저장한 매핑 JSON을 연다. **Telemetry**에서는 [Telemetry 매핑](translator/test-server/test-server-mapping.json)을 연다. 113개를 모두 수신하면 112개를 변환하고 `System/Heartbeat`는 제외한다.
- **설비별 코드**는 [Windows용 Translator](translator/README.md)에서 같은 USDA를 열고 측정 대상·측정 항목·출력 단위를 지정한다. **JSON 저장**으로 만든 JSON을 Kit의 **Load JSON...**에서 불러온다.

**Badge tags**에서 표시할 항목을 고른다. `No tag`가 뜨면 수신 목록과 적용한 매핑을 확인한다.

서버 없이 시험할 때는 [예제 USDA](exts/hd.usda.translator/docs/examples/telemetry.usda)를 열고 **Load JSON...**에서 [예제 매핑](exts/hd.usda.translator/docs/examples/telemetry-mapping.json)을 고른다. 수신 종료 시점에 저장한 파일이므로 배지는 `Stopped`를 표시한다. **View source**에서 Stream 1의 저장된 압력 `4.575 barG`를 확인할 수 있다. [Translator 조작 가이드](exts/hd.usda.translator/docs/README.md) · [현장 태그에 맞게 파서 수정하기](exts/hd.usda.translator/docs/updating-the-parser.md)

### 시각화 확장에서 전체 측정값 받기

같은 Kit 앱에서 `hd_usda_translator.get_latest_measurements()`를 호출하면 파일에 있는 모든 태그의 최신 측정값을 받는다. **Badge tags**에서 선택한 다섯 줄은 뷰포트에 표시할 항목이다.

| 대상 `m.target` | 항목 `m.quantity` | 값 `m.value` | 단위 `m.unit` | 연결할 화면 칸 | 표시 결과 |
|---|---|---:|---|---|---|
| Stream 1 | Pressure | 4.575 | barG | 1번 배관 압력 | **4.575 barG** |
| Stream 1 | Temperature | 0.57 | degC | 1번 배관 온도 | **0.57 degC** |
| Stream 10 | Pressure | 5.25 | barG | 10번 배관 압력 | **5.25 barG** |

```python
import asyncio
from hd_usda_translator import get_latest_measurements

async def update_view(render_frame):
    while True:
        render_frame(get_latest_measurements())
        await asyncio.sleep(1)
```

`render_frame`은 그래픽팀의 화면 갱신 함수다. 화면을 만들 때 정한 `(target, quantity)`로 매칭하므로 다음 호출에서 행 순서가 바뀌어도 같은 배관의 칸을 갱신한다. 값이 `None`이면 해당 행의 `status`를 사용하고, 목록이 비면 화면을 수신 대기로 돌린다.

Translator의 뷰포트 오버레이도 같은 함수를 호출한다. 확장 의존성 설정과 갱신 루프를 시작하고 종료하는 예제는 연동 가이드에 있다. [시각화 연동 가이드](exts/hd.usda.translator/docs/integration.md) · [오버레이 코드](exts/hd.usda.translator/hd_usda_translator/overlay.py)

</details>

<a id="asyncua-rebuild"></a>
<a id="테스트와-빌드"></a>
<a id="데스크톱-소스-실행-및-빌드"></a>

<details>
<summary>데스크톱 수신기를 소스로 실행하거나 빌드할 때</summary>

저장소 전체를 복제한 뒤 `opcua-test` 폴더에서 실행한다. 공통 수신 코드와 USDA 저장 코드는 `exts` 폴더에 있다.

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

## 라이선스

통신 라이브러리의 소스와 라이선스는 [Windows Bridge 배포 페이지](https://github.com/ljw-8888/opcua-receiver/releases/tag/v0.6.0)와 [Kit Bridge 배포 페이지](https://github.com/ljw-8888/opcua-receiver/releases/tag/v0.6.5)에서 받을 수 있다. [Windows Bridge 사용 고지](licenses/bridge-asyncua-NOTICE.txt)

수신기에 포함한 `asyncua 2.1.0`의 라이선스는 LGPL v3 이상이다. [사용 고지](licenses/asyncua-NOTICE.txt) · [LGPL v3](licenses/LGPL-3.0.txt) · [GPL v3](licenses/GPL-3.0.txt) · [글꼴 라이선스](exts/hd.opcua.receiver/data/FONT-LICENSE.txt)
