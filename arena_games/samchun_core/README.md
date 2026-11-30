# samchun_core — 삼국지천명2 런처 소스 복사본

- 원본: japanoxx-afk/samchun@b347813ff97648d091df941d9b58dcbf5a989e1d (삼국지천명2 런처 v1.3.63)
- `tools/sync_samchun.py` 가 만든다. **직접 고치지 않는다** (다음 동기화 때 덮어써짐).
- tools/: 리플레이 엔진 (통합런처 exe `--samchun-replay` 로 실행)
- src/: C# 원본. 런처·게임 패치는 `arena_games/samchun_engine.py` 에 이식, 관전 도구는 빌드 때 컴파일
