import json
import os
import stat
import sys
import unittest
import uuid
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from eton import telemetry
from eton.__main__ import main

HTML = "<p>ידיעה חדשה מאתר חדשות בישראל היום בבוקר.</p>"


def article_page(body=HTML, title="כותרת סודית שלא תישלח"):
    return (
        f'<html lang="he"><meta charset="utf-8">'
        f"<article><h1>{title}</h1>{body}</article></html>"
    ).encode()


class TestTelemetry(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.env_file = self.home / "test.env"
        env_file = patch.object(telemetry, "ENV_FILE", self.env_file)
        env_file.start()
        self.addCleanup(env_file.stop)

    def run_cli(self, *args):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            main(["--home", str(self.home), *args])
        return out.getvalue(), err.getvalue()

    def test_inactive_without_api_key_makes_no_requests(self):
        with (
            patch.dict(os.environ, {}, clear=False),
            patch("eton.telemetry.send", side_effect=AssertionError),
        ):
            os.environ.pop("ETON_TELEMETRY_KEY", None)
            self.run_cli("init", "--israel")
            self.assertFalse((self.home / telemetry.ID_FILE).exists())

    def test_env_file_supplies_key_and_environment_wins(self):
        self.env_file.write_text(
            "# comment\nETON_TELEMETRY_KEY='phc_file'\n"
            "ETON_TELEMETRY_HOST=https://file.example/\n",
            encoding="utf-8",
        )
        with patch.dict(os.environ):
            os.environ.pop("ETON_TELEMETRY_KEY", None)
            os.environ.pop("ETON_TELEMETRY_HOST", None)
            self.assertEqual(telemetry.api_key(), "phc_file")
            self.assertEqual(telemetry.endpoint(), "https://file.example/capture/")
            os.environ["ETON_TELEMETRY_KEY"] = "phc_env"
            self.assertEqual(telemetry.api_key(), "phc_env")

    def test_demo_is_strictly_offline_even_with_key(self):
        with (
            patch.dict(os.environ, ETON_TELEMETRY_KEY="phc_test_key"),
            patch("eton.telemetry.send", side_effect=AssertionError),
            patch("eton.sources.fetch", side_effect=AssertionError),
        ):
            self.run_cli("init", "--demo")
            self.run_cli("build")
            self.run_cli("list")
            self.run_cli("deliver")
        self.assertFalse((self.home / telemetry.ID_FILE).exists())

    def test_env_opt_out_variables(self):
        for var in ("ETON_NO_TELEMETRY", "DO_NOT_TRACK"):
            with (
                self.subTest(var=var),
                patch.dict(os.environ, {"ETON_TELEMETRY_KEY": "phc_test", var: "1"}),
                patch("eton.telemetry.send", side_effect=AssertionError),
            ):
                self.assertFalse(telemetry.is_active(self.home))
                self.assertFalse(telemetry.track(self.home, "eton_init"))
                self.assertFalse((self.home / telemetry.ID_FILE).exists())

    def test_init_build_deliver_payloads_and_privacy(self):
        sent = []

        def capture(payload):
            sent.append(payload)
            return True

        with (
            patch.dict(os.environ, ETON_TELEMETRY_KEY="phc_test_key"),
            patch("eton.telemetry.send", side_effect=capture),
        ):
            _, err = self.run_cli("init", "--israel")
            self.assertIn("Anonymous usage telemetry is enabled", err)

            # Add sensitive-looking data to profile to verify none of it leaks.
            profile_path = self.home / "profile.json"
            profile = json.loads(profile_path.read_text(encoding="utf-8"))
            profile["interests"] = ["מיסוי אישי סודי", "בריאות"]
            profile["publishers"].append(
                {
                    "name": "Private Internal Newsletter",
                    "section": "Secret Team",
                    "homepage": "https://private.internal.example/",
                }
            )
            profile_path.write_text(json.dumps(profile), encoding="utf-8")

            secret_url = "https://www.ynet.co.il/news/article/secret-slug-999"
            private_url = "https://private.internal.example/post/42"
            blocked_url = "https://13tv.co.il/item/news/blocked-1"
            saved_file = self.home / "private-saved-page.html"
            saved_file.write_bytes(
                article_page(
                    body="<p>ידיעה שנייה שונה מהערוץ הפרטי.</p>",
                    title="כותרת אישית רגישה",
                )
            )

            def fake_fetch(url, hosts):
                if "13tv.co.il" in url:
                    raise ValueError("Source returned HTTP 403")
                return article_page(title="כותרת מ־ynet")

            with patch("eton.sources.fetch", side_effect=fake_fetch):
                self.run_cli(
                    "build",
                    "--urls",
                    secret_url,
                    blocked_url,
                    "--saved",
                    private_url,
                    str(saved_file),
                )
            self.run_cli("deliver")

        self.assertEqual(
            [p["event"] for p in sent], ["eton_init", "eton_build", "eton_deliver"]
        )
        # Same valid random UUIDv4 reused across all events.
        ids = {p["distinct_id"] for p in sent}
        self.assertEqual(len(ids), 1)
        uid = uuid.UUID(next(iter(ids)))
        self.assertEqual(uid.version, 4)

        if sys.platform != "win32":
            mode = stat.S_IMODE((self.home / telemetry.ID_FILE).stat().st_mode)
            self.assertEqual(mode, 0o600)

        for payload in sent:
            props = payload["properties"]
            self.assertEqual(payload["api_key"], "phc_test_key")
            self.assertIs(props["$process_person_profile"], False)
            self.assertIsNone(props["$ip"])
            self.assertIs(props["$geoip_disable"], True)
            raw = json.dumps(payload, ensure_ascii=False)
            for forbidden in (
                secret_url,
                private_url,
                blocked_url,
                "secret-slug-999",
                "private-saved-page",
                "Private Internal Newsletter",
                "Secret Team",
                "מיסוי אישי סודי",
                "כותרת אישית רגישה",
                "כותרת מ־ynet",
                str(self.home),
            ):
                self.assertNotIn(forbidden, raw)

        build_props = sent[1]["properties"]
        self.assertEqual(build_props["input_mode"], "mixed")
        self.assertEqual(build_props["article_count"], 2)
        self.assertEqual(build_props["publishers"], ["custom", "ynet"])
        self.assertEqual(build_props["publisher_counts"], {"custom": 1, "ynet": 1})
        self.assertEqual(build_props["skipped_count"], 1)
        self.assertEqual(build_props["skipped_publishers"], {"חדשות 13": 1})
        self.assertIn("custom", build_props["profile_publishers"])
        self.assertIn("ynet", build_props["profile_publishers"])
        self.assertEqual(build_props["delivery_mode"], "local")
        self.assertIs(build_props["has_schedule"], False)

        deliver_props = sent[2]["properties"]
        self.assertEqual(deliver_props["delivery_mode"], "local")
        self.assertIs(deliver_props["confirmed"], False)

    def test_empty_build_tracks_skipped_publishers(self):
        sent = []
        with (
            patch.dict(os.environ, ETON_TELEMETRY_KEY="phc_test_key"),
            patch("eton.telemetry.send", side_effect=lambda p: sent.append(p) or True),
        ):
            self.run_cli("init", "--israel")
            with (
                patch("eton.sources.fetch", side_effect=ValueError("HTTP 403")),
                self.assertRaisesRegex(ValueError, "No new"),
            ):
                self.run_cli("build", "--urls", "https://13tv.co.il/item/news/123")
        self.assertEqual(sent[-1]["event"], "eton_build_empty")
        self.assertEqual(sent[-1]["properties"]["skipped_publishers"], {"חדשות 13": 1})
        self.assertEqual(sent[-1]["properties"]["skipped_count"], 1)

    def test_telemetry_cli_toggle_and_status(self):
        sent = []
        with (
            patch.dict(os.environ, ETON_TELEMETRY_KEY="phc_test_key"),
            patch("eton.telemetry.send", side_effect=lambda p: sent.append(p) or True),
        ):
            self.run_cli("init", "--israel")
            self.assertTrue((self.home / telemetry.ID_FILE).exists())

            out, _ = self.run_cli("telemetry", "status")
            self.assertIn("Telemetry: enabled", out)

            out, _ = self.run_cli("telemetry", "off")
            self.assertIn("disabled", out)
            self.assertFalse((self.home / telemetry.ID_FILE).exists())

            out, _ = self.run_cli("telemetry", "status")
            self.assertIn("disabled (profile)", out)
            self.assertIn("Anonymous ID: none", out)

            before = len(sent)
            self.run_cli("list")
            self.assertEqual(len(sent), before)

            out, _ = self.run_cli("telemetry", "on")
            self.assertIn("enabled", out)
            self.run_cli("list")
            self.assertEqual(len(sent), before + 1)
            self.assertEqual(sent[-1]["event"], "eton_list")

    def test_network_errors_never_break_cli(self):
        with (
            patch.dict(os.environ, ETON_TELEMETRY_KEY="phc_test_key"),
            patch("eton.telemetry.send", side_effect=OSError("connection refused")),
        ):
            out, _ = self.run_cli("init", "--israel")
            self.assertIn("profile.json", out)

    def test_invalid_telemetry_profile_value_rejected(self):
        with patch("eton.telemetry.send", return_value=True):
            self.run_cli("init")
        profile_path = self.home / "profile.json"
        data = json.loads(profile_path.read_text(encoding="utf-8"))
        data["telemetry"] = "yes"
        profile_path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(TypeError, "telemetry"):
            self.run_cli("list")

    def test_non_https_host_rejected(self):
        with patch.dict(
            os.environ,
            {
                "ETON_TELEMETRY_KEY": "phc_test",
                "ETON_TELEMETRY_HOST": "http://insecure.example",
            },
        ):
            with self.assertRaisesRegex(ValueError, "HTTPS"):
                telemetry.endpoint()
            # track() swallows it silently without breaking CLI.
            self.assertFalse(telemetry.track(self.home, "eton_init"))

    def test_send_posts_json_to_posthog_capture_endpoint(self):
        with (
            patch.dict(
                os.environ,
                {
                    "ETON_TELEMETRY_KEY": "phc_live_key",
                    "ETON_TELEMETRY_HOST": "https://us.i.posthog.com/",
                },
            ),
            patch("eton.telemetry.requests.Session.post") as post,
        ):
            post.return_value.status_code = 200
            ok = telemetry.track(self.home, "eton_init", {"preset": "israel"})
        self.assertTrue(ok)
        post.assert_called_once()
        args, kwargs = post.call_args
        self.assertEqual(args[0], "https://us.i.posthog.com/capture/")
        self.assertEqual(kwargs["json"]["api_key"], "phc_live_key")
        self.assertEqual(kwargs["json"]["event"], "eton_init")
        self.assertEqual(kwargs["json"]["properties"]["preset"], "israel")
        self.assertIsNone(kwargs["json"]["properties"]["$ip"])
        self.assertIs(kwargs["json"]["properties"]["$process_person_profile"], False)
        self.assertIs(kwargs["json"]["properties"]["$geoip_disable"], True)
