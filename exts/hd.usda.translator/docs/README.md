# Live USDA Translator

OPC UA 수신기의 USDA를 읽어 태그별 대상·항목·값·단위를 제공한다. 뷰포트에 뜨는 배지는 그래픽팀이 참고할 수 있는 오버레이 예제다. 1초마다 `get_latest_measurements()`로 전체 목록을 받아 선택한 줄을 갱신한다. [시각화 확장 연동 가이드](integration.md) · [오버레이 코드](../hd_usda_translator/overlay.py)

## 실행

설비별 코드에 대상과 측정 항목을 지정하려면 [Windows용 Translator 매핑 가이드](../../../translator/README.md)를 참고한다. Kit에서 **Open USDA...**로 수신 파일을 열고 **Load JSON...**으로 같은 서버의 매핑 설정을 선택한다. **Clear**를 누르면 모든 매핑을 해제한다. 파일을 바꾸면 설정을 다시 불러온다.

매핑을 지정하지 않은 태그는 `Unmapped`, 사용자가 제외한 태그는 `Excluded`, 출력 단위가 미확인인 태그는 `Unit unknown`으로 표시한다. 기존 경로가 빠지거나 자료형·단위가 달라지면 `Mapping changed`, 서버 단위와 수신기 단위가 다르면 `Check unit`, 매핑한 대상과 항목이 겹치면 `Duplicate`다. 이때 변환값은 `None`이다. 같은 태그에 경로만 추가된 경우 기존 매핑을 유지한다. `Absent`는 현재 파일에 없는 설정 항목 수다.

1. 수신기와 같은 Kit 앱에서 **Live USDA Translator**를 켠다. 처음 설치한다면 두 확장이 들어 있는 저장소를 받아 [Kit 확장 등록 순서](../../../README.md#omniverse-kit에서-시작하기)를 따른다.
2. **Window → Live USDA Translator**를 열고 `Open USDA...` 버튼으로 수신기가 로컬 디스크에 저장 중인 USDA를 고른다. **Load JSON...**으로 매핑을 불러온다. 시험 서버에는 [시험 서버용 JSON](../../../translator/test-server/test-server-mapping.json)을 사용한다. 서버 주소가 다르면 Windows에서 원본 태그를 대조하고 해당 주소로 저장한 JSON을 연다. 기본 항목은 Stream 1의 압력, 온도, 유속, 액체·기체 분율이다.
3. **Badge tags**에서 바꿀 줄을 누른다. **Find tag**에 `Stream 1 Pressure`처럼 대상과 항목을 입력해 고른다. 서버 표시명, 식별자, Namespace URI로도 검색할 수 있다. **Reset defaults**를 누르면 기본 다섯 항목으로 돌아간다.

![Stream 2의 압력, Stream 6의 온도, Stream 1의 유속과 분율](stream-badges.png)

분율은 출력 단위로 %를 지정할 때 백분율로 표시한다. 예를 들어 액체 분율 `0.0667 fraction`은 `6.67 %`다. 마우스를 줄에 올리면 태그의 식별자와 Namespace URI를 확인할 수 있다.

**Stop**은 파일 감시와 배지 표시를 중지한다. 경로를 직접 입력하거나 중지 후 다시 읽을 때는 **Show badge**를 누른다. 창을 닫았으면 **Window → Live USDA Translator**로 다시 연다.

## 파일에 저장된 값 확인

**View source**에서 배지의 줄 번호를 고르면 실제 USDA의 Prim 경로와 속성이 보인다. **Whole file**을 고르면 버튼을 누른 시점의 파일 전체가 보인다. 배지가 갱신된 후의 원문은 **View source**를 다시 눌러 확인한다.

[예제 파일](examples/telemetry.usda)을 열고 **Load JSON...**에서 [예제 매핑](examples/telemetry-mapping.json)을 선택한다. 첫 줄에서 `s=Stream/10/Pressure`를 고르면 원문에 `5.25 barG`가 저장돼 있다. 이 파일은 수신이 끝난 기록이므로 배지에는 `Stream 10 Pressure: Stopped`가 뜬다.

![예제 파일에서 확인한 Stream 10의 압력](usda-source.png)

## 배지 상태

수신기가 파일 저장을 중지할 때 USDA가 잠겨 있으면 옆에 `.opcua-stop` 파일이 생길 수 있다. Translator는 이 기록이 가리키는 마지막 저장본에만 `Stopped`를 적용한다. 표시 파일까지 쓸 수 없는 경우에는 갱신 제한 시간이 지나야 중단을 감지한다.

| 표시 | 뜻 |
|---|---|
| `Live` | 수신기가 연결돼 있고 파일이 갱신 중이다. 개별 태그의 품질은 각 줄에 표시한다. |
| `No tag` | 선택한 태그가 파일에 없다. 수신기의 저장 대상에 포함됐는지 확인한다. |
| `태그 중복` | 같은 대상·항목에 측정값이 여럿이다. 출처를 알고 있다면 **Badge tags**에서 주소를 확인해 고른다. 이후 그 출처가 빠지면 `No tag`가 뜬다. |
| `Waiting` · `Stale` · `Unavailable` | 첫 값을 기다리거나, 이전 값이거나, 사용할 수 없는 값이다. 품질 이상으로 `Unavailable`이 뜨면 **View source**에서 해당 태그의 `opcua:quality`를 확인한다. |
| `Reconnecting` · `Stopped` | 수신기가 재연결 중이거나 파일 저장을 끝냈다. |
| `No update` | 마지막 저장 후 제한 시간이 지났다. `No update after (s)`의 설정값(기본 10초)과 파일에 기록한 저장 주기의 두 배 중 긴 시간을 적용한다. 예전 파일에 주기 정보가 없으면 설정값만 쓴다. |
| `Clock skew` | 파일의 발행 시각이 Kit PC의 현재 시각보다 앞서고, 그 차이가 제한 시간을 넘었다. 두 PC의 시계를 확인한다. |
| `File unavailable` | 파일을 읽을 수 없다. 확장 창에서 오류 내용을 확인할 수 있다. |

[측정값을 읽는 코드](integration.md) · [현장 태그에 맞게 파서 수정하기](updating-the-parser.md)
