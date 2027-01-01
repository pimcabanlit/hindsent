"""Its public front door: the Sprite `fleur`'s public address, passing each visit to the public site on the main Sprite.

The public site's own address names the Fly organization, which is Pim's name (Jan 1), and a Sprite's short address
reaches only its `http` service, which on the main Sprite is the owner's own site. So a small Sprite, `fleur`, with no
connector and no network but one service grant, serves its short address and hands every request to the main Sprite's
`public` service at `http://public--hindsent-main.sprite.internal/`, and its answer back, unchanged.

It keeps nothing and logs no address or body: only the method, the path's first part and the status, for its own
checks. Python's standard library only, so it needs nothing installed on that Sprite.

    python3 -m hindsent.services.front --port 8080
"""

from __future__ import annotations

import argparse
import http.client
import logging
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

TARGET = "public--hindsent-main.sprite.internal"
BODY_MAX = 16_384  # the waitlist's JSON is far smaller; the public site caps it again
TIMEOUT = 20  # seconds; the call can wake the main Sprite
HOP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
    "host",
    "content-length",
}

log = logging.getLogger("fleur-front")


def passed_on(headers) -> dict[str, str]:
    """The request's headers without the hop-by-hop ones, which belong to this leg alone."""
    said = next((v for k, v in headers.items() if k.lower() == "connection"), "")
    named = {h.strip().lower() for h in said.split(",") if h.strip()}
    return {k: v for k, v in headers.items() if k.lower() not in HOP and k.lower() not in named}


class Front(BaseHTTPRequestHandler):
    server_version = "fleur"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    target = TARGET

    def log_message(self, format, *args):
        pass  # the default line holds the visitor's address; ours holds none

    def do_GET(self):
        self.forward(None)

    def do_HEAD(self):
        self.forward(None)

    def do_POST(self):
        try:
            size = int(self.headers.get("content-length", "0"))
        except ValueError:
            size = -1
        if size < 0 or size > BODY_MAX or self.headers.get("transfer-encoding"):
            self.refuse(413)
            return
        self.forward(self.rfile.read(size))

    def refuse(self, status: int) -> None:
        self.send_response(status)
        self.send_header("content-length", "0")
        self.send_header("connection", "close")
        self.end_headers()
        self.close_connection = True

    def forward(self, body: bytes | None) -> None:
        path = urlsplit(self.path)
        if path.scheme or path.netloc or not self.path.startswith("/"):
            self.refuse(400)
            return
        first = "/" + self.path.lstrip("/").split("/", 1)[0].split("?", 1)[0][:24]
        headers = passed_on(self.headers)
        headers["host"] = self.target
        if body is not None:
            headers["content-length"] = str(len(body))
        conn = http.client.HTTPConnection(self.target, timeout=TIMEOUT)
        try:
            conn.request(self.command, self.path, body=body, headers=headers)
            answer = conn.getresponse()
            data = answer.read()
        except (OSError, http.client.HTTPException):
            log.warning("%s %s unreachable", self.command, first)
            self.refuse(502)
            return
        finally:
            conn.close()
        self.send_response(answer.status)
        for k, v in answer.getheaders():
            if k.lower() not in HOP:
                self.send_header(k, v)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)
        log.info("%s %s %s", self.command, first, answer.status)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--target", default=TARGET)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    Front.target = args.target
    ThreadingHTTPServer(("0.0.0.0", args.port), Front).serve_forever()


if __name__ == "__main__":
    main()
