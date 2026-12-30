# 기존 그래픽 확장을 Kit Bridge로 전환하기

현재 Kit에서는 [OPC UA Data Bridge](../../hd.opcua.bridge/docs/README.md) 하나가 수신과 변환을 맡는다. 이전 수신기와 Translator는 함께 실행하지 않는다.

1. 그래픽 확장의 `config/extension.toml`에서 이전 수신기와 Translator 의존성을 제거하고 `[dependencies]`에 `"hd.opcua.bridge" = {}`를 추가한다.
2. 측정값을 읽는 코드는 `from hd_opcua_bridge import get_latest_measurements`를 사용한다. 기존 파일 열기나 파일 변경 감시 단계는 필요 없다.
3. Bridge에서 직접 연결하거나 Windows Bridge로 저장한 프로젝트 JSON을 연다. 기존 파일의 매핑만 옮길 때는 실제 수신 목록과 대조하고 측정 대상, 항목, 단위, 출처를 확인한다.
4. 같은 시점에 받은 실측값과 해석값을 구분할 때는 `(m.origin, m.target, m.quantity)`로 찾는다. 검색한 행의 상태와 단위를 확인한 뒤 값을 사용한다.

[그래픽 확장의 연결·해제와 자동 갱신 예제](../../hd.opcua.bridge/docs/graphics.md) · [기존 버전 문서](https://github.com/ljw-8888/opcua-receiver/blob/v0.6.5/exts/hd.usda.translator/docs/integration.md)
