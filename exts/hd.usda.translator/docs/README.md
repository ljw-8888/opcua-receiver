# 이전 Kit 확장 · Live USDA Translator

**Kit에는 [OPC UA Data Bridge](../../hd.opcua.bridge/docs/README.md)만 설치한다.** 이전 `hd.usda.translator`의 Autoload를 끄고 확장을 비활성화한다. 그래픽 확장의 의존성과 함수 호출은 [Bridge로 전환하는 방법](integration.md)을 참고한다.

이 폴더에는 이전 USDA 형식의 파서와 Bridge에서도 쓰는 매핑 코드가 있다. 다음 내용은 저장된 파일을 확인할 때 참고한다. [기존 버전 문서](https://github.com/ljw-8888/opcua-receiver/blob/v0.6.5/exts/hd.usda.translator/docs/README.md)

## 파일에 저장된 값 확인

[Windows Translator](../../../translator/README.md)에서 **USDA 열기**로 [예제 파일](examples/telemetry.usda)을 고르고 **JSON 불러오기**에서 [예제 매핑](examples/telemetry-mapping.json)을 연다. 예제는 수신이 종료된 파일이다. [USDA 형식](../../hd.opcua.receiver/docs/README.md#usda-데이터-형식) · [원본 태그 확인](updating-the-parser.md)

## 매핑 상태

변환할 수 없는 태그의 `value`는 `None`이다. `Absent`는 매핑에는 있지만 현재 파일에서 찾지 못한 태그 수다.

| 상태 | 확인할 내용 |
|---|---|
| `Unmapped` / `Excluded` | 아직 매핑하지 않았거나 사용자가 제외한 태그다. |
| `Unit unknown` | 출력 단위가 빠졌다. |
| `Mapping changed` | 기존 경로가 사라졌거나 자료형 또는 단위가 바뀌었다. 경로만 추가된 경우에는 기존 매핑이 유지된다. |
| `Check unit` | 서버와 수신기에 지정된 단위가 다르다. |
| `Duplicate` | 같은 측정 대상과 항목에 두 태그가 연결됐다. |
