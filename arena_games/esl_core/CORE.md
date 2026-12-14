# esl_core — 조선의반격 ESL 런처 소스 복사본

- 원본: japanoxx-afk/esl@2109743cd7ca5e2c092208bd66792dc18dcc72cb (ESL 런처 v0.5.19)
- `tools/sync_esl.py` 가 만든다. **직접 고치지 않는다** (다음 동기화 때 덮어써짐).
- src/: C# 원본. `arena_games/esl_engine.py`·`esl.py` 에 이식
- native/: 게임 안 DLL esl_menu.dll 소스. 빌드 때 `tools/build_esl_engine.py` 로 컴파일
