# wanggun_core — 태조왕건 런처 소스 복사본

- 원본: 태조왕건 런처 개발 폴더 (GitHub 에 올리지 않은 소스) (태조왕건 런처 v0.90074)
- `tools/sync_wanggun.py` 가 만든다. **직접 고치지 않는다** (다음 동기화 때 덮어써짐).
- `runtime-patches.zip` (게임 수정 데이터)는 저장소에 없다. 빌드 때 `tools/fetch_wanggun_data.py` 가
  태조왕건 런처 Release exe 에서 꺼내 UPSTREAM.json 의 SHA-256 과 맞춰 본다.
- 통합런처 연결부: `arena_games/wanggun_engine.py`
