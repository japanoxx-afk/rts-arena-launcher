# 삼국통일 서버 — NAS 에 올리기

1. NAS 공유 폴더 `game-servers/samguk-live/app/` 에 `samguk_nas_server.py` 를 올린다. `game-servers/samguk-live/data/` 폴더를 만든다.
2. Portainer → Stacks → Add stack → 이름 `samguk`, `compose.yaml` 내용 붙여넣기 → Deploy.
3. 공유기에서 **TCP 7104** 를 NAS 로 전달한다 (게임이 접속하는 포트). 7105 는 열지 않는다.
4. 확인: 컨테이너 로그 첫 줄 `SamGuk FreeNet server 1.0: lobby TCP 7104, status http 7105, accounts 0`,
   NAS 안에서 `http://127.0.0.1:7105/healthz` → `{"ok": true, "online": 0, "rooms": 0, ...}`.

- 계정은 게임 안 인터넷 플레이 화면에서 만든다 (`data/accounts.db`). 비밀번호는 서버에 오지 않는다 — 게임이 만든 검증값만 저장한다.
  삼국통일 전용 런처의 `accounts.db` 와 같은 형식이라 그 파일을 그대로 옮겨 써도 된다.
- 접속자 수: rtsarena 스택에 `SAMGUK_ONLINE_URL=http://host.docker.internal:7105/healthz` 를 넣으면 통합런처에 보인다.
- 전적은 없다 (게임이 경기 결과를 서버에 보내지 않는다).
- 실제 경기는 방장 PC 로 DirectPlay(TCP 47624, TCP·UDP 2300~2400) 직접 접속이다. 이 서버는 계정·채팅·방 목록만 맡는다.
  방장·참가자의 공유기가 그 포트를 막으면 방에 들어가지 못할 수 있다 — 통합런처가 게임 시작 때 UPnP 로 열어 본다. 중계는 아직 없다.
- `--public-host`: NAS 와 같은 공유기 안에서 방을 만든 사람(사설 주소로 보임)을 밖의 사람에게는 이 도메인의 주소로 내준다.
- 삼국통일 전용 런처를 쓰는 사람은 '접속 서버 IP' 에 NAS 의 IP(도메인을 푼 숫자 주소)를 넣으면 같은 서버에서 만난다.
