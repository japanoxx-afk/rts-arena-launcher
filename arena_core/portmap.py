"""P2P 게임 포트 자동 열기 — 공유기 UPnP 포트 전달 + 윈도우 방화벽 허용.

태조왕건처럼 방장 PC 로 직접(P2P) 접속하는 게임은, NAS 로비 서버가 참가자에게 방장의 공인 IP 를 알려 주고
참가자가 그 IP 의 게임 포트(태조왕건 UDP 6112)로 들어온다. 방장 공유기가 그 포트를 막고 있으면 참가자는
방에 들어가자마자 로비로 튕긴다. 예전에는 Radmin VPN(가상 LAN)으로 피했던 문제다.

통합런처는 게임을 시작할 때:
  1) 윈도우 방화벽에 해당 포트 인바운드 허용 규칙을 만든다 (없을 때만, 관리자 권한)
  2) 공유기에 UPnP(IGD) 로 '외부 포트 → 이 PC' 전달을 요청한다
결과(성공/실패 이유/공유기가 본 외부 IP)를 돌려주고 진단 리포트에 남긴다.
게임 모듈은 p2p_ports = [("UDP", 6112)] 처럼 적으면 된다 (새 게임도 같음).
"""
import logging
import os
import re
import socket
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

log = logging.getLogger("arena")

SSDP_ADDR = ("239.255.255.250", 1900)
SEARCH_TARGETS = (
    "urn:schemas-upnp-org:device:InternetGatewayDevice:1",
    "urn:schemas-upnp-org:device:InternetGatewayDevice:2",
    "urn:schemas-upnp-org:service:WANIPConnection:1",
    "urn:schemas-upnp-org:service:WANPPPConnection:1",
)
SERVICES = (
    "urn:schemas-upnp-org:service:WANIPConnection:2",
    "urn:schemas-upnp-org:service:WANIPConnection:1",
    "urn:schemas-upnp-org:service:WANPPPConnection:1",
)
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


class UPnPError(Exception):
    pass


# ── SSDP / 장치 설명 ────────────────────────────────────
def discover(timeout=2.5) -> list:
    """공유기(IGD)의 장치 설명 주소(LOCATION) 목록."""
    found = []
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        s.settimeout(timeout)
        for st in SEARCH_TARGETS:
            msg = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\n"
                   f"MX: 2\r\nST: {st}\r\n\r\n").encode()
            s.sendto(msg, SSDP_ADDR)
        while True:
            try:
                data, _ = s.recvfrom(4096)
            except (socket.timeout, OSError):
                break
            m = re.search(rb"(?im)^location:\s*(\S+)", data)
            if m:
                loc = m.group(1).decode("ascii", "replace")
                if loc not in found:
                    found.append(loc)
    finally:
        s.close()
    return found


def _tag(el):
    return el.tag.rsplit("}", 1)[-1]


def control_url(location: str, xml_bytes: bytes):
    """장치 설명 XML 에서 (서비스 종류, 제어 URL)."""
    root = ET.fromstring(xml_bytes)
    base = next((e.text for e in root.iter() if _tag(e) == "URLBase" and e.text), None) or location
    services = {}
    for svc in (e for e in root.iter() if _tag(e) == "service"):
        fields = {_tag(c): (c.text or "").strip() for c in svc}
        if fields.get("serviceType") in SERVICES and fields.get("controlURL"):
            services[fields["serviceType"]] = urllib.parse.urljoin(base, fields["controlURL"])
    for st in SERVICES:
        if st in services:
            return st, services[st]
    raise UPnPError("공유기에 포트 전달(WANIPConnection) 기능이 없습니다")


def soap(url, service, action, args: dict, timeout=5) -> dict:
    body = "".join(f"<{k}>{v}</{k}>" for k, v in args.items())
    envelope = ('<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
                's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
                f'<u:{action} xmlns:u="{service}">{body}</u:{action}></s:Body></s:Envelope>').encode("utf-8")
    req = urllib.request.Request(url, data=envelope, method="POST", headers={
        "Content-Type": 'text/xml; charset="utf-8"', "SOAPAction": f'"{service}#{action}"'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            xml = r.read()
    except urllib.error.HTTPError as e:
        text = e.read().decode("utf-8", "replace")
        code = re.search(r"<errorCode>(\d+)</errorCode>", text)
        desc = re.search(r"<errorDescription>([^<]*)</errorDescription>", text)
        raise UPnPError(f"{action} 거부 ({code.group(1) if code else e.code} {desc.group(1) if desc else ''})".strip())
    return {_tag(e): (e.text or "") for e in ET.fromstring(xml).iter()}


def local_ip_toward(host: str) -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((host, 1900))
        return s.getsockname()[0]
    finally:
        s.close()


class Gateway:
    def __init__(self, location, service, url):
        self.location, self.service, self.url = location, service, url
        self.local_ip = local_ip_toward(urllib.parse.urlsplit(url).hostname)

    @classmethod
    def find(cls, timeout=2.5):
        locations = discover(timeout)
        if not locations:
            raise UPnPError("공유기를 찾지 못했습니다 (UPnP 가 꺼져 있거나 지원하지 않는 공유기)")
        last = None
        for loc in locations:
            try:
                with urllib.request.urlopen(loc, timeout=4) as r:
                    service, url = control_url(loc, r.read())
                return cls(loc, service, url)
            except Exception as exc:  # noqa: BLE001
                last = exc
        raise UPnPError(f"공유기 정보를 읽지 못했습니다: {last}")

    def external_ip(self) -> str:
        return soap(self.url, self.service, "GetExternalIPAddress", {}).get("NewExternalIPAddress", "")

    def add(self, proto, port, desc):
        args = {"NewRemoteHost": "", "NewExternalPort": port, "NewProtocol": proto, "NewInternalPort": port,
                "NewInternalClient": self.local_ip, "NewEnabled": 1, "NewPortMappingDescription": desc,
                "NewLeaseDuration": 0}
        try:
            soap(self.url, self.service, "AddPortMapping", args)
        except UPnPError as exc:
            if "718" not in str(exc):                         # 718 = 이미 있는 전달 규칙
                raise
            try:
                cur = soap(self.url, self.service, "GetSpecificPortMappingEntry",
                           {"NewRemoteHost": "", "NewExternalPort": port, "NewProtocol": proto})
            except UPnPError:
                raise exc
            if cur.get("NewInternalClient") != self.local_ip:
                raise UPnPError(f"{proto} {port} 은 같은 공유기의 다른 PC({cur.get('NewInternalClient')})로 "
                                "이미 전달 중입니다 (같은 집에서 두 PC 가 동시에 방장을 할 수 없음)")

    def delete(self, proto, port):
        soap(self.url, self.service, "DeletePortMapping",
             {"NewRemoteHost": "", "NewExternalPort": port, "NewProtocol": proto})


# ── 윈도우 방화벽 ───────────────────────────────────────
def _known_rules_path():
    from .paths import app_data_dir
    return app_data_dir() / "firewall_rules.json"


def _known_rules() -> set:
    try:
        import json
        return set(json.loads(_known_rules_path().read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return set()


def _remember_rule(rule):
    try:
        import json
        path = _known_rules_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(sorted(_known_rules() | {rule}), ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def firewall_allow(proto, port, name) -> str:
    """인바운드 허용 규칙이 없으면 만든다. 결과 문구.
    한 번 확인·추가한 규칙은 기억해 두고 netsh 를 다시 띄우지 않는다 (게임을 켤 때마다 netsh 로 방화벽을 건드리면
    백신이 의심한다 — PC 마다 규칙 하나에 한 번만)."""
    if os.name != "nt":
        return "방화벽: 윈도우 아님"
    rule = f"{name} {proto} {port}"
    if rule in _known_rules():
        return f"방화벽 {proto} {port}: 허용 규칙 있음 (확인해 둠)"
    try:
        shown = subprocess.run(["netsh", "advfirewall", "firewall", "show", "rule", f"name={rule}"],
                               capture_output=True, creationflags=NO_WINDOW, timeout=15)
        if shown.returncode == 0:
            _remember_rule(rule)
            return f"방화벽 {proto} {port}: 허용 규칙 있음"
        made = subprocess.run(["netsh", "advfirewall", "firewall", "add", "rule", f"name={rule}", "dir=in",
                               "action=allow", f"protocol={proto}", f"localport={port}", "profile=any"],
                              capture_output=True, creationflags=NO_WINDOW, timeout=15)
        if made.returncode == 0:
            _remember_rule(rule)
        return f"방화벽 {proto} {port}: " + ("허용 규칙 추가" if made.returncode == 0 else "규칙 추가 실패")
    except (OSError, subprocess.SubprocessError) as exc:
        return f"방화벽 {proto} {port}: 확인 실패 ({exc})"


# ── 게임 시작 때 한 번에 ────────────────────────────────
_opened = []          # (Gateway, proto, port) — 통합런처를 닫을 때 정리


def open_ports(ports, name="RTS-Arena") -> dict:
    """ports = [("UDP", 6112), ...]. {"ok": bool, "lines": [...], "external_ip": str}."""
    lines, ok = [], True
    for proto, port in ports:
        lines.append(firewall_allow(proto, port, name))
    external = ""
    try:
        gw = Gateway.find()
        try:
            external = gw.external_ip()
        except UPnPError:
            pass
        for proto, port in ports:
            try:
                gw.add(proto, port, f"{name} {proto} {port}")
                _opened.append((gw, proto, port))
                lines.append(f"공유기 {proto} {port} → {gw.local_ip}: 전달 설정됨 (UPnP)")
            except (UPnPError, OSError) as exc:
                ok = False
                lines.append(f"공유기 {proto} {port}: 실패 — {exc}")
    except (UPnPError, OSError) as exc:
        ok = False
        lines.append(f"공유기 자동 설정 실패 — {exc}")
    if external:
        lines.append(f"공유기 외부 IP: {external}"
                     + (" (사설 IP: 공유기가 두 겹이라 외부에서 접속할 수 없을 수 있음)" if _private(external) else ""))
        if _private(external):
            ok = False
    for line in lines:
        log.info("portmap: %s", line)
    return {"ok": ok, "lines": lines, "external_ip": external}


def close_ports():
    while _opened:
        gw, proto, port = _opened.pop()
        try:
            gw.delete(proto, port)
        except Exception:  # noqa: BLE001
            pass


def _private(ip: str) -> bool:
    import ipaddress
    try:
        a = ipaddress.ip_address(ip)
        return a.is_private or a.is_loopback or ipaddress.ip_address(ip) in ipaddress.ip_network("100.64.0.0/10")
    except ValueError:
        return False
