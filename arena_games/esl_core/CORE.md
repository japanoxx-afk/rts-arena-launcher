# esl_core — 조선의반격 ESL 런처 소스 복사본

- 원본: japanoxx-afk/esl@90bc44376b0e66c33c557ebf82cc30e0aa95e3b4 (ESL 런처 v0.5.15)
- `tools/sync_esl.py` 가 만든다. **직접 고치지 않는다** (다음 동기화 때 덮어써짐).
- src/: C# 원본. `arena_games/esl_engine.py`·`esl.py` 에 이식
- native/: 게임 안 DLL esl_menu.dll 소스. 빌드 때 `tools/build_esl_engine.py` 로 컴파일
