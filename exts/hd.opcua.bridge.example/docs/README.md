# Bridge Measurement Example

OPC UA Data Bridge가 갱신한 값을 같은 Kit 앱의 뷰포트에 표시한다. 두 ZIP을 같은 폴더에 풀고 Kit에 `exts`를 등록한다. **Window → Extensions**에서 **Bridge Measurement Example**을 켠다.

Bridge에서 프로젝트를 열고 수신을 시작한다. 측정 대상과 항목이 아래 표와 일치하면 해당 줄에 값과 단위가 표시된다. 연결 전에는 **수신 대기**로 표시된다.

| 측정 대상 | 측정 항목 |
|---|---|
| Stream 1 | Pressure |
| Stream 1 | Temperature |
| Stream 1 | Velocity |
| Stream 2 | Pressure |
| V-102 | Level Percent |

[예제 코드](../hd_opcua_bridge_example/__init__.py)의 `FIELDS`에 표시할 대상과 항목을 지정한다. `update()`가 1초마다 한 번 전체 목록을 읽고 `readings()`가 대상과 항목을 기준으로 표시할 값을 찾는다. 항목 순서가 바뀌어도 연결은 유지된다.

수신 상태는 0.1초마다 따로 확인한다. 연결이 끊기면 기존 숫자 대신 **재연결 중**이 표시되고, 수신이 재개되면 새 값이 표시된다. 예제를 끄면 배지만 사라진다. 수신을 멈추려면 Bridge에서 **수신 중지**를 누른다.
