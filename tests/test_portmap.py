"""P2P 게임 포트 자동 열기: 공유기(UPnP IGD) 설명 해석, 포트 전달 요청, 다른 PC 와 겹칠 때 안내."""
import re
import sys
import threading
import unittest
from unittest import mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from arena_core import portmap  # noqa: E402
from arena_games import MODULES  # noqa: E402

SVC = "urn:schemas-upnp-org:service:WANIPConnection:1"
DESC = f"""<?xml version="1.0"?><root xmlns="urn:schemas-upnp-org:device-1-0"><device><deviceList><device>
<deviceList><device><serviceList>
<service><serviceType>urn:schemas-upnp-org:service:WANCommonInterfaceConfig:1</serviceType><controlURL>/cmn</controlURL></service>
<service><serviceType>{SVC}</serviceType><controlURL>/ctl/IPConn</controlURL></service>
</serviceList></device></deviceList></device></deviceList></device></root>"""


class FakeIGD(BaseHTTPRequestHandler):
    def do_GET(self):
        self._send(200, DESC)

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        action = re.search(r"<u:(\w+)", body).group(1)
        self.server.calls.append((action, body))
        if action == "GetExternalIPAddress":
            return self._send(200, self._resp(action, "<NewExternalIPAddress>116.46.25.191</NewExternalIPAddress>"))
        if action == "AddPortMapping" and self.server.taken:
            return self._send(500, "<s:Envelope><s:Body><s:Fault><detail><UPnPError><errorCode>718</errorCode>"
                                   "<errorDescription>ConflictInMappingEntry</errorDescription></UPnPError></detail>"
                                   "</s:Fault></s:Body></s:Envelope>")
        if action == "GetSpecificPortMappingEntry":
            return self._send(200, self._resp(action, "<NewInternalClient>192.168.0.77</NewInternalClient>"))
        self._send(200, self._resp(action, ""))

    @staticmethod
    def _resp(action, inner):
        return (f'<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body>'
                f'<u:{action}Response xmlns:u="{SVC}">{inner}</u:{action}Response></s:Body></s:Envelope>')

    def _send(self, code, text):
        b = text.encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def log_message(self, *a):
        pass


class PortmapTest(unittest.TestCase):
    def setUp(self):
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeIGD)
        self.srv.calls, self.srv.taken = [], False
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.loc = f"http://127.0.0.1:{self.srv.server_address[1]}/rootDesc.xml"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()

    def gateway(self):
        service, url = portmap.control_url(self.loc, DESC.encode())
        self.assertEqual((service, url), (SVC, self.loc.rsplit("/", 1)[0] + "/ctl/IPConn"))
        return portmap.Gateway(self.loc, service, url)

    def test_add_mapping_to_this_pc(self):
        gw = self.gateway()
        self.assertEqual(gw.external_ip(), "116.46.25.191")
        gw.add("UDP", 6112, "RTS-Arena 태조왕건 UDP 6112")
        action, body = self.srv.calls[-1]
        self.assertEqual(action, "AddPortMapping")
        for part in ("<NewExternalPort>6112</NewExternalPort>", "<NewProtocol>UDP</NewProtocol>",
                     f"<NewInternalClient>{gw.local_ip}</NewInternalClient>"):
            self.assertIn(part, body)
        gw.delete("UDP", 6112)
        self.assertEqual(self.srv.calls[-1][0], "DeletePortMapping")

    def test_conflict_with_other_pc_is_explained(self):
        gw = self.gateway()
        self.srv.taken = True
        with self.assertRaises(portmap.UPnPError) as ctx:
            gw.add("UDP", 6112, "x")
        self.assertIn("192.168.0.77", str(ctx.exception))

    def test_double_router_opens_the_outer_one_too(self):
        """안쪽 공유기의 바깥 주소가 사설 IP → 바깥 공유기에 '안쪽 공유기 주소로' 전달을 건다."""
        service, url = portmap.control_url(self.loc, DESC.encode())
        seen = {}

        def find(timeout=2.5, target=None, client=None, guess=True):
            seen.update(target=target, client=client)
            return portmap.Gateway(self.loc, service, url, client)
        lines = []
        with mock.patch.object(portmap.Gateway, "find", side_effect=find):
            ok = portmap._open_outer([("TCP", 2560)], "RTS-Arena", "192.168.219.100", lines)
        portmap._opened.clear()
        self.assertTrue(ok, lines)
        self.assertEqual(seen, {"target": "192.168.219.1", "client": "192.168.219.100"})
        self.assertIn("<NewInternalClient>192.168.219.100</NewInternalClient>",
                      [b for a, b in self.srv.calls if a == "AddPortMapping"][-1])

    def test_double_router_without_upnp_tells_what_to_open(self):
        lines = []
        with mock.patch.object(portmap.Gateway, "find", side_effect=portmap.UPnPError("없음")):
            self.assertFalse(portmap._open_outer([("TCP", 2560)], "x", "192.168.219.100", lines))
        self.assertIn("192.168.219.1", lines[-1])
        self.assertIn("192.168.219.100", lines[-1])

    def test_private_external_ip_detected(self):
        self.assertTrue(portmap._private("192.168.0.1"))
        self.assertTrue(portmap._private("100.64.3.4"))          # 통신사 공유 IP (CGNAT)
        self.assertFalse(portmap._private("116.46.25.191"))

    def test_wanggeon_declares_p2p_port(self):
        wg = next(m for m in MODULES if m.id == "wanggeon")
        self.assertEqual(wg.p2p_ports, [("UDP", 6112)])


if __name__ == "__main__":
    unittest.main()
