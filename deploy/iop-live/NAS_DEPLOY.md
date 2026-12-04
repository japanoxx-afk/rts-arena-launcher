# 임팩트 오브 파워 서버 NAS 배포 순서

삼국지천명2 서버(samchun-live)를 올린 것과 같은 방식이다. **File Station + Portainer** 만 쓴다 (이미지 빌드·SSH 없음).

## 0. 경로와 포트

| File Station | 내용 |
|---|---|
| `game-servers/iop-live/app/iop_nas_server.py` | 서버 (로비 + 홀펀칭 중개 + 방 접속 중계 + 접속자 수) |
| `game-servers/iop-live/app/iop_server/` (`main.py`, `protocol.py`) | 원본 런처의 로비 서버 (그대로) |
| `game-servers/iop-live/data/` | `accounts.sqlite3`(계정), `server.log` |

| 포트 | 용도 | 공유기에서 열기 |
|---|---|---|
| TCP **6300 · 6302 · 6305** | 로비 (게임이 번호를 고정해서 씀) | **필요** (외부 번호 = VM 번호) |
| TCP **6306** | 게임 파일 목록 (게임 시작 전 확인) | **필요** |
| UDP **6307** | 홀펀칭 중개 | **필요** |
| TCP **6307** | 방 접속 중계 | **필요** |
| TCP 6308 | 상태 JSON `/healthz` | 필요 없음 |

> 외부 포트와 VM 포트 번호가 **같아야** 한다 (게임·프록시가 그 번호로 접속한다).

## 1. File Station (https://akansas.synology.me:5001/)

1. `game-servers` 안에 새 폴더 `iop-live` → 그 안에 `app`, `data` 폴더.
2. `iop-live` 에 `compose.yaml`, `NAS_DEPLOY.md` 를 올린다.
3. `iop-live/app` 에 `iop_nas_server.py` 와 `iop_server` 폴더(파일 2개)를 올린다.

## 2. Portainer (https://akansas.synology.me:9443/)

1. 다른 스택이 6300·6302·6305·6306·6307·6308 을 쓰지 않는지 확인 (`network_mode: host`).
2. Stacks → **+ Add stack** → Name: `iop` → Web editor → `compose.yaml` 내용 전체 붙여 넣기 → **Deploy the stack**.
3. Containers → `iop-server` 가 running, 1분 뒤 **healthy**. Logs 에 아래가 보이면 정상:
   ```
   IOP NAS server 1.1: lobby TCP [6300, 6302, 6305], file list TCP 6306, relay TCP 6307, hole punching UDP 6307, status http 6308
   ```

## 3. 확인

- 같은 망: 브라우저 `http://<VM 내부 IP>:6308/healthz` → `{"ok": true, "version": "1.1", "online": 0, "rooms": 0}`
- 통합런처는 `arena.json` 의 `games.iop.server_ip` 가 이 서버 주소로 정해지면 임팩트 오브 파워를 이 서버로 접속시키고
  홀펀칭 프록시(게임 폴더 `wsock32.dll`)를 넣는다. 정해지기 전에는 예전처럼(IOP 도구에서 직접 서버 ON) 동작한다.
- 접속자 수 표시: rtsarena 스택에 `IOP_ONLINE_URL=http://host.docker.internal:6308/healthz` 추가.

## 동작 요약

- 로비: 원본 `iop_server` 그대로 (계정은 처음 로그인할 때 '회원 가입'으로 만든다).
- 방 접속(TCP 4801): 방장 게임이 방을 열면 방장 PC 의 프록시가 이 서버 TCP 6307 에 등록한다. 참가자 프록시는
  방장이 등록돼 있으면 서버를 거쳐 접속하고, 아니면 예전처럼 방장에게 직접 접속한다.
- 게임 데이터(UDP 4802): 같은 방 사람끼리 UDP 6307 로 서로의 실제 주소를 알려 직접 뚫고, 안 되면 서버가 전달한다.
- 로그: `data/server.log` — `RELAY host ready`, `RELAY <참가자> <-> host`, `P2P PUNCH`, `P2P RELAY`.

## 문제 해결

- `sqlite3.OperationalError: database is locked` 로 계속 재시작: 서버 1.0 의 문제 (NAS 공유 폴더의 파일 잠금). 1.1 은 파일 잠금 없이 연다.
  `app/iop_nas_server.py` 를 1.1 로 바꾸고 컨테이너를 재시작한다. `data/accounts.sqlite3-journal` 파일이 남아 있으면 지운다.

## 서버 1.3 — 전적 기록 (2026-12-04)

- 게임이 경기 뒤에 보내는 승·패를 `data/matches.json` 에 적는다 (사람끼리 3분 넘게 한 경기). 전적 사이트(rtsarena 0.4.0)가
  같은 볼륨의 이 파일을 1분마다 읽는다 (`IOP_MATCHES_FILE`, rtsarena compose 기본값 `/mnt/game-servers/iop-live/data/matches.json`).
- 올리는 법: `app/iop_nas_server.py` 한 파일만 바꾸고 Portainer 에서 `iop-server` 컨테이너 Restart. 스택 설정은 그대로.
- 확인: 로그 첫 줄 `IOP NAS server 1.3`, 경기 뒤 `MATCH start …` / `MATCH result …`, `http://<NAS>:6308/matches.json`.
