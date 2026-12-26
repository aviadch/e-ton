"""PR visual verification suite for E-Ton.

Runs end-to-end verification across E-Ton's user-facing surfaces, captures
screenshots and animated GIF walkthroughs, and generates an HTML gallery plus
a GitHub-flavored Markdown PR summary.

Usage:
    .venv/bin/python -m tests.visual_verify
    .venv/bin/python -m tests.visual_verify --out verification-report
    .venv/bin/python -m tests.visual_verify --scenarios onboarding_desktop epub_reader
    .venv/bin/python -m tests.visual_verify --render-only --out verification-report \
        --asset-base-url https://github.com/owner/repo/blob/pr-verification-assets/pr-1/abc1234 \
        --asset-query raw=true
"""

from __future__ import annotations

import argparse
import contextlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree
from zipfile import ZipFile

from eton import chrome, onboarding
from eton.__main__ import load_profile

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "web/dist"
OFFLINE = ROOT / "dist/onboarding/index.html"
DEFAULT_OUT = ROOT / "verification-report"
COMMENT_MARKER = "<!-- eton-pr-verify -->"

CHROME_FIXTURE_URL = "https://www.calcalist.co.il/market/article/test"
CHROME_FIXTURE_HTML = """<!doctype html><html lang="he" dir="rtl"><meta charset="utf-8">
<article><h1>כותרת מדויקת</h1><h2 class="subTitle">כותרת משנה</h2>
<div class="article-body"><p>פסקה עם <b>הדגשה</b>!</p>
<aside>פרסומת</aside><p hidden>מוסתר</p><h2>המשך</h2>
<p>פסקה שנייה עם 5% &amp; AI.</p></div></article></html>"""


@dataclass
class CaptureItem:
    file: str
    title: str
    caption: str = ""
    kind: str = "screenshot"  # "screenshot" or "gif"
    width: int | None = None
    height: int | None = None


@dataclass
class ScenarioResult:
    id: str
    title: str
    description: str
    status: str = "passed"  # "passed", "failed", "skipped"
    duration_s: float = 0.0
    checks: list[str] = field(default_factory=list)
    gif: CaptureItem | None = None
    screenshots: list[CaptureItem] = field(default_factory=list)
    error: str | None = None


def git_info() -> dict[str, str]:
    info = {"sha": "", "short_sha": "", "branch": ""}
    env_sha = os.environ.get("ETON_VERIFY_SHA", "").strip()
    if env_sha:
        info["sha"] = env_sha
        info["short_sha"] = env_sha[:7]
    for key, args in (
        ("sha", ["git", "rev-parse", "HEAD"]),
        ("short_sha", ["git", "rev-parse", "--short", "HEAD"]),
        ("branch", ["git", "rev-parse", "--abbrev-ref", "HEAD"]),
    ):
        if info[key]:
            continue
        try:
            proc = subprocess.run(
                args,
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=True,
                timeout=5,
            )
            info[key] = proc.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
    return info


def find_chromium_binary(playwright_chromium_path: str | None = None) -> tuple[str | None, str | None]:
    """Return (executable_path, channel) for launching Chromium reliably."""
    env_chrome = os.environ.get("ETON_TEST_CHROME")
    if env_chrome and Path(env_chrome).is_file():
        return env_chrome, None

    env_channel = os.environ.get("ETON_TEST_CHANNEL")
    if env_channel:
        return None, env_channel

    if playwright_chromium_path and Path(playwright_chromium_path).is_file():
        return playwright_chromium_path, None

    # Fall back to any cached Playwright Chromium binary (helpful after minor Playwright bumps).
    cache_roots = [
        Path.home() / "Library/Caches/ms-playwright",
        Path.home() / ".cache/ms-playwright",
    ]
    candidates: list[Path] = []
    for cache_root in cache_roots:
        if not cache_root.is_dir():
            continue
        for pattern in (
            "chromium-*/chrome-mac-*/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing",
            "chromium-*/chrome-linux/chrome",
            "chromium-*/chrome-linux64/chrome",
        ):
            candidates.extend(sorted(cache_root.glob(pattern), reverse=True))
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate), None

    return None, "chrome"


def find_extension_chromium(playwright_chromium_path: str | None = None) -> str:
    """Return a Chromium executable that supports --load-extension."""
    exe, _ = find_chromium_binary(playwright_chromium_path)
    if exe:
        return exe
    if playwright_chromium_path:
        return playwright_chromium_path
    raise RuntimeError(
        "No Chromium binary found for extension verification. "
        "Run `.venv/bin/python -m playwright install chromium` or set ETON_TEST_CHROME."
    )


def convert_webm_to_gif(
    webm_path: Path,
    gif_path: Path,
    *,
    width: int = 800,
    fps: int = 6,
    max_bytes: int = 3_800_000,
) -> bool:
    """Convert a Playwright WebM recording into a crisp, GitHub-safe animated GIF.

    GitHub's camo proxy rejects inline PR images above ~5 MB, so if the first
    encode exceeds ``max_bytes`` we automatically retry with a smaller preset.
    """
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not webm_path.is_file() or webm_path.stat().st_size == 0:
        return False

    gif_path.parent.mkdir(parents=True, exist_ok=True)
    presets = [
        (width, fps, 64),
        (min(width, 640), max(4, fps - 2), 48),
        (min(width, 520), 3, 32),
    ]
    for target_w, target_fps, colors in presets:
        vf = (
            f"fps={target_fps},scale={target_w}:-1:flags=lanczos,"
            f"split[s0][s1];"
            f"[s0]palettegen=max_colors={colors}:stats_mode=diff[p];"
            f"[s1][p]paletteuse=dither=none:diff_mode=rectangle"
        )
        cmd = [
            ffmpeg,
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(webm_path),
            "-vf",
            vf,
            "-loop",
            "0",
            str(gif_path),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0 or not gif_path.is_file():
            return False
        size = gif_path.stat().st_size
        if 0 < size <= max_bytes:
            return True
    return gif_path.is_file() and gif_path.stat().st_size > 0


def site_file(path: str) -> Path:
    """Map a URL path to a built file, adding `.html` to page addresses like the host does."""
    file = SITE / (path.lstrip("/") or "index.html")
    return file if file.suffix else file.with_suffix(".html")


def _serve_static_site(route, errors: list[str]) -> None:
    url = urlsplit(route.request.url)
    if url.scheme == "file":
        route.continue_()
        return
    if url.netloc != "eton.example" or route.request.method != "GET" or url.query:
        errors.append(f"Unexpected network request: {route.request.method} {route.request.url}")
        route.abort()
        return
    headers = dict(
        line.strip().split(": ", 1)
        for line in (SITE / "_headers").read_text().split("\n\n")[0].splitlines()[1:]
    )
    route.fulfill(path=site_file(url.path), headers=headers)


def _pause(page, ms: int, enabled: bool) -> None:
    if enabled and ms > 0:
        page.wait_for_timeout(ms)


def _capture(
    page,
    out_dir: Path,
    rel_file: str,
    title: str,
    caption: str,
    *,
    full_page: bool = False,
) -> CaptureItem:
    dest = out_dir / rel_file
    dest.parent.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(dest), full_page=full_page)
    vp = page.viewport_size or {}
    return CaptureItem(
        file=rel_file,
        title=title,
        caption=caption,
        kind="screenshot",
        width=vp.get("width"),
        height=vp.get("height"),
    )


def _record_failure(
    result: ScenarioResult,
    exc: BaseException,
    page=None,
    out_dir: Path | None = None,
    rel_file: str = "",
    title: str = "",
    *,
    full_page: bool = False,
) -> None:
    result.status = "failed"
    result.error = str(exc)
    if page is not None and out_dir is not None and rel_file:
        with contextlib.suppress(Exception):
            result.screenshots.append(
                _capture(page, out_dir, rel_file, title, str(exc), full_page=full_page)
            )


def verify_onboarding_desktop(
    playwright, out_dir: Path, *, record_gifs: bool = True
) -> ScenarioResult:
    result = ScenarioResult(
        id="onboarding_desktop",
        title="Onboarding Wizard (Desktop)",
        description="Full Hebrew setup wizard flow on desktop: publishers, schedule, email delivery, Kindle Hebrew fonts guide + GPT prompt, JSON export & Mac installer round-trip.",
    )
    t0 = time.monotonic()

    if not (SITE / "index.html").is_file():
        result.status = "failed"
        result.error = (
            f"Missing built static site at {SITE / 'index.html'}. "
            "Run `npm --prefix web run build` first."
        )
        result.duration_s = round(time.monotonic() - t0, 2)
        return result

    exe, channel = find_chromium_binary(playwright.chromium.executable_path)
    launch_kwargs: dict[str, object] = {"headless": True}
    if exe:
        launch_kwargs["executable_path"] = exe
    elif channel:
        launch_kwargs["channel"] = channel

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        video_dir = tmp_path / "video"
        browser = playwright.chromium.launch(**launch_kwargs)
        context_kwargs: dict[str, object] = {
            "viewport": {"width": 1280, "height": 860},
            "accept_downloads": True,
            "permissions": ["clipboard-read", "clipboard-write"],
        }
        if record_gifs:
            context_kwargs["record_video_dir"] = str(video_dir)
            context_kwargs["record_video_size"] = {"width": 1280, "height": 860}

        context = browser.new_context(**context_kwargs)
        page = context.new_page()
        page.set_default_timeout(8000)
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(f"pageerror: {exc}"))
        page.on(
            "console",
            lambda msg: errors.append(f"console.error: {msg.text}")
            if msg.type == "error"
            else None,
        )
        page.route("**/*", lambda route: _serve_static_site(route, errors))

        def click(name: str) -> None:
            page.get_by_role("button", name=name, exact=True).click()

        settings_path = tmp_path / "E-Ton.settings.json"

        def export_setup():
            with page.expect_download() as event:
                click("הורדת קובץ ההגדרות")
            assert event.value.suggested_filename == "E-Ton.settings.json"
            event.value.save_as(settings_path)
            return onboarding.read_setup(settings_path)

        video_path: Path | None = None
        try:
            page.goto("https://eton.example/")
            page.locator("h1").wait_for()
            _pause(page, 600, record_gifs)
            result.screenshots.append(
                _capture(
                    page,
                    out_dir,
                    "screenshots/01-welcome-desktop.png",
                    "Welcome Page (Desktop)",
                    "The install command is the main action, beside the Kindle preview.",
                )
            )
            result.checks.append("Welcome page rendered offline with zero network leaks")

            if (SITE / "E-Ton.dmg").is_file():
                box = page.locator(".get-command").bounding_box()
                assert box["y"] + box["height"] <= 860, "Install command is below the fold"
                click("העתקה")
                page.get_by_role("button", name="הועתק", exact=True).wait_for()
                assert (
                    page.evaluate("navigator.clipboard.readText()")
                    == "curl -fsSL https://e-ton.netlify.app/install.sh | bash"
                )
                _pause(page, 700, record_gifs)
                result.screenshots.append(
                    _capture(
                        page,
                        out_dir,
                        "screenshots/01b-welcome-copied.png",
                        "Welcome Page — Command Copied",
                        "One click copies the install command. The web form stays available as a secondary path.",
                    )
                )
                result.checks.append("Install command is visible without scrolling and copies exactly")

            # The settings are a page with its own address
            title = page.title()
            page.goto("https://eton.example/settings")
            page.get_by_role("heading", name="מה נקרא היום?").wait_for()
            settings_title = page.title()
            assert settings_title != title
            _pause(page, 500, record_gifs)
            result.screenshots.append(
                _capture(
                    page,
                    out_dir,
                    "screenshots/01c-settings-page.png",
                    "Settings Page — Opened Directly",
                    "https://e-ton.netlify.app/settings opens on the first question, without the homepage.",
                )
            )
            page.get_by_role("button", name="עיתון, דף הבית", exact=True).click()
            assert urlsplit(page.url).path == "/" and page.title() == title
            click("איך זה עובד?")
            page.get_by_role("link", name="בעמוד ההגדרות", exact=True).click()
            assert urlsplit(page.url).path == "/settings"
            assert page.locator("dialog[open]").count() == 0
            page.go_back()
            settings_link = page.get_by_role("link", name="הגדרה באתר, בלי Terminal", exact=True)
            settings_link.wait_for()
            assert settings_link.get_attribute("href") == "/settings"

            # Step 1: Sources & article cap
            settings_link.click()
            assert urlsplit(page.url).path == "/settings" and page.title() == settings_title
            click("N12")
            page.go_back()
            settings_link.wait_for()
            page.go_forward()
            n12 = page.get_by_role("button", name="N12", exact=True)
            assert n12.get_attribute("aria-pressed") == "false", "Answers were lost on Back"
            n12.click()
            result.checks.append(
                "/settings opens directly, every link leads to it, and Back keeps the answers"
            )
            _pause(page, 350, record_gifs)
            for button in page.locator(".publishers button").all():
                button.click()
            assert page.locator(".actions .primary").is_disabled()
            click("N12")
            click("הפחתה")
            _pause(page, 500, record_gifs)
            result.screenshots.append(
                _capture(
                    page,
                    out_dir,
                    "screenshots/02-step1-sources.png",
                    "Step 1 — News Sources & Cap",
                    "Empty-source guard verified; N12 selected with 7 max articles reflected in live Kindle preview.",
                )
            )
            result.checks.append("Publisher toggle validation & live article count preview")

            # Step 2: Schedule
            click("המשך")
            _pause(page, 350, record_gifs)
            click("בימים קבועים")
            page.locator('input[type="time"]').fill("09:15")
            _pause(page, 500, record_gifs)
            result.screenshots.append(
                _capture(
                    page,
                    out_dir,
                    "screenshots/03-step2-schedule.png",
                    "Step 2 — Recurring Schedule",
                    "Sun–Thu at 09:15 schedule configured; Kindle status bar updates to 09:15.",
                )
            )
            result.checks.append("Recurring schedule selection & time synchronization")

            # Step 3: Email delivery + Hebrew Kindle fonts guide & GPT prompt
            click("המשך")
            _pause(page, 350, record_gifs)
            click("שליחה לקינדל בדוא״ל")
            assert page.locator('input[type="password"]').count() == 0
            assert page.locator(".fonts-submenu").count() == 0
            page.get_by_placeholder("you@gmail.com").fill("test@icloud.com")
            page.get_by_placeholder("reader@kindle.com").fill("reader@example.org")
            assert page.locator(".actions .primary").is_disabled()
            page.get_by_placeholder("reader@kindle.com").fill("reader@kindle.com")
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
            page.locator(".fonts-submenu").scroll_into_view_if_needed()
            _pause(page, 650, record_gifs)
            result.screenshots.append(
                _capture(
                    page,
                    out_dir,
                    "screenshots/04-step3-delivery-fonts.png",
                    "Step 3 — Email Delivery & Hebrew Font Guide",
                    "iCloud SMTP auto-detected, @kindle.com validated, Hebrew fonts guide & GPT Computer Use prompt expanded and copied.",
                    full_page=True,
                )
            )
            click("כן, יש לי")
            assert page.locator(".fonts-submenu").count() == 0
            result.checks.append(
                "Email validation, no password field, Hebrew fonts guide & GPT prompt copy flow"
            )

            # Step 4: Install & export JSON
            click("המשך")
            _pause(page, 500, record_gifs)
            profile, plan = export_setup()
            assert profile["delivery"]["smtp_host"] == "smtp.mail.me.com"
            assert plan == {"time": "09:15", "days": ["sun", "mon", "tue", "wed", "thu"]}
            assert [p["name"] for p in profile["publishers"]] == ["N12"]
            assert profile["max_articles"] == 7
            _pause(page, 450, record_gifs)
            result.screenshots.append(
                _capture(
                    page,
                    out_dir,
                    "screenshots/05-step4-install.png",
                    "Step 4 — Download Settings & Install",
                    "Final summary screen after downloading verified E-Ton.settings.json.",
                )
            )
            result.checks.append(
                "Exported E-Ton.settings.json validated via onboarding.read_setup()"
            )

            if (SITE / "E-Ton.dmg").is_file():
                assert (SITE / "install.sh").is_file()
                click("העתקת פקודת ההתקנה")
                page.get_by_role("button", name="הפקודה הועתקה", exact=True).wait_for()
                assert (
                    page.evaluate("navigator.clipboard.readText()")
                    == "curl -fsSL https://e-ton.netlify.app/install.sh | bash"
                )
                click("התקנה בלי Terminal")
                assert page.get_by_role("link", name="הורדת היישום ל־Mac").is_visible()
                page.locator(".install").scroll_into_view_if_needed()
                _pause(page, 650, record_gifs)
                result.screenshots.append(
                    _capture(
                        page,
                        out_dir,
                        "screenshots/05b-step4-install-options.png",
                        "Step 4 — Terminal Command & DMG Alternative",
                        "One-line Terminal installer copied, with the DMG and Gatekeeper approval steps expanded.",
                        full_page=True,
                    )
                )
                result.checks.append(
                    "Terminal install command copies exactly; DMG steps expand on demand"
                )

            # Help modal check
            click("איך זה עובד?")
            page.locator("dialog[open]").wait_for()
            _pause(page, 550, record_gifs)
            result.screenshots.append(
                _capture(
                    page,
                    out_dir,
                    "screenshots/06-help-modal.png",
                    "Help Modal ('איך זה עובד?')",
                    "Modal dialog explaining privacy guarantees and Mac app setup.",
                )
            )
            page.get_by_role("button", name="סגירה", exact=True).click()
            _pause(page, 300, record_gifs)

            # Verify switching back to local / on-demand and installing profile
            click("חזרה")
            click("שמירה במחשב")
            click("חזרה")
            click("לפי בקשה")
            click("המשך")
            click("המשך")
            profile, plan = export_setup()
            assert json.loads(settings_path.read_text())["delivery"] == {"mode": "local"}
            assert plan is None
            home = tmp_path / "reader"
            onboarding.install(home, profile, plan)
            assert load_profile(home / "profile.json")["delivery"] == {"mode": "local"}
            result.checks.append(
                "Local/on-demand profile round-trips cleanly through onboarding.install()"
            )

            assert not errors, f"Browser/network errors: {errors}"
            result.checks.append("Zero console errors, page errors, or external requests")
        except Exception as exc:  # noqa: BLE001
            _record_failure(
                result,
                exc,
                page,
                out_dir,
                "screenshots/failure-onboarding-desktop.png",
                "Failure State (Desktop Onboarding)",
                full_page=True,
            )
        finally:
            video = page.video
            page.close()
            context.close()
            if video is not None:
                video_path = Path(video.path())
            browser.close()

        if record_gifs and video_path and video_path.is_file():
            gif_rel = "gifs/onboarding-desktop-flow.gif"
            if convert_webm_to_gif(video_path, out_dir / gif_rel, width=800, fps=6):
                result.gif = CaptureItem(
                    file=gif_rel,
                    title="Desktop Onboarding Walkthrough",
                    caption="End-to-end Hebrew setup flow from landing page through settings export and help modal.",
                    kind="gif",
                )

    result.duration_s = round(time.monotonic() - t0, 2)
    return result


def verify_onboarding_mobile(
    playwright, out_dir: Path, *, record_gifs: bool = True
) -> ScenarioResult:
    result = ScenarioResult(
        id="onboarding_mobile",
        title="Offline Bundle (Mobile 375px)",
        description="Single-file offline onboarding bundle verified on a 375x810 mobile viewport for responsive RTL layout and zero horizontal overflow.",
    )
    t0 = time.monotonic()

    if not OFFLINE.is_file():
        result.status = "failed"
        result.error = (
            f"Missing offline bundle at {OFFLINE}. "
            "Run `npm --prefix web run offline` first."
        )
        result.duration_s = round(time.monotonic() - t0, 2)
        return result

    exe, channel = find_chromium_binary(playwright.chromium.executable_path)
    launch_kwargs: dict[str, object] = {"headless": True}
    if exe:
        launch_kwargs["executable_path"] = exe
    elif channel:
        launch_kwargs["channel"] = channel

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        video_dir = tmp_path / "video"
        browser = playwright.chromium.launch(**launch_kwargs)
        context_kwargs: dict[str, object] = {
            "viewport": {"width": 375, "height": 810},
            "accept_downloads": True,
        }
        if record_gifs:
            context_kwargs["record_video_dir"] = str(video_dir)
            context_kwargs["record_video_size"] = {"width": 375, "height": 810}

        context = browser.new_context(**context_kwargs)
        page = context.new_page()
        page.set_default_timeout(8000)
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(f"pageerror: {exc}"))
        page.on(
            "console",
            lambda msg: errors.append(f"console.error: {msg.text}")
            if msg.type == "error"
            else None,
        )

        def block_external(route):
            if urlsplit(route.request.url).scheme == "file":
                route.continue_()
            else:
                errors.append(f"Unexpected external request from offline file: {route.request.url}")
                route.abort()

        page.route("**/*", block_external)

        def click(name: str) -> None:
            page.get_by_role("button", name=name, exact=True).click()

        settings_path = tmp_path / "mobile-setup.json"
        video_path: Path | None = None
        try:
            page.goto(OFFLINE.as_uri())
            page.locator("h1").wait_for()
            assert page.evaluate("document.body.scrollWidth <= innerWidth"), "Horizontal overflow on mobile welcome"
            _pause(page, 500, record_gifs)
            result.screenshots.append(
                _capture(
                    page,
                    out_dir,
                    "screenshots/07-welcome-mobile.png",
                    "Welcome Page (Mobile 375px)",
                    "Single-file offline bundle rendered cleanly at mobile width with no horizontal overflow.",
                )
            )

            page.get_by_role("link", name="הגדרה באתר, בלי Terminal", exact=True).click()
            assert page.url.endswith("#settings")
            page.reload()
            for step_index in range(3):
                _pause(page, 350, record_gifs)
                if step_index == 2:
                    click("לא, צריך להוסיף")
                    click("הצגת הפרומפט")
                    assert page.locator(".prompt-box").is_visible()
                    page.locator(".fonts-submenu").scroll_into_view_if_needed()
                    _pause(page, 550, record_gifs)
                    result.screenshots.append(
                        _capture(
                            page,
                            out_dir,
                            "screenshots/08-step3-fonts-mobile.png",
                            "Step 3 — Mobile Font Prompt",
                            "Hebrew font guide and GPT Computer Use prompt fit within 375px mobile viewport.",
                            full_page=True,
                        )
                    )
                assert page.evaluate("document.body.scrollWidth <= innerWidth"), (
                    f"Horizontal overflow at mobile step {step_index + 1}"
                )
                click("המשך")

            _pause(page, 500, record_gifs)
            with page.expect_download() as event:
                click("הורדת קובץ ההגדרות")
            assert event.value.suggested_filename == "E-Ton.settings.json"
            event.value.save_as(settings_path)
            _, plan = onboarding.read_setup(settings_path)
            assert plan is None

            if (OFFLINE.parent / "E-Ton.dmg").is_file():
                assert page.locator(".command").is_visible()
                click("התקנה בלי Terminal")
                assert page.get_by_role("link", name="הורדת היישום ל־Mac").is_visible()
                assert page.evaluate("document.body.scrollWidth <= innerWidth"), (
                    "Horizontal overflow in mobile install options"
                )
                result.checks.append("Terminal command and DMG download fit the mobile viewport")
            else:
                result.checks.append("Installer gracefully omitted when Mac DMG is not bundled")

            if (OFFLINE.parent / "sample.epub").is_file():
                result.checks.append("Demo sample.epub bundled alongside offline HTML")

            result.screenshots.append(
                _capture(
                    page,
                    out_dir,
                    "screenshots/09-step4-install-mobile.png",
                    "Step 4 — Install (Mobile 375px)",
                    "Mobile download & installation checklist with valid E-Ton.settings.json export.",
                    full_page=True,
                )
            )
            result.checks.append("Zero horizontal overflow across all mobile wizard steps")
            assert not errors, f"Offline bundle errors: {errors}"
            result.checks.append("Offline single-file bundle passes with zero external requests")
        except Exception as exc:  # noqa: BLE001
            _record_failure(
                result,
                exc,
                page,
                out_dir,
                "screenshots/failure-onboarding-mobile.png",
                "Failure State (Mobile Onboarding)",
                full_page=True,
            )
        finally:
            video = page.video
            page.close()
            context.close()
            if video is not None:
                video_path = Path(video.path())
            browser.close()

        if record_gifs and video_path and video_path.is_file():
            gif_rel = "gifs/onboarding-mobile-flow.gif"
            if convert_webm_to_gif(video_path, out_dir / gif_rel, width=375, fps=6):
                result.gif = CaptureItem(
                    file=gif_rel,
                    title="Mobile Offline Onboarding Walkthrough",
                    caption="Responsive 375px mobile walkthrough of the standalone offline onboarding HTML.",
                    kind="gif",
                )

    result.duration_s = round(time.monotonic() - t0, 2)
    return result


def verify_epub_reader(
    playwright, out_dir: Path, *, record_gifs: bool = True
) -> ScenarioResult:
    result = ScenarioResult(
        id="epub_reader",
        title="Generated Hebrew EPUB Rendering",
        description="Builds a real offline demo edition via the E-Ton CLI, validates EPUB 3 XML structure, and renders the RTL front page and articles at e-reader dimensions (600x800).",
    )
    t0 = time.monotonic()

    exe, channel = find_chromium_binary(playwright.chromium.executable_path)
    launch_kwargs: dict[str, object] = {"headless": True}
    if exe:
        launch_kwargs["executable_path"] = exe
    elif channel:
        launch_kwargs["channel"] = channel

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        home = tmp_path / "demo-home"
        env = {**os.environ, "ETON_NO_TELEMETRY": "1"}
        cmd = [sys.executable, "-m", "eton", "--home", str(home)]

        try:
            subprocess.run([*cmd, "init", "--demo"], env=env, check=True, capture_output=True)
            subprocess.run([*cmd, "build"], env=env, check=True, capture_output=True)
            books = list(home.rglob("E-Ton.epub"))
            assert len(books) == 1, f"Expected 1 EPUB, found {books}"
            epub_path = books[0]

            extract_dir = tmp_path / "epub"
            with ZipFile(epub_path) as zf:
                assert zf.read("mimetype") == b"application/epub+zip"
                ElementTree.fromstring(zf.read("META-INF/container.xml"))
                opf = ElementTree.fromstring(zf.read("EPUB/package.opf"))
                spine = opf.find(".//{*}spine")
                assert spine is not None and spine.get("page-progression-direction") == "rtl"
                zf.extractall(extract_dir)
            result.checks.append("CLI built valid EPUB 3 archive with RTL spine progression")
        except Exception as exc:  # noqa: BLE001
            _record_failure(result, exc)
            result.duration_s = round(time.monotonic() - t0, 2)
            return result

        video_dir = tmp_path / "video"
        browser = playwright.chromium.launch(**launch_kwargs)
        context_kwargs: dict[str, object] = {"viewport": {"width": 600, "height": 800}}
        if record_gifs:
            context_kwargs["record_video_dir"] = str(video_dir)
            context_kwargs["record_video_size"] = {"width": 600, "height": 800}
        context = browser.new_context(**context_kwargs)
        page = context.new_page()
        page.set_default_timeout(8000)

        video_path: Path | None = None
        try:
            front = extract_dir / "EPUB/index.xhtml"
            page.goto(front.as_uri())
            assert page.locator("html").get_attribute("dir") == "rtl"
            assert page.locator("html").get_attribute("lang") == "he"
            assert "עיתון" in page.locator(".masthead h1").inner_text()
            _pause(page, 700, record_gifs)
            result.screenshots.append(
                _capture(
                    page,
                    out_dir,
                    "screenshots/10-epub-frontpage.png",
                    "EPUB Front Page & Table of Contents",
                    "Rendered EPUB/index.xhtml with paper.css showing RTL Hebrew masthead, sections, and article credits.",
                )
            )
            result.checks.append("EPUB front page renders RTL Hebrew masthead & linked TOC")

            # Click first article from TOC
            page.locator("a.headline").first.click()
            page.locator("article h1").wait_for()
            assert page.locator("html").get_attribute("dir") == "rtl"
            _pause(page, 600, record_gifs)
            result.screenshots.append(
                _capture(
                    page,
                    out_dir,
                    "screenshots/11-epub-article.png",
                    "EPUB Article Page",
                    "Rendered EPUB/a1.xhtml showing Hebrew headline, byline/credit, RTL paragraphs, and TOC return link.",
                )
            )
            # Scroll down and navigate back to TOC and second article for GIF walkthrough
            page.evaluate("window.scrollTo({top: 320, behavior: 'smooth'})")
            _pause(page, 650, record_gifs)
            page.get_by_role("link", name="תוכן העניינים").click()
            page.locator(".masthead").wait_for()
            _pause(page, 500, record_gifs)
            if page.locator("a.headline").count() > 1:
                page.locator("a.headline").nth(1).click()
                page.locator("article h1").wait_for()
                _pause(page, 650, record_gifs)
            result.checks.append("Article navigation and return-to-TOC links work cleanly")
        except Exception as exc:  # noqa: BLE001
            _record_failure(
                result,
                exc,
                page,
                out_dir,
                "screenshots/failure-epub-reader.png",
                "Failure State (EPUB Reader)",
            )
        finally:
            video = page.video
            page.close()
            context.close()
            if video is not None:
                video_path = Path(video.path())
            browser.close()

        if record_gifs and video_path and video_path.is_file():
            gif_rel = "gifs/epub-demo-walkthrough.gif"
            if convert_webm_to_gif(video_path, out_dir / gif_rel, width=540, fps=6):
                result.gif = CaptureItem(
                    file=gif_rel,
                    title="Hebrew EPUB Reader Walkthrough",
                    caption="Browsing the CLI-generated Hebrew EPUB front page, opening articles, and returning to the table of contents.",
                    kind="gif",
                )

    result.duration_s = round(time.monotonic() - t0, 2)
    return result


def verify_chrome_extension(
    playwright, out_dir: Path, *, record_gifs: bool = True
) -> ScenarioResult:
    from playwright.sync_api import expect

    result = ScenarioResult(
        id="chrome_extension",
        title="Chrome Extension Consent & Capture",
        description="Tests native messaging handoff between the E-Ton CLI and the Chrome extension: cancellation safety, explicit Hebrew consent UI, background tab extraction, and verified Hebrew EPUB output.",
    )
    t0 = time.monotonic()

    try:
        exe = find_extension_chromium(playwright.chromium.executable_path)
    except RuntimeError as exc:
        result.status = "failed"
        result.error = str(exc)
        result.duration_s = round(time.monotonic() - t0, 2)
        return result

    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        root = Path(tmp)
        env = {
            **os.environ,
            "HOME": tmp,
            "CFFIXED_USER_HOME": tmp,
            "XDG_CONFIG_HOME": str(root / ".config"),
            "ETON_NO_TELEMETRY": "1",
        }
        command = [sys.executable, "-m", "eton"]
        for args in (["init", "--israel"], ["chrome-install"]):
            subprocess.run([*command, *args], env=env, check=True, capture_output=True)

        (config,) = root.rglob(chrome.HOST + ".json")
        folder = root / "profile" / "NativeMessagingHosts"
        folder.mkdir(exist_ok=True, parents=True)
        shutil.copy2(config, folder / config.name)

        extension = root / "extension"
        shutil.copytree(chrome.ROOT / "chrome", extension)
        manifest = chrome.manifest()
        origin = "https://www.calcalist.co.il/*"
        manifest["optional_host_permissions"].remove(origin)
        manifest["host_permissions"] = [origin]
        (extension / "manifest.json").write_text(json.dumps(manifest))

        video_dir = root / "video"
        context_kwargs: dict[str, object] = {
            "env": env,
            "headless": True,
            "executable_path": exe,
            "viewport": {"width": 760, "height": 720},
            "args": [
                "--host-resolver-rules=MAP * ~NOTFOUND",
                f"--disable-extensions-except={extension}",
                f"--load-extension={extension}",
            ],
        }
        if record_gifs:
            context_kwargs["record_video_dir"] = str(video_dir)
            context_kwargs["record_video_size"] = {"width": 760, "height": 720}

        browser = playwright.chromium.launch_persistent_context(
            str(root / "profile"), **context_kwargs
        )
        visits: list[str] = []

        def fixture(route):
            if route.request.url == CHROME_FIXTURE_URL:
                visits.append(CHROME_FIXTURE_URL)
                route.fulfill(
                    status=200,
                    content_type="text/html; charset=utf-8",
                    body=CHROME_FIXTURE_HTML,
                )
            elif route.request.url.startswith("chrome-extension://"):
                route.continue_()
            else:
                route.abort()

        browser.route("**/*", fixture)
        approved_video_path: Path | None = None

        try:
            for approve in (False, True):
                cli = subprocess.Popen(
                    [*command, "build", "--chrome", "--urls", CHROME_FIXTURE_URL],
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
                review = None
                try:
                    assert b"Click E-Ton" in cli.stderr.readline()
                    review = browser.new_page()
                    review.set_viewport_size({"width": 760, "height": 720})
                    review.goto(chrome.origin() + "review.html")
                    expect(review.locator("#pages")).to_contain_text(
                        CHROME_FIXTURE_URL, timeout=10000
                    )
                    assert not visits, "Fixture URL visited before user consent!"

                    if approve:
                        _pause(review, 750, record_gifs)
                        result.screenshots.append(
                            _capture(
                                review,
                                out_dir,
                                "screenshots/12-chrome-review-pending.png",
                                "Chrome Extension — Pending Approval",
                                "Hebrew consent screen listing the exact article URL before any page visit occurs.",
                            )
                        )
                        review.locator("#approve").click()
                        expect(review.locator("#status")).to_contain_text(
                            "הועבר", timeout=30000
                        )
                        _pause(review, 850, record_gifs)
                        result.screenshots.append(
                            _capture(
                                review,
                                out_dir,
                                "screenshots/13-chrome-review-approved.png",
                                "Chrome Extension — Import Complete",
                                "Status updated after background tab extraction, Hebrew EPUB creation, and tab cleanup.",
                            )
                        )
                    else:
                        review.locator("#cancel").click()

                    _, err = cli.communicate(timeout=10)
                    if not approve:
                        assert (
                            cli.returncode != 0
                            and not visits
                            and not list(root.rglob("*.epub"))
                        )
                        result.checks.append(
                            "Cancelling review produces zero page visits and zero EPUB files"
                        )
                    else:
                        assert cli.returncode == 0, err.decode()
                        assert visits == [CHROME_FIXTURE_URL]
                        assert all(p.url != CHROME_FIXTURE_URL for p in browser.pages)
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
                        result.checks.append(
                            "Approved import extracted exact Hebrew article, cleaned up tab, and generated EPUB"
                        )
                finally:
                    if review is not None:
                        vid = review.video
                        review.close()
                        if approve and vid is not None:
                            approved_video_path = Path(vid.path())
                    if cli.poll() is None:
                        cli.kill()
                    cli.communicate(timeout=5)
        except Exception as exc:  # noqa: BLE001
            _record_failure(result, exc)
        finally:
            browser.close()

        if record_gifs and approved_video_path and approved_video_path.is_file():
            gif_rel = "gifs/chrome-extension-flow.gif"
            if convert_webm_to_gif(
                approved_video_path, out_dir / gif_rel, width=720, fps=6
            ):
                result.gif = CaptureItem(
                    file=gif_rel,
                    title="Chrome Extension Approval & Extraction",
                    caption="Reviewing the requested article URL in Hebrew, approving once, and watching transfer complete.",
                    kind="gif",
                )

    result.duration_s = round(time.monotonic() - t0, 2)
    return result


TERMINAL_COLORS = {
    "default": "#e6e8e3",
    "green": "#7fd1a5",
    "cyan": "#7cc7d9",
    "red": "#f08a80",
    "brightblack": "#8b9690",
}


def _terminal_html(terminal) -> str:
    """Draw each cell at its own position, so the browser cannot reorder Hebrew itself."""
    rows = []
    for y in range(terminal.screen.lines):
        cells = []
        for x in range(terminal.screen.columns):
            char = terminal.screen.buffer[y][x]
            if char.data.strip():
                color = TERMINAL_COLORS.get(char.fg, TERMINAL_COLORS["default"])
                style = f"left:{x}ch;color:{color}"
                style += ";font-weight:700" if char.bold else ""
                style += ";text-decoration:underline" if char.underscore else ""
                cells.append(f'<i style="{style}">{html.escape(char.data)}</i>')
        rows.append(f"<div>{''.join(cells)}</div>")
    cursor = terminal.screen.cursor
    if not cursor.hidden:
        rows[cursor.y] = rows[cursor.y].replace(
            "</div>", f'<b style="left:{cursor.x}ch"></b></div>'
        )
    return "".join(rows)


TERMINAL_PAGE = """<!doctype html><meta charset="utf-8"><style>
body{margin:0;background:#1c211e;color:#e6e8e3;padding:18px 20px;direction:ltr}
main,main div{font:16px/24px Menlo,"DejaVu Sans Mono",monospace}
div{height:24px;position:relative;white-space:pre}
i,b{position:absolute;width:1ch;font-style:normal;text-align:center}
b{height:20px;top:2px;background:#e6e8e3;opacity:.6}</style><main></main>"""


def verify_terminal_setup(
    playwright, out_dir: Path, *, record_gifs: bool = True
) -> ScenarioResult:
    """Drive the real command in two pseudo-terminals and compare what a reader sees."""
    result = ScenarioResult(
        id="terminal_setup",
        title="Terminal Onboarding",
        description="Runs `python -m eton setup` in a real pseudo-terminal with key presses: sources, schedule, Kindle email, summary, going back, saving and building an edition. Repeated for terminals that reorder Hebrew and terminals that do not.",
    )
    t0 = time.monotonic()
    try:
        from bidi.algorithm import get_display

        from tests.terminal_pty import Terminal
    except ImportError as exc:
        _record_failure(result, RuntimeError(f"{exc}. Run pip install pyte python-bidi"))
        return result

    exe, channel = find_chromium_binary(playwright.chromium.executable_path)
    launch_kwargs: dict[str, object] = {"headless": True}
    if exe:
        launch_kwargs["executable_path"] = exe
    elif channel:
        launch_kwargs["channel"] = channel

    # (keys to press, Hebrew or Latin text that proves the screen arrived, screenshot)
    steps = [
        ((), "ברוכים הבאים", ("16-terminal-welcome", "Welcome", "First question. Arrow keys, Enter, and R when a terminal shows letters reversed.")),
        (("down", "enter"), "קובץ ההגדרות מהאתר", ("16b-terminal-settings-file", "Settings file", "The question links to the settings page, for readers without a file.")),
        (("esc",), "ברוכים הבאים", None),
        (("enter",), "מקורות חדשות", None),
        (("a", "enter"), "יש לבחור לפחות מקור אחד", None),
        (("a", "down", "down", "space"), "מקורות חדשות", ("17-terminal-sources", "Sources", "Checklist with the same six publishers as the website. An empty list is refused.")),
        (("enter",), "כמה כתבות", None),
        (("up", "enter"), "תחומי עניין", None),
        (("enter",), "מתי להכין", None),
        (("down", "down"), "מתי להכין", ("18-terminal-schedule", "Schedule", "Common Israeli reading weeks first, or any chosen days.")),
        (("enter",), "שעת ההכנה", None),
        (("esc",), "מתי להכין", None),
        (("enter", "enter"), "איך לקבל", None),
        (("down", "down", "enter"), "כתובת הדואר שממנה", None),
        (("reader@example.org", "enter"), "הספק לא נתמך", ("19-terminal-validation", "Inline validation", "Mistakes are explained under the field and the typed text stays editable.")),
        (("\x15", "reader@gmail.com", "enter"), "אישור השולח", ("20-terminal-amazon", "Amazon approval", "The Amazon step in the terminal, with a button that opens the page.")),
        (("down", "enter"), "הדואר של הקינדל", None),
        (("reader@kindle.com", "enter"), "להגדיר כך", ("21-terminal-summary", "Summary before saving", "Nothing is written until this approval. Each section can still be changed.")),
        # Switch to a local, on-demand reader so nothing is scheduled or sent.
        (("down", "down", "enter"), "מתי להכין", None),
        (("k", "k", "enter"), "להגדיר כך", None),
        (("down", "down", "down", "enter"), "איך לקבל", None),
        (("k", "k", "enter"), "שמירה במחשב", None),
    ]

    def play(home: Path, program: str, show):
        env = {
            **os.environ,
            "HOME": str(home),
            "TERM": "xterm-256color",
            "TERM_PROGRAM": program,
            "ETON_NO_TELEMETRY": "1",
        }
        env.pop("NO_COLOR", None)
        reorders = program == "Apple_Terminal"
        terminal = Terminal(
            [sys.executable, "-m", "eton", "setup"], env, cwd=ROOT, columns=68, rows=24
        )

        def expect(text):
            terminal.wait(text if reorders else get_display(text, base_dir="L"))

        frames = []
        for keys, text, shot in steps:
            terminal.press(*keys)
            expect(text)
            assert "Enter" in terminal.text(), "The key hints do not fit 24 rows"
            frames.append(terminal.text())
            show(terminal, shot)
        assert not (home / ".e-ton").exists(), "Answers were saved before approval"
        terminal.press("enter")
        expect("עיתון מוכן לשימוש")
        expect("מה עכשיו")
        frames.append(terminal.text())
        show(terminal, ("22-terminal-ready", "Ready", "The saved choices stay on screen, followed by the everyday menu."))
        terminal.press("ctrl-c")
        assert terminal.close() == 130
        return frames

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        browser = playwright.chromium.launch(**launch_kwargs)
        size = {"width": 700, "height": 612}
        context_kwargs: dict[str, object] = {"viewport": size}
        if record_gifs:
            context_kwargs["record_video_dir"] = str(tmp_path / "video")
            context_kwargs["record_video_size"] = size
        context = browser.new_context(**context_kwargs)
        page = context.new_page()
        page.set_content(TERMINAL_PAGE)
        try:

            def show(terminal, shot):
                page.locator("main").evaluate(
                    "(node, content) => { node.innerHTML = content }", _terminal_html(terminal)
                )
                _pause(page, 900 if shot else 450, record_gifs)
                if shot:
                    name, title, caption = shot
                    result.screenshots.append(
                        _capture(
                            page, out_dir, f"screenshots/{name}.png", f"Terminal — {title}", caption
                        )
                    )

            (tmp_path / "plain").mkdir()
            (tmp_path / "bidi").mkdir()
            drawn = play(tmp_path / "plain", "vscode", show)
            sent = play(tmp_path / "bidi", "Apple_Terminal", lambda *_: None)
            for ours, theirs in zip(drawn, sent, strict=True):
                # A reordering terminal lays each line out from a left-to-right base.
                seen = "\n".join(get_display(x, base_dir="L") for x in theirs.split("\n"))
                assert seen == ours, f"Terminals disagree:\n{ours}\n---\n{seen}"
            for home in ("plain", "bidi"):
                profile = load_profile(tmp_path / home / ".e-ton/profile.json")
                assert profile["delivery"] == {"mode": "local"}
                assert profile["max_articles"] == 9
                assert len(profile["publishers"]) == 5
                assert not (tmp_path / home / "Library/LaunchAgents").exists()
            result.checks += [
                "Key presses in a real pseudo-terminal complete setup and save the chosen profile",
                "Nothing is written before the summary is approved",
                "Empty source list and unsupported mail provider are refused with an explanation",
                "Esc returns one question back and Ctrl+C leaves with status 130",
                "Every screen looks the same in terminals that reorder Hebrew and terminals that do not",
            ]
        except Exception as exc:  # noqa: BLE001
            _record_failure(
                result, exc, page, out_dir, "screenshots/terminal-setup-failure.png", "Terminal failure"
            )
        finally:
            video = page.video if record_gifs else None
            context.close()
            if video:
                gif = "gifs/terminal-setup-flow.gif"
                if convert_webm_to_gif(Path(video.path()), out_dir / gif, width=700):
                    result.gif = CaptureItem(
                        file=gif,
                        title="Terminal onboarding walkthrough",
                        caption="From the first question to the everyday menu.",
                        kind="gif",
                    )
            browser.close()
    result.duration_s = round(time.monotonic() - t0, 2)
    return result


SCENARIOS = {
    "terminal_setup": verify_terminal_setup,
    "onboarding_desktop": verify_onboarding_desktop,
    "onboarding_mobile": verify_onboarding_mobile,
    "epub_reader": verify_epub_reader,
    "chrome_extension": verify_chrome_extension,
}


def asset_url(rel_path: str, base_url: str | None = None, query: str | None = None) -> str:
    clean = rel_path.lstrip("/")
    if not base_url:
        return clean
    url = f"{base_url.rstrip('/')}/{clean}"
    if query:
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}{query.lstrip('?')}"
    return url


def render_markdown(
    manifest: dict,
    *,
    asset_base_url: str | None = None,
    asset_query: str | None = None,
    run_url: str | None = None,
) -> str:
    scenarios = manifest.get("scenarios", [])
    passed = sum(1 for s in scenarios if s["status"] == "passed")
    failed = sum(1 for s in scenarios if s["status"] == "failed")
    overall_icon = "✅" if failed == 0 else "❌"
    overall_label = "Passed" if failed == 0 else f"Failed ({failed} scenario{'s' if failed != 1 else ''})"

    lines: list[str] = [
        COMMENT_MARKER,
        f"## {overall_icon} E-Ton PR Visual Verification — {overall_label}",
        "",
    ]

    meta_parts = []
    if manifest.get("short_sha"):
        meta_parts.append(f"**Commit:** `{manifest['short_sha']}`")
    if manifest.get("unit_summary"):
        meta_parts.append(f"**Unit tests:** {manifest['unit_summary']}")
    meta_parts.append(f"**Visual scenarios:** {passed}/{len(scenarios)} passed")
    if run_url:
        meta_parts.append(f"[View CI run & downloadable report]({run_url})")
    lines.append(" · ".join(meta_parts))
    lines.append("")

    # Summary table
    lines.extend(
        [
            "| Scenario | Status | Checks | Duration |",
            "| --- | :---: | :---: | ---: |",
        ]
    )
    for sc in scenarios:
        icon = {"passed": "✅", "failed": "❌", "skipped": "⏭️"}.get(sc["status"], "•")
        lines.append(
            f"| **{sc['title']}** | {icon} {sc['status']} | {len(sc.get('checks', []))} | {sc['duration_s']:.1f}s |"
        )
    lines.append("")

    # Any failure details up front
    for sc in scenarios:
        if sc["status"] == "failed" and sc.get("error"):
            lines.extend(
                [
                    "> [!CAUTION]",
                    f"> **{sc['title']} failed:** `{sc['error']}`",
                    "",
                ]
            )

    # Animated GIF walkthroughs (shown directly so reviewers immediately see flows working)
    gifs = [sc for sc in scenarios if sc.get("gif")]
    if gifs:
        lines.extend(["### 🎬 Walkthrough GIFs", ""])
        for sc in gifs:
            gif = sc["gif"]
            src = asset_url(gif["file"], asset_base_url, asset_query)
            lines.extend(
                [
                    f"#### {sc['title']}",
                    f"_{gif.get('caption') or sc['description']}_",
                    "",
                    f"![{gif['title']}]({src})",
                    "",
                ]
            )

    # Detailed screenshots per scenario inside collapsible blocks
    lines.extend(["### 📸 Screenshots & Assertions", ""])
    for sc in scenarios:
        icon = {"passed": "✅", "failed": "❌", "skipped": "⏭️"}.get(sc["status"], "•")
        open_attr = " open" if sc["status"] == "failed" else ""
        lines.append(f"<details{open_attr}>")
        lines.append(
            f"<summary>{icon} <strong>{sc['title']}</strong> — "
            f"{len(sc.get('screenshots', []))} screenshot(s), {len(sc.get('checks', []))} check(s)</summary>"
        )
        lines.append("")
        if sc.get("checks"):
            for check in sc["checks"]:
                lines.append(f"- ✅ {check}")
            lines.append("")
        for shot in sc.get("screenshots", []):
            src = asset_url(shot["file"], asset_base_url, asset_query)
            lines.append(f"**{shot['title']}**")
            if shot.get("caption"):
                lines.append(f"_{shot['caption']}_")
            lines.append("")
            lines.append(f"![{shot['title']}]({src})")
            lines.append("")
        lines.append("</details>")
        lines.append("")

    if not asset_base_url and run_url:
        lines.append(
            f"_Note: Inline previews require same-repo branch publishing. Download the full screenshots, GIFs, and interactive HTML gallery from the [workflow artifacts]({run_url})._"
        )
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def render_html(manifest: dict) -> str:
    scenarios = manifest.get("scenarios", [])
    passed = sum(1 for s in scenarios if s["status"] == "passed")
    failed = sum(1 for s in scenarios if s["status"] == "failed")
    badge_cls = "pass" if failed == 0 else "fail"
    badge_text = "ALL CHECKS PASSED" if failed == 0 else f"{failed} SCENARIO(S) FAILED"

    cards: list[str] = []
    for sc in scenarios:
        st = sc["status"]
        checks_html = "".join(
            f"<li>✓ {html.escape(c)}</li>" for c in sc.get("checks", [])
        )
        err_html = (
            f'<div class="error"><strong>Error:</strong> {html.escape(sc["error"])}</div>'
            if sc.get("error")
            else ""
        )
        gif_html = ""
        if sc.get("gif"):
            gif = sc["gif"]
            gif_html = (
                '<div class="gif-block">'
                f'<h3>🎬 {html.escape(gif["title"])}</h3>'
                f'<p class="caption">{html.escape(gif.get("caption", ""))}</p>'
                f'<img class="media gif" src="{html.escape(gif["file"])}" alt="{html.escape(gif["title"])}" loading="lazy">'
                "</div>"
            )
        shots_html = "".join(
            '<figure class="shot">'
            f'<a href="{html.escape(s["file"])}" target="_blank">'
            f'<img class="media" src="{html.escape(s["file"])}" alt="{html.escape(s["title"])}" loading="lazy">'
            "</a>"
            f'<figcaption><strong>{html.escape(s["title"])}</strong>'
            f'<span>{html.escape(s.get("caption", ""))}</span></figcaption>'
            "</figure>"
            for s in sc.get("screenshots", [])
        )
        cards.append(
            f'<section class="scenario {html.escape(st)}">'
            '<div class="scenario-head">'
            f'<div><h2>{html.escape(sc["title"])}</h2>'
            f'<p class="desc">{html.escape(sc["description"])}</p></div>'
            f'<span class="pill {html.escape(st)}">{html.escape(st.upper())} · {sc["duration_s"]:.1f}s</span>'
            "</div>"
            f"{err_html}"
            f'<ul class="checks">{checks_html}</ul>'
            f"{gif_html}"
            f'<div class="grid">{shots_html}</div>'
            "</section>"
        )

    sha = html.escape(manifest.get("short_sha") or "local")
    branch = html.escape(manifest.get("branch") or "")
    generated_at = html.escape(manifest.get("generated_at") or "")
    unit_html = (
        f" · Unit tests: <strong>{html.escape(manifest['unit_summary'])}</strong>"
        if manifest.get("unit_summary")
        else ""
    )

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>E-Ton Visual Verification Report</title>
<style>
  :root {{
    --bg: #f6f4ee;
    --card: #ffffff;
    --ink: #1b2824;
    --muted: #5a6964;
    --line: #dfe4e0;
    --accent: #165341;
    --pass: #166534;
    --pass-bg: #dcfce7;
    --fail: #991b1b;
    --fail-bg: #fee2e2;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    background: var(--bg);
    color: var(--ink);
    font: 15px/1.55 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  }}
  header {{
    background: #142822;
    color: #f8f7f2;
    padding: 28px 32px;
    border-bottom: 4px solid var(--accent);
  }}
  header .wrap, main {{ max-width: 1240px; margin: 0 auto; }}
  header .top {{ display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 16px; }}
  header h1 {{ margin: 0; font-size: 26px; letter-spacing: -0.02em; }}
  header .meta {{ margin: 8px 0 0; color: #c7d4ce; font-size: 13px; }}
  .badge {{
    padding: 6px 14px;
    border-radius: 999px;
    font-weight: 700;
    font-size: 12px;
    letter-spacing: 0.04em;
  }}
  .badge.pass {{ background: var(--pass-bg); color: var(--pass); }}
  .badge.fail {{ background: var(--fail-bg); color: var(--fail); }}
  main {{ padding: 28px 20px 64px; display: grid; gap: 28px; }}
  .scenario {{
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: 14px;
    padding: 24px;
    box-shadow: 0 2px 10px rgba(20, 40, 34, 0.04);
  }}
  .scenario.failed {{ border-color: #f87171; }}
  .scenario-head {{
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: flex-start;
    gap: 12px;
    border-bottom: 1px solid var(--line);
    padding-bottom: 14px;
  }}
  .scenario-head h2 {{ margin: 0 0 4px; font-size: 20px; }}
  .desc {{ margin: 0; color: var(--muted); }}
  .pill {{
    padding: 4px 11px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 700;
    white-space: nowrap;
  }}
  .pill.passed {{ background: var(--pass-bg); color: var(--pass); }}
  .pill.failed {{ background: var(--fail-bg); color: var(--fail); }}
  .error {{
    margin: 14px 0;
    padding: 12px 14px;
    border-radius: 8px;
    background: var(--fail-bg);
    color: var(--fail);
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 13px;
  }}
  .checks {{
    margin: 14px 0 18px;
    padding: 0;
    list-style: none;
    display: grid;
    gap: 6px;
    color: #214e3d;
    font-size: 14px;
  }}
  .gif-block {{
    margin: 18px 0 24px;
    padding: 16px;
    background: #faf9f5;
    border: 1px solid var(--line);
    border-radius: 10px;
  }}
  .gif-block h3 {{ margin: 0 0 4px; font-size: 16px; }}
  .caption {{ margin: 0 0 12px; color: var(--muted); font-size: 13px; }}
  .media {{
    display: block;
    max-width: 100%;
    height: auto;
    border-radius: 8px;
    border: 1px solid var(--line);
    background: #fff;
  }}
  .media.gif {{ max-height: 620px; }}
  .grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
    gap: 18px;
  }}
  .shot {{
    margin: 0;
    background: #faf9f5;
    border: 1px solid var(--line);
    border-radius: 10px;
    padding: 12px;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }}
  .shot img {{ width: 100%; max-height: 440px; object-fit: contain; object-position: top; }}
  figcaption {{ display: flex; flex-direction: column; gap: 3px; font-size: 13px; }}
  figcaption span {{ color: var(--muted); }}
</style>
</head>
<body>
<header>
  <div class="wrap">
    <div class="top">
      <h1>עיתון · E-Ton Visual Verification Report</h1>
      <span class="badge {badge_cls}">{badge_text} ({passed}/{len(scenarios)})</span>
    </div>
    <p class="meta">Commit <code>{sha}</code>{f" ({branch})" if branch else ""} · Generated {generated_at}{unit_html}</p>
  </div>
</header>
<main>
  {"".join(cards)}
</main>
</body>
</html>
"""


def write_reports(
    out_dir: Path,
    manifest: dict,
    *,
    asset_base_url: str | None = None,
    asset_query: str | None = None,
    run_url: str | None = None,
) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (out_dir / "summary.md").write_text(
        render_markdown(
            manifest,
            asset_base_url=asset_base_url,
            asset_query=asset_query,
            run_url=run_url,
        ),
        encoding="utf-8",
    )
    (out_dir / "index.html").write_text(render_html(manifest), encoding="utf-8")


def github_repo_slug(remote_url: str) -> str | None:
    """Extract 'owner/repo' from a GitHub SSH or HTTPS remote URL."""
    url = remote_url.strip()
    match = re.search(r"github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?$", url)
    return match.group(1) if match else None


def publish_assets_to_branch(
    out_dir: Path,
    manifest: dict,
    *,
    remote: str = "origin",
    assets_branch: str = "pr-verification-assets",
) -> tuple[str, str]:
    """Push screenshots & GIFs to an orphan assets branch and return (base_url, query)."""
    remote_url = subprocess.run(
        ["git", "remote", "get-url", remote],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    ).stdout.strip()
    slug = github_repo_slug(remote_url)
    if not slug:
        raise RuntimeError(f"Could not parse GitHub owner/repo from remote URL: {remote_url}")

    branch_slug = re.sub(r"[^A-Za-z0-9._-]+", "-", manifest.get("branch") or "local").strip("-") or "local"
    short_sha = manifest.get("short_sha") or "local"
    asset_subdir = f"{branch_slug}/{short_sha}"

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "assets-repo"
        work.mkdir()
        subprocess.run(["git", "init"], cwd=work, check=True, capture_output=True)
        subprocess.run(["git", "remote", "add", "origin", remote_url], cwd=work, check=True, capture_output=True)

        fetch = subprocess.run(
            ["git", "fetch", "--depth=1", "origin", assets_branch],
            cwd=work,
            capture_output=True,
            text=True,
            check=False,
        )
        if fetch.returncode == 0:
            subprocess.run(
                ["git", "checkout", "-B", assets_branch, "FETCH_HEAD"],
                cwd=work,
                check=True,
                capture_output=True,
            )
        else:
            subprocess.run(
                ["git", "checkout", "--orphan", assets_branch],
                cwd=work,
                check=True,
                capture_output=True,
            )
            subprocess.run(
                ["git", "rm", "-rf", "--ignore-unmatch", "."],
                cwd=work,
                check=False,
                capture_output=True,
            )

        branch_dir = work / branch_slug
        if branch_dir.exists():
            shutil.rmtree(branch_dir)
        dest_dir = work / asset_subdir
        dest_dir.mkdir(parents=True, exist_ok=True)
        for sub in ("screenshots", "gifs"):
            src = out_dir / sub
            if src.is_dir():
                shutil.copytree(src, dest_dir / sub)

        subprocess.run(["git", "add", "-A"], cwd=work, check=True, capture_output=True)
        diff = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=work, check=False)
        if diff.returncode != 0:
            subprocess.run(
                ["git", "commit", "-m", f"Visual verification assets for {branch_slug} ({short_sha})"],
                cwd=work,
                check=True,
                capture_output=True,
            )
        subprocess.run(
            ["git", "push", "origin", f"HEAD:refs/heads/{assets_branch}"],
            cwd=work,
            check=True,
            capture_output=True,
            text=True,
        )

    return f"https://github.com/{slug}/blob/{assets_branch}/{asset_subdir}", "raw=true"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run E-Ton visual PR verification and generate screenshots, GIFs, and reports."
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT,
        help=f"Output directory for screenshots, GIFs, and reports (default: {DEFAULT_OUT})",
    )
    parser.add_argument(
        "--scenarios",
        nargs="+",
        choices=list(SCENARIOS.keys()),
        default=list(SCENARIOS.keys()),
        help="Subset of visual verification scenarios to run.",
    )
    parser.add_argument(
        "--no-gif",
        action="store_true",
        help="Skip animated GIF conversion and capture PNG screenshots only.",
    )
    parser.add_argument(
        "--unit-summary",
        default="",
        help="Optional unit test summary string to embed in reports (e.g. '49 passed').",
    )
    parser.add_argument(
        "--asset-base-url",
        default=None,
        help="Optional public/GitHub base URL prefix for embedding images in summary.md.",
    )
    parser.add_argument(
        "--asset-query",
        default=None,
        help="Optional query string appended to asset URLs (e.g. 'raw=true').",
    )
    parser.add_argument(
        "--run-url",
        default=None,
        help="Optional CI workflow run URL to link in summary.md.",
    )
    parser.add_argument(
        "--render-only",
        action="store_true",
        help="Re-render summary.md and index.html from an existing manifest.json without re-running browsers.",
    )
    parser.add_argument(
        "--publish-assets",
        action="store_true",
        help="Push screenshots & GIFs to the orphan pr-verification-assets branch and rewrite summary.md with live GitHub URLs.",
    )
    parser.add_argument(
        "--assets-branch",
        default="pr-verification-assets",
        help="Target orphan branch for --publish-assets (default: pr-verification-assets).",
    )
    args = parser.parse_args(argv)

    out_dir: Path = args.out.resolve()

    if args.render_only:
        manifest_path = out_dir / "manifest.json"
        if not manifest_path.is_file():
            print(f"Error: {manifest_path} not found.", file=sys.stderr)
            return 2
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if args.unit_summary:
            manifest["unit_summary"] = args.unit_summary
        info = git_info()
        if info["sha"]:
            manifest["sha"] = info["sha"]
            manifest["short_sha"] = info["short_sha"]
        if info["branch"]:
            manifest["branch"] = info["branch"]
        base_url = args.asset_base_url
        query = args.asset_query
        if args.publish_assets:
            base_url, query = publish_assets_to_branch(
                out_dir, manifest, assets_branch=args.assets_branch
            )
            print(f"Published visual assets to {base_url}")
        write_reports(
            out_dir,
            manifest,
            asset_base_url=base_url,
            asset_query=query,
            run_url=args.run_url,
        )
        print(f"Re-rendered reports in {out_dir}")
        return 0

    from playwright.sync_api import sync_playwright

    # Clean old artifacts in output directory before capturing fresh ones
    if out_dir.exists():
        for sub in ("screenshots", "gifs"):
            target = out_dir / sub
            if target.exists():
                shutil.rmtree(target)
    out_dir.mkdir(parents=True, exist_ok=True)

    record_gifs = not args.no_gif
    if record_gifs and not shutil.which("ffmpeg"):
        print(
            "Warning: ffmpeg not found on PATH; screenshots will be captured without GIF conversion.",
            file=sys.stderr,
        )
        record_gifs = False

    results: list[ScenarioResult] = []
    with sync_playwright() as playwright:
        for name in args.scenarios:
            runner = SCENARIOS[name]
            print(f"==> Running visual scenario: {name} ...", flush=True)
            res = runner(playwright, out_dir, record_gifs=record_gifs)
            results.append(res)
            status_icon = "PASS" if res.status == "passed" else "FAIL"
            gif_note = f", gif={res.gif.file}" if res.gif else ""
            print(
                f"    [{status_icon}] {res.title} ({res.duration_s:.1f}s, "
                f"{len(res.screenshots)} screenshots{gif_note})",
                flush=True,
            )
            if res.error:
                print(f"    Error: {res.error}", file=sys.stderr, flush=True)

    info = git_info()
    manifest = {
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "sha": info["sha"],
        "short_sha": info["short_sha"],
        "branch": info["branch"],
        "unit_summary": args.unit_summary,
        "scenarios": [asdict(r) for r in results],
    }
    base_url = args.asset_base_url
    query = args.asset_query
    if args.publish_assets:
        base_url, query = publish_assets_to_branch(
            out_dir, manifest, assets_branch=args.assets_branch
        )
        print(f"Published visual assets to {base_url}")
    write_reports(
        out_dir,
        manifest,
        asset_base_url=base_url,
        asset_query=query,
        run_url=args.run_url,
    )

    print(f"\nVisual verification report written to: {out_dir / 'index.html'}")
    print(f"Markdown PR summary written to:        {out_dir / 'summary.md'}")

    failed = [r for r in results if r.status != "passed"]
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
