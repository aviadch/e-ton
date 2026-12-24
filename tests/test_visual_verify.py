"""Unit tests for the PR visual verification suite's report & URL builders."""

import json
import tempfile
import unittest
from pathlib import Path

from tests import visual_verify as vv


class VisualVerifyReportTests(unittest.TestCase):
    def sample_manifest(self, *, failed: bool = False) -> dict:
        return {
            "generated_at": "2026-12-24 15:00:00 UTC",
            "sha": "abcdef1234567890",
            "short_sha": "abcdef1",
            "branch": "feat/demo",
            "unit_summary": "49 passed",
            "scenarios": [
                {
                    "id": "onboarding_desktop",
                    "title": "Onboarding Wizard (Desktop)",
                    "description": "Desktop wizard flow",
                    "status": "passed",
                    "duration_s": 4.2,
                    "checks": ["Welcome rendered", "JSON export valid"],
                    "gif": {
                        "file": "gifs/onboarding-desktop-flow.gif",
                        "title": "Desktop Onboarding Walkthrough",
                        "caption": "End-to-end walkthrough",
                        "kind": "gif",
                        "width": None,
                        "height": None,
                    },
                    "screenshots": [
                        {
                            "file": "screenshots/01-welcome-desktop.png",
                            "title": "Welcome Page",
                            "caption": "Landing view",
                            "kind": "screenshot",
                            "width": 1280,
                            "height": 860,
                        }
                    ],
                    "error": None,
                },
                {
                    "id": "epub_reader",
                    "title": "Generated Hebrew EPUB Rendering",
                    "description": "EPUB check",
                    "status": "failed" if failed else "passed",
                    "duration_s": 2.1,
                    "checks": ["EPUB built"],
                    "gif": None,
                    "screenshots": [
                        {
                            "file": "screenshots/10-epub-frontpage.png",
                            "title": "EPUB Front Page",
                            "caption": "RTL masthead",
                            "kind": "screenshot",
                            "width": 600,
                            "height": 800,
                        }
                    ],
                    "error": "Expected <rtl> direction" if failed else None,
                },
            ],
        }

    def test_github_repo_slug_parsing(self):
        self.assertEqual(
            vv.github_repo_slug("git@github.com:aviadch/e-ton.git"),
            "aviadch/e-ton",
        )
        self.assertEqual(
            vv.github_repo_slug("https://github.com/aviadch/e-ton.git"),
            "aviadch/e-ton",
        )
        self.assertEqual(
            vv.github_repo_slug("https://github.com/aviadch/e-ton"),
            "aviadch/e-ton",
        )
        self.assertIsNone(vv.github_repo_slug("https://gitlab.com/foo/bar.git"))

    def test_asset_url_rewriting(self):
        self.assertEqual(
            vv.asset_url("gifs/demo.gif"),
            "gifs/demo.gif",
        )
        self.assertEqual(
            vv.asset_url(
                "/gifs/demo.gif",
                "https://github.com/aviadch/e-ton/blob/pr-verification-assets/pr-7/abcdef1/",
                "raw=true",
            ),
            "https://github.com/aviadch/e-ton/blob/pr-verification-assets/pr-7/abcdef1/gifs/demo.gif?raw=true",
        )
        self.assertEqual(
            vv.asset_url(
                "screenshots/shot.png",
                "https://example.com/assets?token=1",
                "raw=true",
            ),
            "https://example.com/assets?token=1/screenshots/shot.png&raw=true",
        )

    def test_render_markdown_includes_marker_gifs_and_rewritten_urls(self):
        md = vv.render_markdown(
            self.sample_manifest(),
            asset_base_url="https://github.com/aviadch/e-ton/blob/pr-verification-assets/pr-12/abcdef1",
            asset_query="raw=true",
            run_url="https://github.com/aviadch/e-ton/actions/runs/999",
        )
        self.assertTrue(md.startswith(vv.COMMENT_MARKER))
        self.assertIn("E-Ton PR Visual Verification — Passed", md)
        self.assertIn("**Unit tests:** 49 passed", md)
        self.assertIn(
            "![Desktop Onboarding Walkthrough](https://github.com/aviadch/e-ton/blob/pr-verification-assets/pr-12/abcdef1/gifs/onboarding-desktop-flow.gif?raw=true)",
            md,
        )
        self.assertIn(
            "![Welcome Page](https://github.com/aviadch/e-ton/blob/pr-12/abcdef1/screenshots/01-welcome-desktop.png?raw=true)".replace(
                "blob/pr-12", "blob/pr-verification-assets/pr-12"
            ),
            md,
        )
        self.assertIn("actions/runs/999", md)

    def test_render_markdown_and_html_highlight_failures_and_escape_html(self):
        manifest = self.sample_manifest(failed=True)
        md = vv.render_markdown(manifest)
        self.assertIn("Failed (1 scenario)", md)
        self.assertIn("[!CAUTION]", md)
        self.assertIn("<details open>", md)
        self.assertIn("Expected <rtl> direction", md)

        doc = vv.render_html(manifest)
        self.assertIn("1 SCENARIO(S) FAILED", doc)
        self.assertIn("Expected &lt;rtl&gt; direction", doc)
        self.assertNotIn("Expected <rtl> direction", doc)

    def test_render_only_cli_rewrites_summary_from_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            vv.write_reports(out, self.sample_manifest())
            rc = vv.main(
                [
                    "--render-only",
                    "--out",
                    str(out),
                    "--asset-base-url",
                    "https://github.com/aviadch/e-ton/blob/pr-verification-assets/pr-5/abcdef1",
                    "--asset-query",
                    "raw=true",
                    "--unit-summary",
                    "53 passed",
                ]
            )
            self.assertEqual(rc, 0)
            summary = (out / "summary.md").read_text(encoding="utf-8")
            self.assertIn("53 passed", summary)
            self.assertIn("pr-5/abcdef1/gifs/onboarding-desktop-flow.gif?raw=true", summary)
            saved = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["unit_summary"], "53 passed")


if __name__ == "__main__":
    unittest.main()
