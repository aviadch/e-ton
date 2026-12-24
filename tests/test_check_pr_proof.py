"""Unit tests for PR verification proof policy checks."""

import json
import tempfile
import unittest
from pathlib import Path

from tests import check_pr_proof as cpp

PNG_HEADER = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
GIF_HEADER = b"GIF89a" + b"\x00" * 16


class PrProofPolicyTests(unittest.TestCase):
    def test_rejects_empty_or_missing_section(self):
        self.assertTrue(cpp.validate_pr_body(""))
        self.assertTrue(cpp.validate_pr_body("## Summary\nJust fixed a bug."))

    def test_rejects_unfilled_template_placeholder(self):
        template = Path(__file__).resolve().parents[1] / ".github/pull_request_template.md"
        errors = cpp.validate_pr_body(template.read_text(encoding="utf-8"))
        self.assertTrue(any("placeholder" in e.lower() for e in errors), errors)

    def test_accepts_embedded_screenshot_or_gif(self):
        body = (
            "## Summary\nUpdated wizard spacing.\n\n"
            "## Verification Proof\n"
            "![Onboarding walkthrough](https://github.com/user-attachments/assets/abc-123)\n"
        )
        self.assertEqual(cpp.validate_pr_body(body), [])

    def test_accepts_checked_visual_verification_checklist(self):
        body = (
            "## Summary\nAdjusted EPUB stylesheet.\n\n"
            "## Verification Proof\n"
            "- [x] Automated `PR Visual Verification` suite ran and posted updated screenshots & GIFs\n"
            "- [x] Visually inspected screenshots / GIFs for RTL, typography, and layout regressions\n"
        )
        self.assertEqual(cpp.validate_pr_body(body), [])

    def test_rejects_unchecked_checklist_without_media(self):
        body = (
            "## Summary\nChange.\n\n"
            "## Verification Proof\n"
            "- [ ] Automated `PR Visual Verification` suite ran\n"
        )
        errors = cpp.validate_pr_body(body)
        self.assertTrue(errors)

    def test_manifest_validation_checks_real_png_and_gif_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "screenshots").mkdir()
            (root / "gifs").mkdir()
            (root / "screenshots/shot.png").write_bytes(PNG_HEADER)
            (root / "gifs/flow.gif").write_bytes(GIF_HEADER)
            manifest = {
                "scenarios": [
                    {
                        "id": "demo",
                        "status": "passed",
                        "screenshots": [{"file": "screenshots/shot.png"}],
                        "gif": {"file": "gifs/flow.gif"},
                    }
                ]
            }
            manifest_path = root / "manifest.json"
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            self.assertEqual(cpp.validate_manifest(manifest_path), [])

            # Corrupt GIF header should fail
            (root / "gifs/flow.gif").write_bytes(b"not-a-gif")
            errors = cpp.validate_manifest(manifest_path)
            self.assertTrue(any("valid GIF" in e for e in errors), errors)

            # Zero GIFs should fail unless allow_no_gif
            manifest["scenarios"][0]["gif"] = None
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            self.assertTrue(cpp.validate_manifest(manifest_path))
            self.assertEqual(cpp.validate_manifest(manifest_path, require_gif=False), [])


if __name__ == "__main__":
    unittest.main()
