"""Offline browser-to-Mac handoff test. Build the web assets before running."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

from eton import onboarding
from eton.__main__ import load_profile

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "web/dist"
OFFLINE = ROOT / "dist/onboarding/index.html"
WEB_VERSION = json.loads((ROOT / "web/package.json").read_text(encoding="utf-8"))[
    "version"
]


def run():
    with sync_playwright() as playwright, TemporaryDirectory() as tmp:
        browser = playwright.chromium.launch(channel=os.getenv("ETON_TEST_CHANNEL"))
        page = browser.new_page()
        page.set_default_timeout(6000)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))

        def asset(route):
            url = urlsplit(route.request.url)
            if url.scheme == "file":
                route.continue_()
                return
            if (
                url.netloc != "eton.example"
                or route.request.method != "GET"
                or url.query
            ):
                errors.append("Unexpected network request")
                route.abort()
                return
            headers = dict(
                line.strip().split(": ", 1)
                for line in (SITE / "_headers").read_text().splitlines()[1:]
            )
            route.fulfill(
                path=SITE / (url.path.lstrip("/") or "index.html"), headers=headers
            )

        page.route("**/*", asset)
        path = Path(tmp) / "setup.json"

        def click(name):
            page.get_by_role("button", name=name, exact=True).click()

        def export():
            with page.expect_download() as event:
                click("הורדת קובץ ההגדרות")
            assert event.value.suggested_filename == "E-Ton.settings.json"
            event.value.save_as(path)
            return onboarding.read_setup(path)

        page.goto("https://eton.example/")
        badge = page.get_by_test_id("app-version")
        assert badge.is_visible()
        assert badge.get_attribute("data-version") == WEB_VERSION
        assert WEB_VERSION in badge.inner_text()
        badge.click()
        version_dialog = page.locator(".version-dialog[open]")
        version_dialog.wait_for()
        assert f"v{WEB_VERSION}" in version_dialog.inner_text()
        click("העתקת פרטי גרסה")
        page.get_by_role("button", name="פרטי הגרסה הועתקו", exact=True).wait_for()
        version_dialog.get_by_role("button", name="סגירה", exact=True).click()
        click("להכנת העיתון שלי")
        for button in page.locator(".publishers button").all():
            button.click()
        assert page.locator(".actions .primary").is_disabled()
        click("N12")
        click("הפחתה")
        click("המשך")
        click("בימים קבועים")
        page.locator('input[type="time"]').fill("09:15")
        click("המשך")
        click("שליחה לקינדל בדוא״ל")
        assert page.locator('input[type="password"]').count() == 0
        assert page.locator(".fonts-submenu").count() == 0
        click("לא, צריך להוסיף")
        assert page.locator(".fonts-submenu").is_visible()
        guide_link = page.get_by_role(
            "link", name="למדריך המלא להוספת פונטים בעברית"
        )
        assert (
            guide_link.get_attribute("href")
            == "https://noamlerner.com/he/posts/kindle_hebrew_font/"
        )
        assert page.locator(".prompt-box").count() == 0
        click("הצגת הפרומפט")
        assert "Computer Use" in page.locator(".prompt-box").inner_text()
        click("העתקת הפרומפט ל־GPT")
        page.get_by_role("button", name="הפרומפט הועתק", exact=True).wait_for()
        click("כן, יש לי")
        assert page.locator(".fonts-submenu").count() == 0
        page.get_by_placeholder("you@gmail.com").fill("test@icloud.com")
        page.get_by_placeholder("reader@kindle.com").fill("reader@example.org")
        assert page.locator(".actions .primary").is_disabled()
        page.get_by_placeholder("reader@kindle.com").fill("reader@kindle.com")
        click("המשך")
        profile, plan = export()
        assert profile["delivery"]["smtp_host"] == "smtp.mail.me.com"
        assert plan == {"time": "09:15", "days": ["sun", "mon", "tue", "wed", "thu"]}
        assert [p["name"] for p in profile["publishers"]] == ["N12"]
        assert profile["max_articles"] == 7
        click("חזרה")
        click("שמירה במחשב")
        click("חזרה")
        click("לפי בקשה")
        click("המשך")
        click("המשך")
        profile, plan = export()
        assert json.loads(path.read_text())["delivery"] == {"mode": "local"}
        assert plan is None
        home = Path(tmp) / "reader"
        onboarding.install(home, profile, plan)
        assert load_profile(home / "profile.json")["delivery"] == {"mode": "local"}
        page.set_viewport_size({"width": 375, "height": 810})
        page.goto(OFFLINE.as_uri())
        assert page.get_by_test_id("app-version").is_visible()
        assert page.get_by_test_id("app-version").get_attribute("data-version") == WEB_VERSION
        click("להכנת העיתון שלי")
        for step_index in range(3):
            if step_index == 2:
                click("לא, צריך להוסיף")
                click("הצגת הפרומפט")
                assert page.locator(".prompt-box").is_visible()
            assert page.evaluate("document.body.scrollWidth <= innerWidth")
            click("המשך")
        assert export()[1] is None
        for asset_name in ("sample.epub", "E-Ton.dmg"):
            assert (OFFLINE.parent / asset_name).is_file()
        assert page.get_by_role("link", name="הורדת היישום ל־Mac").is_visible()
        assert not errors, errors
        browser.close()
        print("Static site and offline file passed the onboarding round trip.")


if __name__ == "__main__":
    run()
