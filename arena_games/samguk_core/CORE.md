# samguk_core — 삼국통일 FreeNet 런처 소스 복사본

- 원본: japanoxx-afk/samguk@09493a602796e4567ac950b497317c6e39ad1b71 (런처 v1.14.4)
- `tools/sync_samguk.py` 가 만든다. **직접 고치지 않는다** (다음 동기화 때 덮어써짐).
- src/*Patch.cs·*.manifest: 게임 실행 파일 패치. 빌드 때 `tools/build_samguk_patcher.py` 가 그대로 컴파일
- src/ 의 나머지 C#: `arena_games/samguk_engine.py`·`samguk.py`·`samguk_server.py` 에 이식
- cnc-ddraw/: 창모드·테두리 없는 전체화면용 화면 모듈, maps/catalog.tsv: 배포 맵 목록
