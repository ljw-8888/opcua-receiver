# 기존 USDA 파일의 태그 구조 확인

Kit의 실시간 태그가 바뀌면 [Kit Bridge](../../hd.opcua.bridge/docs/README.md#여러-태그를-excel로-매핑하기)에서 새 태그를 수신하고 매핑 Excel을 만든다.

아래는 이전에 저장한 USDA의 파서를 유지보수할 때만 참고한다. 파일에 담긴 코드와 단위는 [Windows Translator](../../../translator/README.md)에서 확인할 수 있다.

구조체의 여러 필드를 각각 독립된 측정값으로 읽어야 할 때는 파서가 처리할 자료형과 출력 형식을 먼저 확인한다.

1. `read_snapshot(path)`로 파일을 열고 `snapshot.tags.items()`에서 Endpoint, Namespace URI, 식별자와 샘플의 표시명·단위·자료형을 확인한다. 파일에는 수신기에서 저장 대상으로 고른 태그만 들어 있다.
2. 화면에 필요한 항목 하나를 정해 실제 신호를 찾는다. 한 서버가 HYSYS 계산값과 현장 실측값을 함께 제공하면 `opcua:source`는 양쪽 모두 같은 Endpoint다. 각 신호의 Namespace URI·NodeId·단위를 태그 정의서와 대조하고, 출처나 설비를 식별하기 어려운 항목은 서버 담당자에게 확인한다.
3. [measurements.py](../hd_usda_translator/measurements.py)의 `_readings()`에서 매핑한 태그의 값을 읽는다. Telemetry 예제의 대상과 측정 항목은 [매핑 파일](../../../translator/test-server/test-server-mapping.json)에서 확인한다. 현재는 태그 하나를 측정값 한 행으로 변환한다. 구조체나 다차원 배열이 `UaBinaryVariantBase64`로 저장돼 있으면 기본 파서는 `Unavailable`을 반환한다. 이 태그가 필요하면 자료형과 필드별 단위를 먼저 확보한다. 여러 필드를 각각의 행으로 제공하려면 변환 함수와 행을 생성하는 `_readings()`, 각 행을 구별할 키까지 함께 정한다. 배지의 기본 선택은 [tags.json](../data/tags.json)에 있다.
4. 실제 USDA에서 대표 항목을 읽고 원문과 파서 출력을 대조한다. 확인할 항목은 측정 지점, 출처, 값, 단위다. 품질이 나쁘거나 수신이 끊겼을 때에는 `value=None`과 해당 `status`가 반환되는지도 확인한다.

그래픽 확장이 `("Stream 1", "Pressure")`로 압력을 찾는다면 태그 주소가 바뀌어도 변환 결과의 `target`과 `quantity`는 유지한다. 원본은 Namespace URI와 식별자로 구분한다. 변환 후 같은 대상과 항목이 두 번 나오면 `Duplicate`로 처리되므로 적용 전에 중복을 점검한다. [Kit Bridge로 전환하기](integration.md)
