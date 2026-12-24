import json
import os
import plistlib
import smtplib
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from eton import delivery, schedule
from eton.__main__ import main

HTML = "<p>ידיעה חדשה מאתר חדשות בישראל היום בבוקר.</p>"


def article_page(body=HTML, title="כותרת בוקר"):
    return (
        f'<html lang="he"><meta charset="utf-8">'
        f"<article><h1>{title}</h1>{body}</article></html>"
    ).encode()


class TestDeliveryAndSchedule(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, ETON_NO_TELEMETRY="1")
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("ETON_SMTP_PASSWORD", None)
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name) / "home"
        self.agents = Path(folder.name) / "LaunchAgents"
        self.home.mkdir()
        self.agents.mkdir()

    def run_cli(self, *args):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            main(["--home", str(self.home), *args])
        return out.getvalue(), err.getvalue()

    def test_starttls_on_port_587_and_explicit_security(self):
        epub = self.home / "E-Ton.epub"
        epub.write_bytes(b"epub-bytes")
        settings = {
            "mode": "email",
            "sender": "reader@icloud.com",
            "kindle": "device@kindle.com",
            "smtp_host": "smtp.mail.me.com",
            "port": 587,
        }
        with (
            patch.dict(os.environ, ETON_SMTP_PASSWORD="app-password"),
            patch("eton.delivery.smtplib.SMTP") as smtp_cls,
        ):
            result = delivery.send(epub, settings, confirm=True)
        self.assertIn("SMTP accepted", result)
        smtp_cls.assert_called_once_with("smtp.mail.me.com", 587, timeout=30)
        conn = smtp_cls.return_value.__enter__.return_value
        conn.starttls.assert_called_once()
        conn.login.assert_called_once_with("reader@icloud.com", "app-password")
        conn.send_message.assert_called_once()
        self.assertTrue(epub.with_suffix(".sent").exists())

    def test_configure_email_presets_and_validation(self):
        self.run_cli("init", "--israel")
        profile_path = self.home / "profile.json"

        icloud = delivery.configure_email(
            profile_path, sender="user@icloud.com", kindle="my@kindle.com"
        )
        self.assertEqual(icloud["smtp_host"], "smtp.mail.me.com")
        self.assertEqual(icloud["port"], 587)
        self.assertEqual(icloud["security"], "starttls")

        gmail = delivery.configure_email(
            profile_path, sender="user@gmail.com", kindle="my@kindle.com"
        )
        self.assertEqual(gmail["smtp_host"], "smtp.gmail.com")
        self.assertEqual(gmail["port"], 465)
        self.assertEqual(gmail["security"], "ssl")

        with self.assertRaisesRegex(ValueError, "smtp-host"):
            delivery.configure_email(
                profile_path, sender="user@custom.example", kindle="my@kindle.com"
            )
        with self.assertRaisesRegex(ValueError, "@kindle.com"):
            delivery.configure_email(
                profile_path, sender="user@gmail.com", kindle="user@gmail.com"
            )

    def test_keychain_store_read_delete_never_passes_secret_in_argv(self):
        settings = {
            "mode": "email",
            "sender": "user@gmail.com",
            "kindle": "my@kindle.com",
            "smtp_host": "smtp.gmail.com",
        }
        secret = "abcd efgh ijkl mnop"
        calls = []

        def fake_run(args, **kwargs):
            calls.append((args, kwargs))
            if args == ["/usr/bin/security", "-i"]:
                return subprocess.CompletedProcess(args, 0, "", "")
            if "find-generic-password" in args:
                return subprocess.CompletedProcess(args, 0, secret + "\n", "")
            if "delete-generic-password" in args:
                return subprocess.CompletedProcess(args, 0, "", "")
            raise AssertionError(f"Unexpected call: {args}")

        with (
            patch("eton.delivery.sys.platform", "darwin"),
            patch("eton.delivery.subprocess.run", side_effect=fake_run),
        ):
            account = delivery.store_password(settings, secret)
            self.assertEqual(account, "user@gmail.com@smtp.gmail.com")
            add_args, add_kwargs = calls[0]
            self.assertEqual(add_args, ["/usr/bin/security", "-i"])
            self.assertNotIn(secret, " ".join(add_args))
            self.assertIn(secret.encode().hex(), add_kwargs["input"])
            self.assertNotIn(secret, add_kwargs["input"])

            self.assertEqual(delivery.resolve_password(settings), secret)
            with patch.dict(os.environ, ETON_SMTP_PASSWORD="env-override"):
                self.assertEqual(delivery.resolve_password(settings), "env-override")

            self.assertTrue(delivery.delete_password(settings))

            with self.assertRaisesRegex(ValueError, "single line"):
                delivery.store_password(settings, "line1\nline2")

    def test_deliver_cli_setup_set_password_test_and_clear(self):
        self.run_cli("init", "--israel")
        pw_file = self.home / "pw.txt"
        pw_file.write_text("my-app-pass\n", encoding="utf-8")

        stored = {}

        def fake_store(settings, pw):
            stored["pw"] = pw
            return delivery.keychain_account(settings)

        with (
            patch("eton.delivery.store_password", side_effect=fake_store),
            patch("eton.delivery.read_keychain_password", side_effect=lambda s: stored.get("pw")),
            patch("eton.delivery.delete_password", side_effect=lambda s: stored.pop("pw", None) is not None),
            patch("eton.delivery.smtplib.SMTP_SSL") as smtp_cls,
        ):
            out, _ = self.run_cli(
                "deliver",
                "--setup",
                "--sender",
                "user@gmail.com",
                "--kindle",
                "dev@kindle.com",
                "--set-password",
                "--password-file",
                str(pw_file),
            )
            self.assertIn("smtp.gmail.com:465", out)
            self.assertIn("macOS Keychain", out)
            self.assertEqual(stored["pw"], "my-app-pass")

            out, _ = self.run_cli("deliver", "--test")
            self.assertIn("SMTP login succeeded", out)
            conn = smtp_cls.return_value.__enter__.return_value
            conn.login.assert_called_once_with("user@gmail.com", "my-app-pass")
            conn.noop.assert_called_once()

            out, _ = self.run_cli("deliver", "--clear-password")
            self.assertIn("Removed SMTP password", out)

    def test_parse_time_and_days(self):
        self.assertEqual(schedule.parse_time("07:00"), (7, 0))
        self.assertEqual(schedule.parse_time("7:35"), (7, 35))
        self.assertEqual(schedule.parse_time("23:59"), (23, 59))
        for bad in ("24:00", "07:60", "7am", "-1:00"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                schedule.parse_time(bad)

        self.assertIsNone(schedule.parse_days("daily"))
        self.assertEqual(schedule.parse_days("weekdays"), [1, 2, 3, 4, 5])
        self.assertEqual(schedule.parse_days("sun-thu"), [0, 1, 2, 3, 4])
        self.assertEqual(schedule.parse_days("sun-fri"), [0, 1, 2, 3, 4, 5])
        self.assertEqual(schedule.parse_days("fri-sun"), [0, 5, 6])
        self.assertEqual(schedule.parse_days("sun, wed, fri"), [0, 3, 5])
        self.assertIsNone(schedule.parse_days("sun-sat"))
        with self.assertRaises(ValueError):
            schedule.parse_days("funday")

    def test_build_plist_has_no_secrets(self):
        payload = schedule.build_plist(
            self.home,
            hour=7,
            minute=15,
            weekdays=[0, 1, 2, 3, 4],
            front_pages=["N12", "ynet"],
            deliver=True,
            wait_network=45,
        )
        self.assertEqual(payload["Umask"], 0o077)
        self.assertEqual(len(payload["StartCalendarInterval"]), 5)
        self.assertEqual(
            payload["StartCalendarInterval"][0], {"Weekday": 0, "Hour": 7, "Minute": 15}
        )
        args = payload["ProgramArguments"]
        self.assertIn("--deliver", args)
        self.assertIn("--front-pages", args)
        self.assertIn("N12", args)
        self.assertNotIn("ETON_SMTP_PASSWORD", payload["EnvironmentVariables"])

    def test_schedule_install_status_remove(self):
        self.run_cli("init", "--israel")
        profile_path = self.home / "profile.json"
        launchctl_calls = []

        def fake_launchctl(args, **kwargs):
            launchctl_calls.append(args)
            return subprocess.CompletedProcess(args, 0, "", "")

        with (
            patch("eton.schedule.sys.platform", "darwin"),
            patch("eton.schedule.agents_dir", return_value=self.agents),
            patch("eton.schedule.subprocess.run", side_effect=fake_launchctl),
            patch("eton.delivery.read_keychain_password", return_value=None),
        ):
            # Delivering without email setup is rejected.
            with self.assertRaisesRegex(ValueError, "Configure email"):
                self.run_cli("schedule", "install", "--time", "07:00", "--deliver")

            delivery.configure_email(
                profile_path, sender="user@gmail.com", kindle="dev@kindle.com"
            )
            # Delivering without stored password is rejected.
            with self.assertRaisesRegex(ValueError, "Keychain"):
                self.run_cli("schedule", "install", "--time", "07:00", "--deliver")

        with (
            patch("eton.schedule.sys.platform", "darwin"),
            patch("eton.schedule.agents_dir", return_value=self.agents),
            patch("eton.schedule.subprocess.run", side_effect=fake_launchctl),
            patch("eton.delivery.read_keychain_password", return_value="secret-pw"),
        ):
            out, _ = self.run_cli(
                "schedule",
                "install",
                "--time",
                "07:30",
                "--days",
                "sun-thu",
                "--front-pages",
                "N12",
                "--deliver",
            )
            self.assertIn("sun-thu 07:30", out)
            self.assertIn("auto-deliver", out)

            plist_file = schedule.plist_path(self.home)
            self.assertTrue(plist_file.is_file())
            parsed = plistlib.loads(plist_file.read_bytes())
            self.assertEqual(parsed["Label"], schedule.label_for(self.home))
            self.assertIn("bootstrap", launchctl_calls[-1])

            profile = json.loads(profile_path.read_text(encoding="utf-8"))
            self.assertEqual(profile["schedule"], "sun-thu 07:30")

            (self.home / "schedule.log").write_text("first line\nSMTP accepted\n", encoding="utf-8")
            status_out, _ = self.run_cli("schedule", "status")
            self.assertIn("loaded", status_out)
            self.assertIn("Auto-deliver: yes", status_out)
            self.assertIn("Last log: SMTP accepted", status_out)

            rem_out, _ = self.run_cli("schedule", "remove")
            self.assertIn("Removed", rem_out)
            self.assertFalse(plist_file.exists())
            profile = json.loads(profile_path.read_text(encoding="utf-8"))
            self.assertEqual(profile["schedule"], "on demand")

    def test_schedule_run_idempotency_and_uncertain_guard(self):
        self.run_cli("init", "--demo")
        profile_path = self.home / "profile.json"
        delivery.configure_email(
            profile_path, sender="user@gmail.com", kindle="dev@kindle.com"
        )
        with (
            patch.dict(os.environ, ETON_SMTP_PASSWORD="pw"),
            patch("eton.delivery.smtplib.SMTP_SSL") as smtp_cls,
        ):
            out1, _ = self.run_cli(
                "schedule", "run", "--deliver", "--date", "2026-12-24"
            )
            self.assertIn("E-Ton.epub", out1)
            self.assertIn("SMTP accepted", out1)
            conn = smtp_cls.return_value.__enter__.return_value
            self.assertEqual(conn.send_message.call_count, 1)

            # Second run on same date is completely idempotent.
            out2, _ = self.run_cli(
                "schedule", "run", "--deliver", "--date", "2026-12-24"
            )
            self.assertIn("Edition already exists", out2)
            self.assertIn("already delivered", out2)
            self.assertEqual(conn.send_message.call_count, 1)

            # Pre-built edition with .sending marker must NEVER be retried.
            epub2 = self.home / "editions" / "2026-12-25" / "E-Ton.epub"
            epub2.parent.mkdir(parents=True)
            epub2.write_bytes(b"epub")
            epub2.with_suffix(".sending").write_text("2026-12-25T05:00:00Z")
            with self.assertRaisesRegex(ValueError, "uncertain"):
                self.run_cli("schedule", "run", "--deliver", "--date", "2026-12-25")

    def test_wait_for_network(self):
        attempts = MagicMock(side_effect=[OSError("offline"), [("ok",)]])
        with (
            patch("eton.schedule.socket.getaddrinfo", attempts),
            patch("eton.schedule.time.sleep") as sleep_mock,
        ):
            self.assertTrue(schedule.wait_for_network(["www.ynet.co.il"], timeout=5))
        self.assertEqual(attempts.call_count, 2)
        sleep_mock.assert_called_once()

    def test_deliver_guide_works_without_profile(self):
        out, _ = self.run_cli("deliver", "--guide")
        self.assertIn("https://www.amazon.com/mycd", out)
        self.assertIn("https://myaccount.google.com/apppasswords", out)
        self.assertIn("https://account.apple.com", out)
        self.assertIn("deliver --setup", out)

    def test_auth_error_surfaces_provider_app_password_hint(self):
        settings = {
            "mode": "email",
            "sender": "reader@gmail.com",
            "kindle": "dev@kindle.com",
            "smtp_host": "smtp.gmail.com",
            "port": 465,
            "security": "ssl",
        }
        with (
            patch.dict(os.environ, ETON_SMTP_PASSWORD="wrong"),
            patch("eton.delivery.smtplib.SMTP_SSL") as smtp_cls,
        ):
            smtp_cls.return_value.__enter__.return_value.login.side_effect = (
                smtplib.SMTPAuthenticationError(535, b"BadCredentials")
            )
            with self.assertRaisesRegex(
                ValueError, "myaccount.google.com/apppasswords"
            ):
                delivery.test_connection(settings)

    def test_interactive_setup_wizard_retries_auth_and_installs_schedule(self):
        self.run_cli("init", "--israel")
        profile_path = self.home / "profile.json"
        answers = iter(
            [
                "n",  # open amazon.com/mycd?
                "reader@gmail.com",  # sender
                "not-a-kindle@gmail.com",  # invalid kindle -> reprompt
                "dev@kindle.com",  # valid kindle
                "n",  # open Gmail app passwords page?
                "y",  # retry after first auth failure?
                "y",  # install automatic schedule?
                "07:30",  # time
                "sun-thu",  # days
            ]
        )
        passwords = iter(["bad-pw", "good-app-pw"])
        lines = []
        stored = {}
        scheduled = []

        def fake_store(settings, pw):
            stored["pw"] = pw
            return delivery.keychain_account(settings)

        def fake_test(settings):
            if stored.get("pw") != "good-app-pw":
                raise ValueError(delivery.auth_error_hint(settings))
            return "SMTP login succeeded (smtp.gmail.com:465, SSL)."

        def fake_schedule(time_str, days):
            scheduled.append((time_str, days))
            return f"Installed macOS LaunchAgent ({days} {time_str})."

        with (
            patch("eton.delivery.sys.platform", "darwin"),
            patch("eton.delivery.store_password", side_effect=fake_store),
            patch("eton.delivery.test_connection", side_effect=fake_test),
        ):
            updated = delivery.interactive_setup(
                profile_path,
                input_fn=lambda _: next(answers),
                getpass_fn=lambda _: next(passwords),
                print_fn=lines.append,
                open_url=lambda _: True,
                schedule_install_fn=fake_schedule,
            )

        self.assertEqual(updated["smtp_host"], "smtp.gmail.com")
        self.assertEqual(updated["port"], 465)
        self.assertEqual(stored["pw"], "good-app-pw")
        self.assertEqual(scheduled, [("07:30", "sun-thu")])
        joined = "\n".join(lines)
        self.assertIn("Detected Gmail SMTP", joined)
        self.assertIn("myaccount.google.com/apppasswords", joined)
        self.assertIn("SMTP login succeeded", joined)
        self.assertIn("Installed macOS LaunchAgent", joined)

