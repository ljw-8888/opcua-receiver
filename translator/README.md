# Windows용 USDA Translator

수신기가 저장한 USDA를 열고, 서버의 태그 코드에 사람이 읽을 수 있는 대상과 측정 항목을 지정한다. 수신기가 파일을 갱신하면 Translator가 1초마다 변경 여부를 확인한다. OPC UA 접속 정보는 수신기에서만 설정한다.

## 예제로 확인하기

1. `USDA-Translator.exe`를 실행하고 **예제 열기**를 누른다. 설비 세 대에서 각각 `A001`, `A002`, `A003`을 받는 예제다. 처음에는 아홉 개 모두 미매핑이다.
2. **Excel 불러오기**에서 [example-mapping.xlsx](example-mapping.xlsx)를 선택한다. 신규 9개를 확인하고 **매핑 적용**을 누른다.
3. **변환 결과**에서 아래 세 행을 비교한다. 같은 코드라도 설비와 주소가 다르면 각각 다른 항목으로 사용할 수 있다.

| 서버 경로 | 원본 태그 | NodeId | 대상 | 측정 항목 | 값 | 단위 |
|---|---|---|---|---|---:|---|
| 공정 A › 배관 › EQ_001 | A001 | i=1001 | Stream 1 | Pressure | 4.575 | barG |
| 공정 A › 배관 › EQ_002 | A001 | i=2001 | Stream 2 | Pressure | 5.25 | barG |
| 공정 A › 분리기 › EQ_003 | A001 | i=3001 | Tank 1 | Level | 68.4 | % |

예제의 태그와 단위는 설명용이다. **수신 종료 · 마지막 저장값**이 표시될 때는 파일에 남아 있는 값을 검토할 수 있다. Kit에서 같은 파일을 열면 측정값은 `None`, 상태는 `Stopped`다.

![원본 경로와 매핑 편집](mapping.png)

## 수신기 파일에 매핑하기

수신기에서 저장 형식을 **USD (.usda)**로 지정하고 **수신·저장 시작**을 누른다. Translator의 **USDA 열기**에서 그 파일을 선택한다. 새 수신기로 조회한 서버 경로가 왼쪽에 표시된다. 경로가 없는 구버전 파일과 직접 입력한 주소는 **경로 미확인**에서 찾을 수 있다.

**한 행씩 입력**할 때는 표에서 태그를 선택하고 아래쪽에 대상, 측정 항목, 출력 단위, 설명을 입력한다. **매핑 적용**을 누르면 해당 행이 갱신된다. 대상과 측정 항목은 필수다. 직접 입력한 매핑은 **매핑 해제**로 지운다. 시험 서버의 `s=Stream/1/Pressure`처럼 기본 규칙이 있는 주소는 자동 해석으로 돌아간다.

**여러 행을 편집**할 때는 **Excel 양식 저장**으로 현재 USDA의 태그를 내보낸다. 녹색 열만 채우고 저장한 뒤 **Excel 불러오기**를 누른다. 원본 열과 숨겨진 확인 열까지 포함해 한 행 단위로 정렬할 수 있다. 녹색 열이 모두 비어 있는 행은 기존 설정을 유지한다. 태그 주소 중복, 원본 정보 변경, 같은 대상·항목 중복이 있으면 적용 전에 오류를 확인한다.

- 서버 단위가 비어 있을 때는 확인된 단위만 기입한다. 모르면 비워 둔다. 수신값을 임의로 환산하지 않는다. `fraction`에서 `%`로 표시하도록 지정한 경우에는 100을 곱한다.
- **설정 저장**은 직접 지정한 매핑을 JSON으로 저장한다. 다음에 같은 서버의 USDA를 열고 **설정 불러오기**로 재사용한다. [예제 설정](example-mapping.json)
- **원본 변경**은 같은 주소의 경로, 자료형 또는 단위가 달라진 경우다. 해당 행을 대조하고 다시 적용한다. 현재 파일에서 빠진 태그는 **누락 확인**으로 검토한다.
- **결과 Excel 저장**은 전체 변환 결과를 그 시점에 한 번 저장한다. 원본값과 매핑 상태도 기록한다.

![측정값과 원본 태그 대조](results.png)

## Kit에 적용하기

같은 서버의 USDA와 Windows에서 저장한 매핑 JSON을 준비한다. Kit의 **Window → Live USDA Translator**에서 **Open USDA...**로 파일을 연 뒤 **Load JSON...**으로 설정을 선택한다. **Clear**를 누르면 기본 해석으로 돌아간다. 다른 파일을 열면 해당 파일에 맞는 설정을 다시 선택한다.

그래픽 확장은 같은 Kit 앱에서 [get_latest_measurements()](../exts/hd.usda.translator/docs/integration.md)를 호출한다. Windows 편집기를 계속 실행하거나 결과 Excel을 열어 둘 필요는 없다.

## 소스에서 실행 및 빌드

저장소 루트에서 [수신기 빌드 환경](../opcua-test/requirements-receiver.txt)을 갖춘 Python 3.12로 실행한다. 실행 파일을 만들 때는 PyInstaller 6.22.3을 사용한다.

```powershell
python translator/gui.py
python kit-tools/test_translator_editor.py
python -m PyInstaller --distpath dist/translator-preview --workpath dist/translator-build translator/translator.spec
```
