# OPC UA Data Bridge

Windows에서 OPC UA 서버에 연결해 태그를 선택하고, 수신한 값을 메모리에서 매핑합니다. 변환은 수신을 시작하면 자동으로 진행됩니다. USDA와 Excel 저장은 선택 사항입니다.

## 수신과 매핑

1. **서버 연결**에서 주소와 보안 설정을 확인하고 **연결**을 누릅니다. 연결이 되면 **수신 태그**가 열립니다.
2. 왼쪽에서 설비를 선택하고 **하위 태그 조회**를 누릅니다. 필요한 태그를 선택한 뒤 **수신 시작**을 누릅니다.
3. **태그 매핑 → 매핑 Excel 만들기**로 현재 수신 목록을 내보냅니다. 경로와 주소는 유지하고 원본 단위, 측정 대상, 측정 항목을 채웁니다. **매핑 Excel 불러오기**에서 적용할 행을 확인합니다. 한 건씩 입력하려면 표에서 태그를 선택하고 아래 입력란을 사용합니다.
4. **변환 결과**에서 대상, 항목, 값, 단위와 상태를 확인합니다. 행을 선택하면 원본 경로와 수신값을 함께 볼 수 있습니다. 수신기의 구독 주기와 별개로 화면은 최신 수신값을 1초마다 변환합니다.
5. **프로젝트 저장**으로 서버 주소, 보안 방식, 선택한 태그와 매핑을 함께 보관합니다. 다음에 **프로젝트 열기 → 연결**을 누르면 서버와 대조한 뒤 목록에 추가할 수 있습니다. 계정, 암호, 인증서 경로와 출력 파일은 프로젝트에 저장하지 않습니다.

| 필요한 자료 | 메뉴 |
|---|---|
| 다른 PC에서 같은 설정으로 수신 | 프로젝트 저장 / 프로젝트 열기 |
| 독립 Translator와 공유할 매핑 규칙 | 태그 매핑 → JSON 저장 / JSON 불러오기 |
| 원본 태그 주기 저장 | 파일 저장 → USDA 또는 Excel → 파일 저장 시작 |
| 변환된 값 한 회분 | 변환 결과 → 변환 결과 내보내기 (Excel) |

**파일 저장 중지** 후에도 수신과 변환은 계속됩니다. **수신 중지**는 구독과 변환, 파일 저장을 함께 멈춥니다. 기존 USDA 파일의 검증은 [USDA Translator](../translator/README.md)를 사용합니다.

## 데이터 처리

- [bridge_engine.py](bridge_engine.py)는 수신기가 원본을 저장할 때와 같은 단위·별칭 처리를 거쳐 메모리에서 `Snapshot`을 구성합니다. 경로와 별개로 서버 주소, Namespace URI, 식별자를 조합해 태그를 구분합니다.
- [main.py](main.py)의 `LiveEditor`는 독립 Translator의 매핑 편집, 검증, 변환 코드를 사용합니다. `Bridge.get_latest_measurements()`는 같은 프로세스 안에서 최근 한 회분의 `tuple[Measurement, ...]`을 반환합니다. 수신을 중지하면 빈 튜플을 반환합니다.
- [project.py](project.py)는 수신기와 Translator가 사용하는 두 JSON 형식을 프로젝트 파일에 담습니다. 서버에 다시 연결하면 저장 당시의 주소와 경로를 확인합니다.

## 실행과 빌드

저장소 루트에서 Windows PowerShell로 실행합니다. Python 3.12 x64 환경을 사용했습니다.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r opcua-test/requirements-receiver.txt pyinstaller==6.22.3
.\.venv\Scripts\python.exe bridge/main.py
.\.venv\Scripts\python.exe -m PyInstaller --workpath dist/bridge-build --distpath dist/bridge-app bridge/bridge.spec
```

## 결과 대조

```powershell
.\.venv\Scripts\python.exe bridge/test_equivalence.py
```

서버 없이 3개 Namespace URI와 서로 다른 경로를 포함한 500개 태그, 자료형과 상태별 결과를 대조합니다. 같은 수신 데이터를 메모리에서 변환한 값과 실제 USDA로 저장하고 다시 읽어 변환한 값을 비교합니다.

Equipment Code 시험 서버를 사용할 때는 현장 양식의 시험 태그 정의서와 새 결과 폴더 경로를 지정합니다. 이 검증은 Qt 화면을 사용자 바탕화면에 띄우지 않습니다.

```powershell
.\.venv\Scripts\python.exe bridge/check_live.py $endpoint $definition $newResultDirectory
```

D07 조회부터 Excel 매핑과 JSON 재적용, 두 변환 경로 비교, 파일 기록 중지, 수신 재시작, 프로젝트 복원까지 확인합니다. USDA 파일을 다시 읽는 코드는 비교 시험에서만 사용합니다.
