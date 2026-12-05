# 천년의신화 서버 — NAS 에 올리기

1. NAS 공유 폴더 `game-servers/mmyth-live/app/` 에 `mmyth_nas_server.py` 를 올린다. `game-servers/mmyth-live/data/` 폴더를 만든다.
2. Portainer → Stacks → Add stack → 이름 `mmyth`, `compose.yaml` 내용 붙여넣기 → Deploy.
3. 공유기에서 **TCP 6114** 를 NAS 로 전달한다 (게임이 접속하는 포트 — 원래 6112 인데 태조왕건 서버와 겹쳐 통합런처가 게임 쪽을 6114 로 바꾼다). 6113 은 열지 않는다.
   **TCP 와 UDP 6116** 도 NAS 로 전달한다 (경기 중계 — 1.3 부터. 스택 설정은 바꿀 것 없이 `app/mmyth_nas_server.py` 만 올리고 다시 시작하면 뜬다).
4. 확인: 컨테이너 로그 첫 줄 `MMyth NAS server 1.6: HQnet lobby TCP 6114, status http 6113, relay TCP+UDP 6116`, NAS 안에서 `http://127.0.0.1:6113/healthz`.

- 계정은 게임 안 [등록] 화면에서 만든다 (`data/accounts.sqlite3`). 비밀번호는 PBKDF2 로만 저장한다.
- 전적: 경기 결과가 오면 `data/matches.json` 에 적는다. 전적 사이트(rtsarena)가 같은 볼륨의 이 파일을 읽는다
  (`MMYTH_MATCHES_FILE`, rtsarena compose 기본값 `/mnt/game-servers/mmyth-live/data/matches.json`).
- 접속자 수: rtsarena 스택의 `MMYTH_ONLINE_URL` (기본값 `http://host.docker.internal:6113/healthz`).
- 경기 자체는 방장 PC 로 DirectPlay(TCP 47624, TCP·UDP 2300~2400) 직접 접속이다. 방장 공유기가 그 포트를 막으면
  다른 사람이 방에 들어가지 못한다 — 통합런처가 게임 시작 때 UPnP 로 열어 본다. 홀펀칭·중계는 아직 없다.
