# mmyth_core — 천년의신화 런처 소스 복사본

- 원본: japanoxx-afk/1000year@1fb9b4901428a52d1d59c2c03e4e85a075b2e9bf (천년의신화 런처 v0.7.6)
- `tools/sync_mmyth.py` 가 만든다. **직접 고치지 않는다** (다음 동기화 때 덮어써짐).
- src/: C# 원본. `arena_games/mmyth_engine.py`·`mmyth.py` 에 이식
- native/: 게임 엔진 MythReplay.dll 소스. 빌드 때 `tools/build_mmyth_engine.py` 로 컴파일
- compat/: 실행 파일 패치 레시피, third-party/: cnc-ddraw
