"""The pages the public site hands out, and the rules it sends with them."""

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from hindsent.core.settings import Settings
from hindsent.services.public import app


class Pages(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.out = self.root / "out"
        (self.out / "_next/static").mkdir(parents=True)
        (self.out / "index.html").write_text(
            '<p>hello</p><script src="/_next/static/a.js" async=""></script><script id="x">go(1)</script>'
        )
        (self.out / "404.html").write_text("<p>nothing here</p><script>go(2)</script>")
        (self.out / "_next/static/a.js").write_text("1")
        (self.root / "secret.txt").write_text("secret")
        self.site = TestClient(app(Settings(data_dir=self.root, site_dir=self.out)))

    def test_pages_and_api_side_by_side(self):
        self.assertIn("hello", self.site.get("/?message=m_1").text)
        self.assertEqual(
            self.site.get("/api/v1/practice/messages").json()["detail"],
            "The practice mailbox isn't loaded yet.",
        )
        missing = self.site.get("/no-such-page")
        self.assertEqual((missing.status_code, "nothing here" in missing.text), (404, True))

    def test_nothing_outside_the_folder(self):
        for path in ("/../secret.txt", "/%2e%2e/secret.txt", "/..%2fsecret.txt", "/_next/../../secret.txt"):
            answer = self.site.get(path)
            self.assertEqual(answer.status_code, 404, path)
            self.assertNotEqual(answer.text, "secret")

    def test_only_our_own_scripts_run(self):
        # The two hashes are of `go(1)` and `go(2)`, worked out with openssl.
        for path in ("/", "/no-such-page", "/api/v1/practice/messages", "/_next/static/a.js"):
            headers = self.site.get(path).headers
            rules = dict(rule.split(" ", 1) for rule in headers["content-security-policy"].split("; "))
            self.assertEqual(
                rules["script-src"],
                "'self' 'sha256-0S4jiHv+l7pAiOXIh/codhmWulBCImpWwiZlu/YoY9s=' 'sha256-oopyQloGglvWmMz5jW49OLcPG4Zf/xbfwxZIQgBfJ+w='",
            )
            self.assertEqual((rules["default-src"], rules["frame-ancestors"]), ("'none'", "'none'"))
            self.assertEqual(headers["x-content-type-options"], "nosniff")

    def test_caching(self):
        cached = {
            p: self.site.get(p).headers["cache-control"]
            for p in ("/", "/_next/static/a.js", "/_next/static/b.js")
        }
        self.assertIn("immutable", cached.pop("/_next/static/a.js"))
        self.assertEqual(set(cached.values()), {"no-cache"})
        tag = self.site.get("/_next/static/a.js").headers["etag"]
        again = self.site.get("/_next/static/a.js", headers={"If-None-Match": tag})
        self.assertEqual((again.status_code, "immutable" in again.headers["cache-control"]), (304, True))

    def test_a_fault_of_ours_says_little_and_keeps_the_rules(self):
        (self.root / "practice.db").touch()  # a file without tables
        site = TestClient(app(Settings(data_dir=self.root, site_dir=self.out)), raise_server_exceptions=False)
        answer = site.get("/api/v1/practice/messages")
        self.assertEqual((answer.status_code, answer.text), (500, "Something went wrong here."))
        self.assertIn("default-src 'none'", answer.headers["content-security-policy"])
        self.assertEqual(answer.headers["x-content-type-options"], "nosniff")

    def test_changes_are_refused(self):
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            for path in ("/", "/api/v1/practice/messages"):
                self.assertEqual(self.site.request(method, path).status_code, 405)

    def test_no_pages_built_yet(self):
        site = TestClient(app(Settings(data_dir=self.root, site_dir=self.root / "none")))
        self.assertEqual(site.get("/").status_code, 404)
