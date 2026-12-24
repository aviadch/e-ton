import json
import plistlib
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from eton import delivery, onboarding, schedule
from eton.__main__ import load_profile
from macos import app

EMAIL = {"mode": "email", "sender": "reader@gmail.com", "kindle": "device@kindle.com"}
PLAN = {"days": ["sun", "wed"], "time": "06:45"}


class OnboardingTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.path = self.home / "E-Ton.settings.json"
        self.profile = self.home / "profile.json"
        self.enterContext(
            patch.object(schedule, "agents_dir", return_value=self.home / "agents")
        )
        self.enterContext(patch.object(schedule, "_require_macos"))
        self.enterContext(patch.object(schedule, "_bootout"))
        self.bootstrap = self.enterContext(patch.object(schedule, "_bootstrap"))

    def setup_file(self, **changes):
        data = {
            "version": 1,
            "publishers": ["N12", "ynet"],
            "interests": ["כלכלה"],
            "max_articles": 4,
            "schedule": None,
            "delivery": {"mode": "local"},
        }
        self.path.write_text(json.dumps({**data, **changes}), encoding="utf-8")
        return onboarding.read_setup(self.path)

    def test_private_local_and_manual_profiles(self):
        for mode in ("local", "manual"):
            with self.subTest(mode=mode):
                profile, plan = self.setup_file(delivery={"mode": mode})
                onboarding.install(self.home, profile, plan)
                result = load_profile(self.profile)
                self.assertEqual(result["delivery"], {"mode": mode})
                self.assertEqual(result["max_articles"], 4)
                self.assertEqual(
                    [p["name"] for p in result["publishers"]], ["N12", "ynet"]
                )
                self.assertEqual(
                    result["publishers"][0]["homepage"], "https://www.n12.co.il/"
                )
                self.assertFalse(result["telemetry"])
                self.assertEqual(self.profile.stat().st_mode & 0o777, 0o600)
                self.bootstrap.assert_not_called()
                self.profile.unlink()

    def test_rejects_untrusted_values(self):
        for change in [
            {"version": True},
            {"version": 2},
            {"publishers": []},
            {"publishers": ["--deliver"]},
            {"publishers": ["ynet", "ynet"]},
            {"interests": ["unrecognized"]},
            {"max_articles": False},
            {"max_articles": 101},
            {"sources": []},
            {"schedule": {**PLAN, "time": "25:30"}},
            {"schedule": {**PLAN, "days": []}},
            {"schedule": {**PLAN, "days": ["daily"]}},
            {"schedule": {**PLAN, "command": "anything"}},
            {"delivery": {**EMAIL, "smtp_host": "evil.example"}},
            {"delivery": {**EMAIL, "password": "untrusted"}},
            {"delivery": {**EMAIL, "kindle": "other@example.org"}},
            {"delivery": {**EMAIL, "sender": "reader@unknown.example"}},
            {"delivery": {**EMAIL, "sender": "reader\nname@gmail.com"}},
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.setup_file(**change)
        self.path.write_bytes(b" " * (onboarding.LIMIT + 1))
        with self.assertRaises(ValueError):
            onboarding.read_setup(self.path)
        self.assertFalse(self.profile.exists())

    def test_existing_profile_or_schedule_is_preserved(self):
        profile, plan = self.setup_file(schedule=PLAN, delivery=EMAIL)
        for path in (self.profile, schedule.plist_path(self.home)):
            path.parent.mkdir(exist_ok=True)
            path.write_text("existing")
            with (
                patch.object(delivery, "read_keychain_password") as read,
                self.assertRaises(FileExistsError),
            ):
                onboarding.install(self.home, profile, plan)
            read.assert_not_called()
            self.assertEqual(path.read_text(), "existing")
            path.unlink()

    def test_frozen_launch_agent_uses_installed_executable(self):
        with patch.object(sys, "frozen", True, create=True):
            onboarding.install(self.home, *self.setup_file(schedule=PLAN))
        plist = plistlib.loads(schedule.plist_path(self.home).read_bytes())
        self.assertEqual(plist["ProgramArguments"][:2], [sys.executable, "--home"])
        self.assertEqual(
            plist["ProgramArguments"][-3:], ["--front-pages", "N12", "ynet"]
        )
        self.assertNotIn("--deliver", plist["ProgramArguments"])
        self.assertEqual(plist["WorkingDirectory"], str(self.home.resolve()))
        self.assertEqual(load_profile(self.profile)["schedule"], "sun,wed 06:45")

    def test_email_auth_before_storage_and_schedule_without_sending(self):
        profile, plan = self.setup_file(delivery=EMAIL, schedule=PLAN)
        with (
            patch.object(delivery, "read_keychain_password", return_value=None),
            patch.object(delivery, "store_password") as store,
            patch.object(delivery, "has_password", return_value=True),
            patch.object(delivery, "_open_smtp") as smtp,
        ):
            conn = smtp.return_value.__enter__.return_value
            conn.login.side_effect = OSError("offline")
            with self.assertRaises(OSError):
                onboarding.install(self.home, profile, plan, password="fixture")
            store.assert_not_called()
            self.assertFalse(self.profile.exists())
            conn.login.side_effect = None
            onboarding.install(self.home, profile, plan, password="fixture")
            smtp.assert_called_with("smtp.gmail.com", 465, "ssl")
            conn.login.assert_called_with(EMAIL["sender"], "fixture")
            conn.send_message.assert_not_called()
            store.assert_called_once_with(profile["delivery"], "fixture", replace=False)
        self.assertNotIn("fixture", self.profile.read_text())
        plist = plistlib.loads(schedule.plist_path(self.home).read_bytes())
        self.assertIn("--deliver", plist["ProgramArguments"])

    def test_bootstrap_failure_cleans_up_new_state_only(self):
        self.bootstrap.side_effect = ValueError("launchctl failed")
        for existing in (None, "stored"):
            with (
                patch.object(delivery, "read_keychain_password", return_value=existing),
                patch.object(delivery, "test_connection"),
                patch.object(delivery, "has_password", return_value=True),
                patch.object(delivery, "store_password") as store,
                patch.object(delivery, "delete_password") as delete,
                self.assertRaisesRegex(ValueError, "launchctl failed"),
            ):
                onboarding.install(
                    self.home,
                    *self.setup_file(delivery=EMAIL, schedule=PLAN),
                    password=None if existing else "fixture",
                )
            self.assertFalse(self.profile.exists())
            self.assertFalse(schedule.plist_path(self.home).exists())
            self.assertEqual(store.call_count, int(not existing))
            self.assertEqual(delete.call_count, int(not existing))

    def test_cancelling_local_review_has_no_side_effects(self):
        self.setup_file(schedule=PLAN, delivery=EMAIL)
        cocoa = MagicMock()
        panel = cocoa.NSOpenPanel.openPanel.return_value
        panel.runModal.return_value = cocoa.NSModalResponseOK
        panel.URL.return_value.path.return_value = str(self.path)
        with (
            patch.object(app, "Cocoa", cocoa, create=True),
            patch.object(app, "HOME", self.home),
            patch.object(app, "ask", return_value=0) as review,
            patch.object(delivery, "read_keychain_password") as read,
            patch.object(onboarding, "install") as install,
        ):
            self.assertFalse(app.setup())
            self.assertIn(EMAIL["kindle"], review.call_args.args[1])
            read.assert_not_called()
            install.assert_not_called()
