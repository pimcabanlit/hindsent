"""Its public front door passes each visit to the public site and its answer back, and keeps nothing."""

import http.client
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

from hindsent.services import front


class Site(BaseHTTPRequestHandler):
    """Stands in for the public site: says back what reached it."""

    protocol_version = "HTTP/1.1"
    seen: ClassVar[list] = []

    def log_message(self, *args):
        pass

    def answer(self, body: bytes = b""):
        Site.seen.append(
            {"method": self.command, "path": self.path, "headers": dict(self.headers), "body": body}
        )
        out = b"<!doctype html><p>hi</p>" if self.path != "/api/v1/waitlist" else b'{"ok":true}'
        self.send_response(200 if self.path != "/missing" else 404)
        self.send_header(
            "content-type", "text/html" if self.path != "/api/v1/waitlist" else "application/json"
        )
        self.send_header("content-security-policy", "default-src 'self'")
        self.send_header("content-length", str(len(out)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(out)

    def do_GET(self):
        self.answer()

    def do_HEAD(self):
        self.answer()

    def do_POST(self):
        self.answer(self.rfile.read(int(self.headers.get("content-length", "0"))))


def serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class TheFront(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.site = serve(Site)
        target = f"127.0.0.1:{cls.site.server_address[1]}"
        cls.handler = type("F", (front.Front,), {"target": target})
        cls.front = serve(cls.handler)

    @classmethod
    def tearDownClass(cls):
        cls.front.shutdown()
        cls.site.shutdown()

    def setUp(self):
        Site.seen.clear()

    def ask(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.front.server_address[1], timeout=5)
        conn.request(method, path, body=body, headers=headers or {})
        answer = conn.getresponse()
        data = answer.read()
        conn.close()
        return answer, data

    def test_a_page_comes_back_with_its_headers(self):
        answer, data = self.ask(
            "GET", "/try/?x=1", headers={"fly-client-ip": "203.0.113.9", "accept": "text/html"}
        )
        self.assertEqual(answer.status, 200)
        self.assertEqual(data, b"<!doctype html><p>hi</p>")
        self.assertEqual(answer.getheader("content-security-policy"), "default-src 'self'")
        self.assertEqual(Site.seen[0]["path"], "/try/?x=1")
        self.assertEqual(Site.seen[0]["headers"]["fly-client-ip"], "203.0.113.9")

    def test_a_missing_page_keeps_its_status(self):
        answer, _ = self.ask("GET", "/missing")
        self.assertEqual(answer.status, 404)

    def test_the_waitlist_gets_the_body_and_its_browser_headers(self):
        body = json.dumps({"email": "ana@example.com", "website": ""}).encode()
        headers = {
            "content-type": "application/json",
            "sec-fetch-site": "same-origin",
            "connection": "keep-alive",
        }
        answer, data = self.ask("POST", "/api/v1/waitlist", body=body, headers=headers)
        self.assertEqual((answer.status, data), (200, b'{"ok":true}'))
        seen = Site.seen[0]
        self.assertEqual(seen["body"], body)
        self.assertEqual(seen["headers"]["sec-fetch-site"], "same-origin")
        self.assertEqual(seen["headers"]["content-type"], "application/json")

    def test_a_big_body_is_refused_before_the_site(self):
        answer, _ = self.ask("POST", "/api/v1/waitlist", body=b"x" * (front.BODY_MAX + 1))
        self.assertEqual(answer.status, 413)
        self.assertEqual(Site.seen, [])

    def test_a_full_address_is_refused(self):
        answer, _ = self.ask("GET", "http://elsewhere.example/")
        self.assertEqual(answer.status, 400)
        self.assertEqual(Site.seen, [])

    def test_head_has_no_body(self):
        answer, data = self.ask("HEAD", "/")
        self.assertEqual((answer.status, data), (200, b""))

    def test_no_site_is_a_502(self):
        lost = serve(type("G", (front.Front,), {"target": "127.0.0.1:9"}))
        try:
            conn = http.client.HTTPConnection("127.0.0.1", lost.server_address[1], timeout=30)
            conn.request("GET", "/")
            self.assertEqual(conn.getresponse().status, 502)
            conn.close()
        finally:
            lost.shutdown()

    def test_hop_headers_stay_on_their_leg(self):
        self.assertEqual(
            front.passed_on({"Connection": "x-drop", "X-Drop": "1", "Upgrade": "h2c", "Accept": "*/*"}),
            {"Accept": "*/*"},
        )


if __name__ == "__main__":
    unittest.main()
