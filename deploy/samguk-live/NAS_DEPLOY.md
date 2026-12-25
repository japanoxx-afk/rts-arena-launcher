# 삼국통일 서버 — NAS 에 올리기

1. NAS 공유 폴더 `game-servers/samguk-live/app/` 에 `samguk_nas_server.py` 를 올린다. `game-servers/samguk-live/data/` 폴더를 만든다.
2. Portainer → Stacks → Add stack → 이름 `samguk`, `compose.yaml` 내용 붙여넣기 → Deploy.
3. 공유기에서 **TCP 7104** (게임이 접속하는 포트)와 **TCP·UDP 7106** (경기 중계)을 NAS 로 전달한다. 7105 는 열지 않는다.
4. 확인: 컨테이너 로그 첫 줄 `SamGuk FreeNet server 1.1: lobby TCP 7104, status http 7105, relay TCP+UDP 7106, accounts 0`,
   NAS 안에서 `http://127.0.0.1:7105/healthz` → `{"ok": true, "online": 0, "rooms": 0, ...}`.

- 계정은 게임 안 인터넷 플레이 화면에서 만든다 (`data/accounts.db`). 비밀번호는 서버에 오지 않는다 — 게임이 만든 검증값만 저장한다.
  삼국통일 전용 런처의 `accounts.db` 와 같은 형식이라 그 파일을 그대로 옮겨 써도 된다.
- 접속자 수: rtsarena 스택에 `SAMGUK_ONLINE_URL=http://host.docker.internal:7105/healthz` 를 넣으면 통합런처에 보인다.
- 전적은 없다 (게임이 경기 결과를 서버에 보내지 않는다).
- 경기 중계 (1.1): 실제 경기는 원래 방장·참가자 PC 끼리 DirectPlay(TCP 47624, TCP·UDP 2300~2400)로 직접 붙어 공유기 뒤에서는 포트를 열어야 했다.
  통합런처로 띄운 게임은 그 연결을 모두 이 서버(7106)로 돌린다 → 공유기 설정이 필요 없다 (경기 자료가 NAS 를 거친다).
  `/healthz` 의 `relay` 에 접속 수·연결 수가 나온다. 방장·참가자가 모두 통합런처여야 중계로 이어진다 — 전용 런처 사용자에게는 예전처럼 직접 간다.
  이미 1.0 을 올렸다면: `app/samguk_nas_server.py` 를 바꿔 올리고, 스택의 command 에 `"--relay-port", "7106"` 을 넣어(새 compose.yaml) 다시 배포.
- `--public-host`: NAS 와 같은 공유기 안에서 방을 만든 사람(사설 주소로 보임)을 밖의 사람에게는 이 도메인의 주소로 내준다.
- 삼국통일 전용 런처를 쓰는 사람은 '접속 서버 IP' 에 NAS 의 IP(도메인을 푼 숫자 주소)를 넣으면 같은 서버에서 만난다.
