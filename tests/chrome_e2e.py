"""Opt-in integration test. Uses a throwaway Chrome for Testing profile and synthetic pages."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright

from eton import chrome

URL = "https://www.calcalist.co.il/market/article/test"
SAMPLE = """<!doctype html><html lang="he" dir="rtl"><meta charset="utf-8">
<article><h1>כותרת מדויקת</h1><h2 class="subTitle">כותרת משנה</h2>
<div class="article-body"><p>פסקה עם <b>הדגשה</b>!</p>
<aside>פרסומת</aside><p hidden>מוסתר</p><h2>המשך</h2>
<p>פסקה שנייה עם 5% &amp; AI.</p></div></article></html>"""


def test_chrome():
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp, sync_playwright() as pw:
        root = Path(tmp)
        env = {
            **os.environ,
            "HOME": tmp,
            "CFFIXED_USER_HOME": tmp,
            "XDG_CONFIG_HOME": str(root / ".config"),
            "ETON_NO_TELEMETRY": "1",
        }
        command = [sys.executable, "-m", "eton"]
        for args in [["init", "--israel"], ["chrome-install"]]:
            subprocess.run([*command, *args], env=env, check=True)
        # Native hosts are located relative to the disposable user-data directory.
        (config,) = root.rglob(chrome.HOST + ".json")
        folder = root / "profile" / "NativeMessagingHosts"
        folder.mkdir(exist_ok=True, parents=True)
        shutil.copy2(config, folder / config.name)
        extension = root / "extension"
        shutil.copytree(chrome.ROOT / "chrome", extension)
        # Headless Chrome cannot display a native optional-permission dialog.
        # Pre-grant only the fixture origin in the disposable extension copy.
        manifest = chrome.manifest()
        origin = "https://www.calcalist.co.il/*"
        manifest["optional_host_permissions"].remove(origin)
        manifest["host_permissions"] = [origin]
        (extension / "manifest.json").write_text(json.dumps(manifest))
        browser = pw.chromium.launch_persistent_context(
            str(root / "profile"),
            env=env,
            headless=True,
            executable_path=os.environ.get(
                "ETON_TEST_CHROME", pw.chromium.executable_path
            ),
            args=[
                "--host-resolver-rules=MAP * ~NOTFOUND",
                f"--disable-extensions-except={extension}",
                f"--load-extension={extension}",
            ],
        )
        visits = []

        browser.on(
            "pageerror", lambda err: print("fixture error", str(err)[:140], flush=True)
        )

        def fixture(route):

            if route.request.url == URL:
                visits.append(URL)
                route.fulfill(
                    status=200, content_type="text/html; charset=utf-8", body=SAMPLE
                )
            elif route.request.url.startswith("chrome-extension://"):
                route.continue_()
            else:
                route.abort()

        browser.route("**/*", fixture)
        try:
            for approve in (False, True):
                cli = subprocess.Popen(
                    [*command, "build", "--chrome", "--urls", URL],
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
                try:
                    assert b"Click E-Ton" in cli.stderr.readline()
                    review = browser.new_page()
                    review.goto(chrome.origin() + "review.html")
                    try:
                        expect(review.locator("#pages")).to_contain_text(
                            URL, timeout=8000
                        )
                    except AssertionError:
                        print(
                            "Browser connection status:",
                            review.locator("#status").inner_text(),
                        )
                        raise
                    assert not visits
                    if approve:
                        review.locator("#approve").click()
                        expect(review.locator("#status")).to_contain_text(
                            "הועבר", timeout=30000
                        )
                    else:
                        review.locator("#cancel").click()
                    _, err = cli.communicate(timeout=8)
                    if not approve:
                        assert (
                            cli.returncode
                            and not visits
                            and not list(root.rglob("*.epub"))
                        )
                    else:
                        assert cli.returncode == 0, err.decode()
                        assert visits == [URL]
                        assert all(p.url != URL for p in browser.pages)
                        (book,) = root.rglob("*.epub")
                        with ZipFile(book) as archive:
                            doc = ElementTree.fromstring(archive.read("EPUB/a1.xhtml"))
                        assert doc.find(".//{*}h1").text == "כותרת מדויקת"
                        paragraphs = [
                            e.text
                            for e in doc.find(".//{*}article")
                            if e.tag.endswith(("}p", "}h2")) and not e.get("class")
                        ]
                        assert paragraphs == [
                            "כותרת משנה",
                            "פסקה עם הדגשה!",
                            "המשך",
                            "פסקה שנייה עם 5% & AI.",
                        ], paragraphs
                    review.close()
                finally:
                    if cli.poll() is None:
                        cli.kill()
                    cli.communicate(timeout=5)
        finally:
            browser.close()
        print(
            "Chrome fixture passed: cancellation, approved import, Hebrew fidelity and tab cleanup"
        )


if __name__ == "__main__":
    test_chrome()
