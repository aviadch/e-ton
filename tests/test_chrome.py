"""Exercise the real CLI and native messaging host with an isolated Chrome peer."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

from eton import chrome
from eton.__main__ import main

URL = "https://www.calcalist.co.il/market/article/example"
SECOND = "https://13tv.co.il/item/news/example/"
ROW = {
    "url": URL,
    "title": "כותרת מהמקור",
    "lead": "כותרת משנה",
    "blocks": [
        ["p", "טקסט עם <סימנים> & גרשיים."],
        ["h2", "פרק ב׳"],
        ["p", "פסקת סיום."],
    ],
}


@unittest.skipUnless(sys.platform in {"linux", "darwin"}, "Unix Chrome integration")
class NativeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        env = patch.dict(os.environ, HOME=temp.name, ETON_NO_TELEMETRY="1")
        env.start()
        self.addCleanup(env.stop)
        self.command = [sys.executable, "-m", "eton"]
        self.run_cmd("init", "--israel")
        self.run_cmd("chrome-install")
        self.script = chrome.directory() / chrome.HOST

    def run_cmd(self, *args):
        return subprocess.run([*self.command, *args], capture_output=True, check=True)

    def peer(self, *urls):
        cli = subprocess.Popen(
            [*self.command, "build", "--chrome", "--urls", *urls],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(self.cleanup_process, cli)
        msg = cli.stderr.readline()
        self.assertIn(b"Click E-Ton", msg)
        native = subprocess.Popen(
            [str(self.script), chrome.origin()],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(self.cleanup_process, native)
        request = chrome.read_frame(native.stdout)
        self.assertEqual([p["url"] for p in request["pages"]], list(urls))
        self.assertNotIn("delivery", str(request))
        return cli, native

    @staticmethod
    def cleanup_process(proc):
        if proc.poll() is None:
            proc.kill()
        proc.communicate(timeout=5)

    def test_native_round_trip_to_epub(self):
        cli, native = self.peer(URL, SECOND)
        chrome.write_frame(
            native.stdin, {"results": [ROW, {"url": SECOND, "error": "gated"}]}
        )
        self.assertEqual(chrome.read_frame(native.stdout), {"received": True})
        _, err = cli.communicate(timeout=10)
        self.assertEqual(cli.returncode, 0, err)
        self.assertIn(b"Skipped", err)
        self.assertFalse(chrome.endpoint().exists())
        self.assertFalse(list(self.home.rglob("*.html")))
        (book,) = self.home.rglob("*.epub")
        with ZipFile(book) as archive:
            page = ElementTree.fromstring(archive.read("EPUB/a1.xhtml"))
            self.assertEqual(page.find(".//{*}h1").text, ROW["title"])
            self.assertEqual(
                [
                    e.text
                    for e in page.findall(".//{*}article/{*}p")
                    if not e.get("class")
                ],
                [ROW["lead"], ROW["blocks"][0][1], ROW["blocks"][2][1]],
            )
        self.assertNotIn("פסקת סיום", book.with_name("articles.json").read_text())

    def test_refusal_has_no_output_or_fallback(self):
        cli, native = self.peer(URL)
        chrome.write_frame(native.stdin, {"cancelled": True})
        _, err = cli.communicate(timeout=5)
        self.assertIn(b"cancelled", err)
        self.assertNotEqual(cli.returncode, 0)
        self.assertFalse(list(self.home.rglob("*.epub")))

    def test_url_substitution_fails(self):
        cli, native = self.peer(URL)
        chrome.write_frame(native.stdin, {"results": [dict(ROW, url=SECOND)]})
        _, err = cli.communicate(timeout=5)
        self.assertIn(b"unexpected URL", err)
        self.assertFalse(list(self.home.rglob("*.epub")))

    def test_only_expected_extension_and_removal(self):
        config = json.loads(self.script.with_suffix(".reader.json").read_text())
        self.assertEqual(config["allowed_origins"], [chrome.origin()])
        result = subprocess.run(
            [str(self.script), "chrome-extension://other/"],
            capture_output=True,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.run_cmd("chrome-remove")
        self.assertFalse(self.script.exists())
        self.assertFalse((chrome.directory() / (chrome.HOST + ".json")).exists())

    def test_invalid_frame_or_unsafe_markup(self):
        with self.assertRaises(ValueError):
            chrome.read_frame(io.BytesIO(chrome.HEADER.pack(chrome.LIMIT + 1)))
        with (
            patch("eton.chrome.collect", return_value={}),
            self.assertRaises(ValueError),
        ):
            main(["build", "--chrome", "--front-pages", "N12"])
        cli, native = self.peer(URL)
        chrome.write_frame(
            native.stdin, {"results": [dict(ROW, blocks=[["script", "טקסט"]])]}
        )
        _, err = cli.communicate(timeout=5)
        self.assertIn(b"Invalid Chrome article block", err)
        self.assertFalse(list(self.home.rglob("*.epub")))
