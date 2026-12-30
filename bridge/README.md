# OPC UA Data Bridge · Windows

**[Windows Bridge 화면 따라 하기](../docs/windows-bridge.md)** · 서버에서 태그 고르기부터 압력 매핑, Excel 작성, 실측·해석 비교, 프로젝트 저장까지 순서대로 확인한다.

[OPCUA-Data-Bridge.exe](https://github.com/ljw-8888/opcua-receiver/releases/download/v0.6.0/OPCUA-Data-Bridge.exe)를 실행한다. 서버에서 태그를 받아 측정 대상과 항목을 지정하면 **변환 결과**에 최신값이 표시된다. 별도 수신기와 변환기를 설치할 필요가 없다.

## 수신과 매핑

1. **서버 연결**에서 주소와 보안 설정을 확인하고 **연결**을 누른다. 접속하면 **수신 태그**가 열린다.
2. 설비를 선택하고 **하위 태그 조회**를 누른다. Plant Tags는 **Objects → DCS**, Equipment Code는 **Objects → D07**에서 시작한다. 이미 조회한 경로에 새 설비가 생겼다면 **하위 태그 새로고침**을 누른다.
3. 태그를 체크하고 **수신 시작**을 누른다. 표에 수신값과 품질이 표시된다.
4. **태그 매핑**에서 원본 태그 한 개를 골라 하단에 측정 대상과 항목을 입력하고 **매핑 적용**을 누른다. 여러 태그를 한꺼번에 매핑하려면 **매핑 Excel 만들기**로 양식을 저장한다. [열별 작성 예](../README.md#매핑-excel-작성-예)를 보고 측정 대상, 항목, 단위와 데이터 출처를 채운다. **매핑 Excel 불러오기**에서 반영할 행을 확인한 뒤 **매핑 적용**을 누른다.
5. **변환 결과**에서 `Stream 1 Pressure`를 검색한다. 해당 행을 누르면 하단에 원본 경로, 수신값과 처리 시각이 표시된다. 위쪽의 측정값과 단위를 원본과 대조한다.
6. **프로젝트 저장**으로 서버 주소, 보안 방식, 수신 목록과 매핑을 보관한다. 계정, 암호와 인증서 경로는 저장하지 않는다.

## 파일별 용도

| 저장할 내용 | 저장 메뉴 | 다시 불러올 때 |
|---|---|---|
| 서버 주소, 보안 방식, 수신 목록과 매핑 | **프로젝트 저장** | Windows의 **프로젝트 열기** 또는 Kit의 **기존 설정 불러오기** |
| 수신할 태그 목록만 | 수신 태그 → 태그 목록 관리 → 선택한 태그 저장 (JSON) | 같은 서버에 연결한 뒤 **수신할 태그 목록 불러오기 (JSON)** → **목록에 추가** |
| 조회한 태그와 경로 | 수신 태그 → 태그 목록 관리 → 현재 목록 내보내기 (Excel) | Excel에서 태그 코드와 경로 확인 |
| 매핑 규칙만 | 태그 매핑 → 매핑 JSON 내보내기 | 태그 매핑 → 매핑 JSON 가져오기 |
| 태그에 이름과 단위를 입력할 양식 | 태그 매핑 → 매핑 Excel 만들기 | 작성한 뒤 **매핑 Excel 불러오기** → **매핑 적용** |
| 현재 측정값 | 변환 결과 → 변환 결과 내보내기 (Excel) | Excel에서 저장 시점의 값과 단위 확인 |

**수신 중지**를 누르면 구독과 변환이 멈춘다. 매핑을 편집 중이면 마지막 수신값과 입력 내용이 남는다. **매핑 적용**이나 **입력 취소**를 누르면 수신 태그 목록으로 돌아간다.

원본을 Excel 또는 USDA에 주기적으로 기록할 때는 [Windows 수신기](../opcua-test/receiver-guide.md)를 사용한다. 기존 USDA는 [Windows Translator](../translator/README.md)에서 연다.

## Kit에서 같은 설정 사용하기

Windows에서 **프로젝트 저장**을 누르고 프로젝트 JSON을 Kit가 실행되는 PC에 복사한다. [Kit Bridge](../exts/opcua.bridge/docs/README.md)만 켜고 **기존 설정 불러오기**에서 이 파일을 선택한다. 태그가 모두 일치하면 수신이 시작된다. Kit가 서버에 직접 접속하므로 Windows Bridge를 계속 켜 둘 필요는 없다.

서버와 Kit가 다른 PC에 있다면 프로젝트에 저장한 주소를 확인한다. `127.0.0.1`은 Kit가 실행 중인 PC를 가리킨다. [Kit에서 서버 주소를 바꾸는 방법](../exts/opcua.bridge/docs/README.md#서버-주소가-바뀐-경우)

## 실측값과 해석값을 함께 받을 때

**태그 매핑**에서 실측 센서는 `HYCONIS`, 해석값은 `HYSYS`로 **데이터 출처**를 지정한다. 양쪽 모두 같은 배관의 압력이라면 측정 대상과 항목은 같아도 된다. 매핑 Excel에서도 같은 열을 사용한다.

| 원본 태그 예 | 측정 대상 | 측정 항목 | 데이터 출처 |
|---|---|---|---|
| PT101 | Stream 1 | Pressure | HYCONIS |
| SIM_P01 | Stream 1 | Pressure | HYSYS |
| FT_B | Stream 4; Stream 5 | Mass Flow | HYCONIS |

한 센서를 여러 배관에서 쓸 때는 **측정 대상**에 이름을 세미콜론으로 구분해 입력한다. 같은 출처에서 대상과 항목이 겹치면 적용 전에 오류가 표시된다.

- Windows의 **변환 결과**에는 원본 태그당 한 행이 나온다. 여러 배관에 연결한 센서는 대상 이름 옆에 추가 개수가 표시된다. 출처 필터로 실측이나 해석만 볼 수 있다.
- **실측 · 해석 비교**에서는 같은 대상과 항목의 두 값을 나란히 확인한다. 한쪽에 연결된 태그가 없으면 **매핑 없음**이 표시된다.
- Windows에서 내보낸 Excel과 Kit Bridge의 **변환 결과**에는 배관마다 한 행이 나온다. 위 표의 유량계 `FT_B`는 Stream 4와 Stream 5에 한 행씩 표시된다.

원본이 `fract.`이고 출력 단위가 `%`이면 값에 100을 곱한다. `bar_g`와 `barG`, `kg/h`와 `kg/hr`, `C`와 `degC`는 표기만 바뀐다.

Windows Bridge 0.6.0과 [Kit Bridge 0.7.0](../exts/opcua.bridge/docs/README.md)은 프로젝트 JSON, 매핑 JSON, 매핑 Excel을 공유한다. 이전 양식에 출처가 없으면 미지정으로 남는다. 독립 Translator는 출처와 복수 대상이 포함된 Bridge 전용 양식을 지원하지 않는다.

## 작업을 저장하고 다시 연결하기

**프로젝트 저장** 또는 **Ctrl+S**로 파일 위치를 정한다. 다음에는 **프로젝트 열기**에서 저장한 `.project.json` 또는 `.json`을 선택하고 **연결**을 누른다. 서버와 대조한 결과를 확인하고 **목록에 추가 → 수신 시작**을 누른다. Kit에서는 시작 화면의 **기존 설정 불러오기**에서 같은 파일을 고른다.

수신 목록에서 한 태그를 빼고 프로젝트를 저장하면 다음 연결에서도 그 태그는 빠진다. 매핑 규칙은 남아 있으므로 다시 체크하면 기존 이름과 단위를 그대로 쓸 수 있다.

**프로젝트 저장**을 눌러도 별도로 내보낸 매핑 JSON은 바뀌지 않는다. 파일명 옆에 **내보내기 전**이 표시되면 **매핑 JSON 내보내기**로 새 파일을 저장한다.

매핑 JSON의 `original`에는 태그명, 경로, 자료형, 서버 단위가 들어 있다. 이 정보가 없는 이전 파일도 열 수 있다.

## 매핑 차이와 누락 확인

- **태그 매핑 → 매핑 비교**에서 기준 프로젝트나 매핑 JSON을 고른다. 왼쪽은 파일에 저장된 매핑이고 오른쪽은 현재 매핑이다. 비교하는 동안에는 설정이 바뀌지 않는다.
- 같은 태그 주소에서 `MassFlow`가 `Mass Flow`로 바뀌면 **명칭 변경**으로 표시된다. 대상과 항목은 같고 주소만 달라지면 **원본 변경**, 주소와 이름이 모두 달라지면 **누락**과 **추가**로 나뉜다. 그래픽 확장에서도 공백을 포함해 이름이 일치해야 한다.
- **선택한 행 적용 전후 비교**에서 체크한 행의 변경 내용을 확인하고 **매핑 적용**을 누른다.
- **변환 결과**의 기본 필터는 **매핑 완료**다. 검색한 태그가 보이지 않으면 **숨김**이나 **확인 필요 1개 보기**를 누른다. 하단의 **미매핑**, **확인 필요**, **오류** 건수를 누르면 검색 조건을 지우고 해당 상태만 표시한다.

## 구독 정보

수신을 시작한 뒤 **서버 연결 → 구독 정보**를 펼치면 Bridge 요청값과 서버 적용값이 나란히 보인다.

| 항목 | Bridge 요청값 | 의미 |
|---|---:|---|
| 샘플링 주기 | 200 ms | 서버가 태그 값의 변화를 확인하는 주기 |
| 발행 주기 | 250 ms | 서버가 보낼 변경 알림이 있는지 확인하는 주기 |
| 큐 크기 | 1 | 알림을 보내기 전까지 태그마다 가장 최근 변경값 한 개를 보관 |

태그마다 샘플링 주기나 큐 크기가 다르면 표에 최솟값과 최댓값이 표시된다. **태그별 적용값**에서 이름이나 NodeId로 개별 태그를 찾는다.

## 시각과 지연 확인

**변환 결과**에서 한 행을 선택하면 하단에 구간별 처리 시간이 표시된다. 시간 위에 마우스를 올리면 서버와 PC의 기록 시각을 한국 시간으로 볼 수 있다.

| 표시 | 측정 구간 |
|---|---|
| 송신 → PC 수신 | 서버가 변경 알림을 보낸 시각(`PublishTime`)부터 Bridge가 해당 값을 받아들일 때까지 |
| PC 수신 → 변환 | PC에서 수신한 뒤 매핑과 단위 변환을 마칠 때까지 |
| 송신 → 변환 | 알림 송신부터 변환 완료까지 |
| 송신 → 결과 표 | 알림 송신부터 Bridge의 변환 결과 표에 해당 값을 반영할 때까지. 탭을 열어 둔 동안 새로 들어온 값에 표시 |

이 시간에는 서버가 값을 생성한 뒤 알림을 보내기까지의 대기 시간과 Kit 렌더링 시간이 빠져 있다. 매핑을 고치면 변환 시각만 바뀌고 최초 처리 시간은 유지된다. **서버 연결 → 진단 기록 저장**에서 최근 지연의 중앙값과 최댓값을 확인한다.

## 데이터 처리

- [live_session.py](live_session.py)는 전용 스레드에서 통신과 변환을 처리한다. 서버 알림을 받거나 매핑이 바뀌면 최신 목록을 한 번에 교체한다. 변동이 없는 태그는 직전 값을 유지한다.
- [bridge_engine.py](bridge_engine.py)는 수신기와 같은 방식으로 단위와 별칭을 처리해 메모리에 `Snapshot`을 만든다. 서버 주소, Namespace URI, 식별자로 태그를 구분한다.
- [main.py](main.py)의 `LiveEditor`는 Translator의 편집과 검증 코드를 사용한다. 같은 프로세스에서 `Bridge.get_latest_measurements()`를 호출하면 최근 변환한 `tuple[Reading, ...]`이 나온다. 값이 없으면 `m.status`를 확인한다. 수신 중지 후에는 빈 튜플이 반환된다. Kit에서는 프로젝트를 불러와 Kit Bridge에서 수신한다.
- [project.py](project.py)는 수신 목록과 매핑 규칙을 프로젝트에 저장한다. 다시 연결할 때 서버의 태그 주소와 경로를 대조한다.

## 실행과 빌드

Windows PowerShell에서 저장소 루트로 이동한다. Python 3.12 x64를 사용한다. 프로그램을 실행해 확인한 뒤 창을 닫고 마지막 줄을 실행하면 배포 파일이 생긴다.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r bridge/requirements.txt pyinstaller==6.22.3
.\.venv\Scripts\python.exe bridge/main.py
.\.venv\Scripts\python.exe -m PyInstaller --workpath dist/bridge-build --distpath dist/bridge-app bridge/bridge.spec
```

[배포본에 포함된 asyncua 소스](https://github.com/ljw-8888/opcua-receiver/releases/download/v0.6.0/asyncua-2.1.0.tar.gz)로 빌드하려면 압축을 풀고 위 PyInstaller 명령 전에 `.\.venv\Scripts\python.exe -m pip install --force-reinstall --no-deps C:\src\asyncua-2.1.0`을 실행한다. 경로는 소스를 풀어 둔 폴더에 맞춘다.

## 결과 대조

USDA와 결과를 대조할 때만 OpenUSD를 설치한다.

```powershell
.\.venv\Scripts\python.exe -m pip install usd-core==25.11
.\.venv\Scripts\python.exe -m unittest discover -s bridge
```

서버에 연결하지 않고 세 개의 Namespace URI와 여러 경로에 걸친 태그 500개를 시험한다. 같은 데이터를 메모리에서 변환한 결과와 USDA로 저장한 뒤 다시 읽은 결과를 자료형과 상태별로 대조한다.

아래 시험은 **Objects → D07**이 보이는 Equipment Code 모드에서 실행한다. `$endpoint`에는 서버 주소, `$definition`에는 [Equipment Code 태그 정의서](../translator/test-server/OPCUA_태그_정의서.xlsx) 경로, `$newResultDirectory`에는 새 결과 폴더 경로를 지정한다.

```powershell
.\.venv\Scripts\python.exe bridge/check_live.py $endpoint $definition $newResultDirectory
```

D07 태그를 Excel로 매핑한 뒤 네 차례 갱신된 값과 단위를 대조한다. 매핑 비교, 결과 Excel 저장, JSON 재적용, 편집 중 수신 중지, 통신 장애 후 재접속과 프로젝트 복원도 확인한다.
