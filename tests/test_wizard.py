"""The terminal setup and menu, answered by a script instead of a keyboard."""

import json
import os
import re
import shutil
import smtplib
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from eton import delivery, onboarding, schedule, wizard
from eton.__main__ import load_profile, main
from eton.terminal import Back

KEEP = object()  # Accept what is already selected or typed.
ROOT = Path(__file__).resolve().parents[1]


class Script:
    """Answers questions by title and checks every string drawn along the way."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.progress = None
        self.said = []

    def next(self, title, hint):
        for item in (title, *hint):
            check_direction(item[1] if isinstance(item, tuple) else item)
        if not self.answers:
            raise AssertionError(f"Unexpected question: {title}")
        expected, answer = self.answers.pop(0)
        if expected not in title:
            raise AssertionError(f"Expected {expected!r}, asked {title!r}")
        if answer is Back or answer is KeyboardInterrupt:
            raise answer
        return answer

    def select(self, title, options, *, hint=(), default=None, back=True):
        answer = self.next(title, hint)
        for option in options:
            check_direction(option.label)
            check_direction(option.note)
        values = [option.value for option in options]
        if answer is KEEP:
            return default if default in values else values[0]
        assert answer in values, (answer, values)
        return answer

    def check(self, title, options, selected, *, hint=(), required=""):
        answer = self.next(title, hint)
        return list(selected) if answer is KEEP else answer

    def ask(self, title, validate, *, hint=(), default="", secret=False, link=None, step=None):
        answer = self.next(title, hint)
        return validate(default if answer is KEEP else answer)

    def say(self, *lines):
        for _style, text, *_ in lines:
            check_direction(text)
            self.said.append(text)

    def working(self, title, action):
        check_direction(title)
        return action(self.said.append)


def check_direction(text):
    """A Hebrew line must read the same whichever base direction a terminal assumes."""
    if not re.search("[א-ת]", text) or " · " in text:
        return
    if re.search("[A-Za-z]", text) or not re.fullmatch(r"[א-ת].*[א-ת\d׳]", text):
        raise AssertionError(f"Mixed directions or edge punctuation: {text}")


CONTENT = [("מקורות", KEEP), ("כמה כתבות", KEEP), ("תחומי עניין", KEEP)]
EMAIL = [
    ("איך לקבל", "email"),
    ("כתובת הדואר שממנה", "reader@gmail.com"),
    ("אישור השולח", "done"),
    ("כתובת הדואר של הקינדל", "device@kindle.com"),
]


class WizardTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.home = self.root / "reader"
        self.profile = self.home / "profile.json"
        for patcher in (
            mock.patch.object(schedule, "agents_dir", return_value=self.root / "agents"),
            mock.patch.object(schedule, "_require_macos"),
            mock.patch.object(schedule, "_bootout"),
            mock.patch.object(onboarding, "can_schedule", return_value=True),
            mock.patch.object(wizard.sys, "platform", "darwin"),
            mock.patch.object(wizard.webbrowser, "open"),
            mock.patch.object(Path, "home", return_value=self.root),
        ):
            self.enterContext(patcher)
        self.bootstrap = self.enterContext(mock.patch.object(schedule, "_bootstrap"))
        self.keychain = self.enterContext(
            mock.patch.object(delivery, "read_keychain_password", return_value=None)
        )
        self.store = self.enterContext(
            mock.patch.object(
                delivery,
                "store_password",
                side_effect=lambda *_a, **_k: setattr(self.keychain, "return_value", "stored"),
            )
        )
        self.login = self.enterContext(mock.patch.object(delivery, "test_connection"))
        self.finder = self.enterContext(mock.patch.object(wizard.subprocess, "run"))

    def run_script(self, *answers):
        ui = Script(*answers)
        wizard.run(self.home, ui)
        self.assertEqual(ui.answers, [])
        return ui

    def saved(self):
        return load_profile(self.profile)

    def test_defaults_match_the_website_and_send_no_telemetry(self):
        self.run_script(
            ("ברוכים", "ask"),
            *CONTENT,
            ("מתי", KEEP),
            ("איך לקבל", KEEP),
            ("להגדיר כך", "save"),
            ("מה עכשיו", "exit"),
        )
        profile = self.saved()
        self.assertEqual(len(profile["publishers"]), 6)
        self.assertEqual(profile["max_articles"], 8)
        self.assertEqual(profile["delivery"], {"mode": "local"})
        self.assertFalse(profile["telemetry"])
        self.assertEqual(self.profile.stat().st_mode & 0o777, 0o600)
        self.bootstrap.assert_not_called()

    def test_recurring_email_setup_retries_a_rejected_password(self):
        self.login.side_effect = [ValueError, smtplib.SMTPServerDisconnected, None, None]
        self.run_script(
            ("ברוכים", "ask"),
            ("מקורות", ["N12"]),
            ("כמה כתבות", "4"),
            ("תחומי עניין", []),
            ("מתי", "custom"),
            ("ימי ההכנה", ["sun", "wed"]),
            ("שעת ההכנה", "6:45"),
            *EMAIL,
            ("להגדיר כך", "save"),
            ("סיסמת יישום", "wrong"),
            ("סיסמת יישום", "wrong"),
            ("סיסמת יישום", "abcd efgh ijkl mnop"),
            ("מה עכשיו", "exit"),
        )
        profile = self.saved()
        self.assertEqual(profile["schedule"], "sun,wed 06:45")
        self.assertEqual(profile["delivery"]["smtp_host"], "smtp.gmail.com")
        self.assertEqual(self.store.call_args.args[1], "abcdefghijklmnop")
        self.assertNotIn("abcd", self.profile.read_text())
        self.bootstrap.assert_called_once()

    def test_existing_keychain_password_is_reused(self):
        self.keychain.return_value = "stored"
        self.run_script(
            ("ברוכים", "ask"), *CONTENT, ("מתי", KEEP), *EMAIL,
            ("להגדיר כך", "save"), ("מה עכשיו", "exit"),
        )
        self.store.assert_not_called()

    def test_back_returns_one_question_at_a_time(self):
        self.run_script(
            ("ברוכים", "ask"),
            ("מקורות", Back),
            ("ברוכים", "ask"),
            *CONTENT,
            ("מתי", "custom"),
            ("ימי ההכנה", KEEP),
            ("שעת ההכנה", Back),
            ("ימי ההכנה", Back),
            ("מתי", "daily"),
            ("שעת ההכנה", KEEP),
            ("איך לקבל", "email"),
            ("כתובת הדואר שממנה", Back),
            ("איך לקבל", "local"),
            ("להגדיר כך", Back),
            ("איך לקבל", "manual"),
            ("להגדיר כך", "save"),
            ("מה עכשיו", "exit"),
        )
        self.assertEqual(self.saved()["schedule"], "daily 07:00")
        self.assertEqual(self.saved()["delivery"], {"mode": "manual"})

    def test_changing_one_section_returns_to_the_summary(self):
        self.run_script(
            ("ברוכים", "ask"),
            *CONTENT,
            ("מתי", KEEP),
            ("איך לקבל", KEEP),
            ("להגדיר כך", 0),
            ("מקורות", ["ynet"]),
            ("כמה כתבות", "3"),
            ("תחומי עניין", KEEP),
            ("להגדיר כך", 1),
            ("מתי", "sun-thu"),
            ("שעת ההכנה", "8:00"),
            ("להגדיר כך", "save"),
            ("מה עכשיו", "exit"),
        )
        self.assertEqual([p["name"] for p in self.saved()["publishers"]], ["ynet"])
        self.assertEqual(self.saved()["schedule"], "sun-thu 08:00")

    def test_abandoned_change_restores_the_previous_answers(self):
        self.run_script(
            ("ברוכים", "ask"),
            *CONTENT,
            ("מתי", KEEP),
            ("איך לקבל", KEEP),
            ("להגדיר כך", 2),
            ("איך לקבל", "email"),
            ("כתובת הדואר שממנה", Back),
            ("איך לקבל", Back),
            ("להגדיר כך", "save"),
            ("מה עכשיו", "exit"),
        )
        self.assertEqual(self.saved()["delivery"], {"mode": "local"})

    def test_website_file_goes_straight_to_the_summary(self):
        path = self.root / "E-Ton settings.json"
        path.write_text(json.dumps({**wizard.defaults(), "max_articles": 5}), encoding="utf-8")
        self.run_script(
            ("ברוכים", "file"),
            ("קובץ ההגדרות", str(path).replace(" ", "\\ ")),
            ("להגדיר כך", "save"),
            ("מה עכשיו", "exit"),
        )
        self.assertEqual(self.saved()["max_articles"], 5)

    def test_cancelling_saves_nothing(self):
        for stop in range(3):
            with self.subTest(stop), self.assertRaises(KeyboardInterrupt):
                self.run_script(
                    *[
                        ("ברוכים", "ask"),
                        *CONTENT,
                        ("מתי", "daily"),
                        ("שעת ההכנה", KEEP),
                        *EMAIL,
                        ("להגדיר כך", "save"),
                    ][: [1, 6, 11][stop]],
                    (["מקורות", "איך לקבל", "סיסמת"][stop], KeyboardInterrupt),
                )
            self.assertFalse(self.profile.exists())
            self.store.assert_not_called()

    def test_interrupted_install_is_rolled_back(self):
        profile, plan = onboarding.parse_setup(
            {**wizard.defaults(), "schedule": {"days": ["sun"], "time": "07:00"}}
        )
        self.bootstrap.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            onboarding.install(self.home, profile, plan)
        self.assertFalse(self.profile.exists())
        self.assertFalse(schedule.plist_path(self.home).exists())

    def test_failed_install_returns_to_the_summary(self):
        self.bootstrap.side_effect = [ValueError("launchctl"), None]
        ui = self.run_script(
            ("ברוכים", "ask"), *CONTENT, ("מתי", "daily"), ("שעת ההכנה", KEEP),
            ("איך לקבל", KEEP), ("להגדיר כך", "save"), ("להגדיר כך", "save"),
            ("מה עכשיו", "exit"),
        )
        self.assertIn("ההגדרה לא הושלמה ולא נשמרו שינויים", ui.said)

    def test_validators_explain_mistakes(self):
        for validate, values in {
            wizard._count: ("", "0", "101", "x"),
            wizard._time: ("", "25:00", "7"),
            wizard._sender: ("", "reader", "קורא", "reader@example.org"),
            wizard._kindle: ("reader@gmail.com",),
            wizard._settings_file: ("", "/missing", "'unclosed"),
        }.items():
            for value in values:
                with self.subTest(value), self.assertRaises(ValueError) as caught:
                    validate(value)
                check_direction(str(caught.exception))

    # Menu

    def demo(self, mode=None):
        main(["--home", str(self.home), "init", "--demo"])
        if mode:
            data = json.loads(self.profile.read_text(encoding="utf-8"))
            data["delivery"] = mode
            self.profile.write_text(json.dumps(data), encoding="utf-8")

    def test_menu_builds_shows_and_offers_only_what_applies(self):
        self.demo()
        ui = self.run_script(("מה עכשיו", "build"), ("מה עכשיו", "reveal"), ("מה עכשיו", "exit"))
        epub = self.home / "editions" / wizard.today() / "E-Ton.epub"
        self.assertTrue(epub.is_file())
        self.assertIn("המהדורה מוכנה, מספר הכתבות 2", ui.said)
        self.assertTrue(any(re.fullmatch(r"2 מתוך \d+", text) for text in ui.said))
        self.finder.assert_called_once_with(["/usr/bin/open", "-R", str(epub)], check=True)
        with self.assertRaises(AssertionError):
            self.run_script(("מה עכשיו", "send"))

    def test_menu_sends_only_when_chosen(self):
        settings = {
            "mode": "email", "sender": "reader@gmail.com",
            "kindle": "device@kindle.com", "smtp_host": "smtp.gmail.com",
        }
        self.demo(settings)
        with mock.patch.object(delivery, "send") as send:
            self.run_script(("מה עכשיו", "build"), ("מה עכשיו", "exit"))
            send.assert_not_called()
            self.run_script(("מה עכשיו", "send"), ("מה עכשיו", "exit"))
            send.assert_called_once()

    def test_menu_reports_an_empty_day_and_cancels_the_schedule(self):
        self.demo()
        plist = schedule.plist_path(self.home)
        plist.parent.mkdir()
        plist.touch()
        with mock.patch.object(wizard, "_build_edition", side_effect=ValueError):
            ui = self.run_script(
                ("מה עכשיו", "build"), ("מה עכשיו", "unschedule"), ("מה עכשיו", "exit")
            )
        self.assertIn("לא נמצאו כתבות חדשות לקריאה", ui.said)
        self.assertFalse(plist.exists())


class CommandTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.enterContext(mock.patch.object(Path, "home", return_value=self.root))
        self.enterContext(mock.patch.object(wizard.sys, "frozen", True, create=True))
        self.enterContext(mock.patch.object(wizard.shutil, "which", return_value=None))
        self.enterContext(
            mock.patch.dict(os.environ, {"SHELL": "/bin/zsh", "PATH": "/usr/bin:/bin"})
        )

    def test_added_only_with_consent_and_only_once(self):
        startup = self.root / ".zshrc"
        startup.write_text("alias ll='ls -l'\n")
        for answer in (False, Back):
            wizard.offer_command(Script(("להוסיף", answer)))
        self.assertFalse(wizard.command_path().exists())
        self.assertEqual(startup.read_text(), "alias ll='ls -l'\n")
        wizard.offer_command(Script(("להוסיף", True)))
        wizard.offer_command(Script())
        self.assertTrue(startup.read_text().startswith("alias ll='ls -l'\n"))
        self.assertEqual(startup.read_text().count(".local/bin"), 1)

    @unittest.skipUnless(shutil.which("sh"), "needs a POSIX shell")
    def test_opens_the_menu_or_passes_arguments_on(self):
        program = self.root / "E Ton"
        program.write_text('#!/bin/sh\nprintf "%s|" "$@"\n')
        program.chmod(0o755)
        with mock.patch.object(wizard.sys, "executable", str(program)):
            wizard.offer_command(Script(("להוסיף", True)))
        for args, expected in ([], "setup|"), (["build", "--urls", "a b"], "build|--urls|a b|"):
            result = subprocess.run(
                [wizard.command_path(), *args], capture_output=True, text=True, check=True
            )
            self.assertEqual(result.stdout, expected)


class EntryPointTests(unittest.TestCase):
    def test_without_a_terminal_it_explains_and_exits(self):
        for args, status in (["setup"], 1), ([], 2):
            result = subprocess.run(
                [sys.executable, "-m", "eton", *args],
                cwd=ROOT,
                capture_output=True,
                text=True,
                stdin=subprocess.DEVNULL,
                check=False,
            )
            self.assertEqual(result.returncode, status)
            self.assertNotIn("Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()
