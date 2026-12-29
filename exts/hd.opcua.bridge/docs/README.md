# OPC UA Data Bridge · Kit

Windows Bridge에서 저장한 프로젝트를 열면 같은 수신 목록과 매핑으로 작업을 이어갈 수 있다. Bridge가 OPC UA 태그를 구독하고 메모리에서 값을 변환한다. 같은 Kit 앱에서 실행하는 그래픽 확장은 `get_latest_measurements()`로 전체 측정값을 받는다.

## 설치

Python 3.12를 내장한 Windows 또는 Linux x86-64용 GUI Kit 앱을 대상으로 한다. Ubuntu 24.04의 Kit 110.4.1에서 서버 연결, 태그 수신, 매핑과 뷰포트 표시를 확인했다. Windows용 Kit는 실행 확인 전이다.

1. `hd.opcua.bridge-0.1.2.zip`을 로컬 폴더에 푼다. `exts/hd.opcua.bridge/config/extension.toml`이 보이면 된다. 뷰포트 예제를 보려면 `hd.opcua.bridge.example-0.1.2.zip`도 같은 위치에 푼다.
2. Kit에서 **Window → Extensions → 설정(톱니바퀴) → Extension Search Paths**에 방금 풀린 `exts` 폴더를 추가한다. 예를 들어 `C:\KitBridge\exts` 또는 `/home/user/KitBridge/exts`를 등록한다.
3. **OPC UA Data Bridge**(`hd.opcua.bridge`)를 찾아 켠다. **Window → OPC UA Data Bridge**에서 창을 다시 열 수 있다. 한글이 깨지면 확장의 **Autoload**를 켜고 Kit를 다시 시작한다.

ZIP에는 통신 라이브러리와 글꼴이 들어 있다. Kit 수신기와 Translator는 꺼 둬도 된다. 소스에서 실행할 때는 저장소 전체를 유지한 채 저장소의 `exts`를 등록한다. 같은 이름의 확장이 두 위치에 있으면 사용할 경로만 남긴다.

## Windows 프로젝트로 시작

1. **프로젝트 열기**에서 Windows Bridge의 프로젝트 JSON을 고른다. **서버 연결**에 주소가 채워지고 하단에 저장된 태그 수가 표시된다.
2. 인증이 필요하면 계정과 인증서 정보를 입력한다. **연결**을 누르면 저장한 태그를 현재 서버와 대조한다. 일치, 미조회, 변경, 조회 실패 건수를 확인한다.
3. **목록에 추가**를 누르면 일치한 태그만 선택된다. **수신 시작** 버튼에 표시된 개수를 확인하고 누른다. 저장된 매핑이 있으면 **변환 결과**가 열린다.
4. 예를 들어 `Stream 1 Pressure`를 검색하고 해당 행의 첫 칸을 누른다. 하단에서 원본 태그와 수신값을 확인한다. 결과가 안 보이면 **전체**를 누르고 다시 검색한다. 기본 필터는 **매핑 완료**다.

프로젝트에는 서버 주소, 보안 방식, 수신 목록, 매핑이 들어 있다. 계정과 암호, 인증서 경로는 다시 입력한다. 매핑 JSON만 받았다면 수신을 시작한 뒤 **태그 매핑 → 매핑 관리 → JSON 가져오기**에서 연다.

## 새 서버에서 태그를 선택하고 매핑하기

1. **서버 연결**에서 `opc.tcp://서버주소:포트` 형식의 주소를 입력한다. 서버에서 경로까지 제공한 경우에는 그대로 붙인다. **연결**을 누르면 **수신 태그**에 `Objects` 아래의 설비가 나타난다.
2. 왼쪽에서 설비를 선택하면 해당 경로에 직접 속한 태그와 하위 경로 개수가 표시된다. 태그가 0개여도 하위 경로가 있으면 **하위 태그 조회**를 누른다. 태그 이름이나 경로로 검색한 뒤 필요한 행을 체크한다. **전체 선택**은 현재 설비와 검색 조건에 맞는 모든 페이지에 적용된다. 서버 구성이 바뀌었다면 **새로고침**을 누른다.
3. 주소를 아는 태그는 **직접 등록**에서 Namespace URI와 NodeId를 입력하고 **목록에 추가**를 누른다. 표시명과 단위는 선택 사항이다.
4. **수신할 태그**에서 개수를 확인하고 **수신 시작**을 누른다. 매핑이 없으면 **태그 매핑**이 열린다. 같은 태그 코드가 여러 설비에 있으면 **서버 경로**와 **NodeId**로 구분한다. 첫 번째 열의 태그를 누르면 아래에 전체 경로와 원본값이 보인다. 입력란을 채우고 **매핑 적용**을 누른다.
5. 여러 개를 작업할 때는 **매핑 Excel 만들기**로 현재 목록을 저장한다. 서버 경로, 태그 코드와 주소는 그대로 둔다. 설비 정의서를 참고해 **측정 대상**, **측정 항목**을 채우고 서버가 제공하지 않은 **원본 단위**를 입력한다.
6. **매핑 Excel 불러오기**에서 경로와 NodeId, 적용 전후의 이름과 단위를 확인한다. 적용할 행만 체크하고 **매핑 적용**을 누른다. 선택하지 않은 행에는 기존 매핑이 남는다.
7. **변환 결과**에서 값과 단위를 확인하고 **프로젝트 저장**을 누른다. 다음에 Kit를 종료하거나 확장을 끄기 전에도 상단의 **변경됨** 표시를 확인한다.

| 원본값 | 원본 단위 | 측정 대상 | 측정 항목 | 출력 단위 | 변환 결과 |
|---:|---|---|---|---|---|
| 4.575 | barG | Stream 1 | Pressure | barG | 4.575 barG |
| 0.125 | fraction | Stream 1 | Liquid Fraction | % | 12.5 % |

**매핑 비교**에서 기준 프로젝트나 매핑 JSON을 고르면 현재 설정과 다른 항목을 확인할 수 있다. `Mass Flow`와 `MassFlow`는 그래픽 확장에서 서로 다른 이름으로 취급한다. **매핑 관리**에서 실행 취소, 다시 실행, JSON 내보내기가 가능하다.

## 운전 중 확인할 사항

- 창을 닫아도 수신과 변환은 계속된다. **수신 중지**를 누르면 구독이 멈춘다. 목록을 수정하고 다시 수신할 수 있다. 다른 서버로 바꿀 때는 **서버 연결 → 연결 해제 → 새 프로젝트**를 선택한다.
- **서버 연결 → 구독 정보**에서 샘플링 주기, 발행 주기, 큐 크기의 요청값과 서버 적용값을 비교한다. **태그별 적용값**으로 개별 태그를 확인한다. 연결 오류는 **진단 기록 저장**으로 남긴다.
- **변환 결과 내보내기 (Excel)**은 내보내기를 누른 시점의 결과 한 회분을 저장한다. 원본을 Excel이나 USDA로 주기적으로 기록하려면 별도 수신기를 사용한다.
- 자동 수신은 기본으로 꺼져 있다. **서버 연결 → Kit 시작 시**에서 **최근 프로젝트 열기**, **일치하는 경우 자동 연결 및 수신**을 선택하고 **시작 설정 저장**을 누른다. Kit 실행과 함께 사용하려면 확장의 **Autoload**도 켠다. 보안 정책 `None`, 사용자 인증 `Anonymous`인 프로젝트에서만 자동 연결한다. 프로젝트 파일이 변경되면 자동 연결을 보류한다. 서버 대조 결과가 모두 일치할 때만 자동으로 구독한다.

## 그래픽 확장에서 읽기

그래픽 확장 `config/extension.toml`의 `[dependencies]`에 아래 항목을 추가한다.

```toml
"hd.opcua.bridge" = {}
```

화면을 만들 때 각 표시 위치에 `(측정 대상, 측정 항목)`을 한 번 지정한다. 예를 들어 압력 라벨에 `("Stream 1", "Pressure")`를 연결한다. 화면을 1초마다 갱신한다면 그때마다 아래 함수를 한 번 호출한다.

```python
from hd_opcua_bridge import get_latest_measurements

def refresh(labels):
    values = {}
    for m in get_latest_measurements():
        key = (m.target, m.quantity)
        if key in values:
            values[key] = "태그 중복"
        elif m.status != "Live" or m.value is None:
            values[key] = m.status
        else:
            values[key] = f"{m.value} {m.unit}".strip()
    for key, label in labels.items():
        label.text = values.get(key, "수신 대기")

# refresh({("Stream 1", "Pressure"): pressure_label})
```

함수는 가장 최근에 변환을 마친 `tuple[Measurement, ...]`을 돌려준다. 한 행에는 `target`, `quantity`, `value`, `unit`, `status`, `quality`, `received_at`, `number_format`, `namespace_uri`, `identifier`가 있다. 화면의 필터나 페이지가 바뀌어도 전체 목록이 온다. 원본을 찾을 때는 Namespace URI와 식별자를 함께 확인한다.

숫자 0은 유효하다. `value`가 `None`이면 상태를 표시한다. 수신 중지 후에는 빈 튜플이 오므로 이전 숫자를 화면에 남기지 않는다. 연결이 끊기면 재연결 중인 태그의 값은 무효 처리한다.

**Bridge Measurement Example**을 켜면 뷰포트에 다섯 항목이 보인다. Bridge는 새 데이터가 들어올 때마다 변환하고, 예제는 수신 중에 1초마다 전체 목록을 한 번 읽는다. 예제는 별도로 `get_reception_state()`를 0.1초마다 확인한다. 재연결 중에는 다음 측정값 갱신을 기다리지 않고 이전 숫자를 지운다.

`get_reception_state()`는 전체 구독 상태를 알려 준다. 수신 중에는 `Live`, 수신 전과 중지 후에는 `Stopped`, 첫 결과를 기다릴 때는 `Waiting`이다. 통신 상태에 따라 `Reconnecting`, `Disconnected`, `Connecting`이 올 수 있다. 각 태그의 품질과 매핑 상태는 해당 행의 `quality`와 `status`로 확인한다.

## 배포본 만들기

저장소 루트에서 Python 3.12로 `python kit-tools/package_bridge.py`를 실행하면 `dist/kit-bridge`에 본체와 예제 ZIP이 생긴다. 통신 라이브러리를 교체할 때는 Linux x86-64의 Python 3.12에서 `kit-tools`의 요구 버전을 확인하고 `python kit-tools/package_extension.py --rebuild-bundles --wheelhouse <wheel 폴더>`로 번들을 만든 뒤 Bridge를 다시 패키징한다. 라이선스는 ZIP의 `licenses`와 `data/FONT-LICENSE.txt`에 있다.
