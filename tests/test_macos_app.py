"""First-run settings window of the Mac app, with Cocoa replaced by a fake."""

import importlib.util
import unittest
from pathlib import Path
from unittest import mock

SPEC = importlib.util.spec_from_file_location(
    "eton_macos_app", Path(__file__).resolve().parents[1] / "macos" / "app.py"
)
app = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(app)

CHOOSE, WEBSITE, CLOSE = range(3)


class ChooseSettingsTests(unittest.TestCase):
    def setUp(self):
        self.cocoa = mock.MagicMock()
        self.cocoa.NSModalResponseOK = 1
        self.panel = self.cocoa.NSOpenPanel.openPanel.return_value
        self.panel.runModal.return_value = 1
        for target in (
            mock.patch.object(app, "Cocoa", self.cocoa, create=True),
            mock.patch.object(app.subprocess, "run"),
            mock.patch.object(app.onboarding, "read_setup", return_value=("p", None)),
        ):
            target.start()
            self.addCleanup(target.stop)

    def choose(self, *answers):
        with mock.patch.object(app, "ask", side_effect=answers) as ask:
            result = app.choose_settings()
        self.assertEqual(ask.call_count, len(answers))
        return result

    def test_choosing_a_file_imports_it(self):
        self.assertEqual(self.choose(CHOOSE), ("p", None))
        app.subprocess.run.assert_not_called()

    def test_website_opens_and_returns_to_the_window(self):
        self.assertEqual(self.choose(WEBSITE, CHOOSE), ("p", None))
        app.subprocess.run.assert_called_once_with(
            ["/usr/bin/open", "https://e-ton.netlify.app/settings"], check=True
        )

    def test_cancelled_picker_returns_to_the_window(self):
        self.panel.runModal.side_effect = [0, 1]
        self.assertEqual(self.choose(CHOOSE, CHOOSE), ("p", None))

    def test_invalid_file_can_be_replaced(self):
        app.onboarding.read_setup.side_effect = [ValueError, ("p", None)]
        self.assertEqual(self.choose(CHOOSE, 0, CHOOSE), ("p", None))

    def test_closing_ends_setup(self):
        with mock.patch.object(app, "ask", return_value=CLOSE):
            self.assertFalse(app.setup())
        self.cocoa.NSOpenPanel.openPanel.assert_not_called()


if __name__ == "__main__":
    unittest.main()
