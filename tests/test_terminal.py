"""Keyboard behavior and Hebrew ordering of the terminal prompts."""

import io
import unittest
from unittest import mock

from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from eton import terminal
from eton.terminal import Back, Option, PlainScreen, Screen

UP, DOWN, ENTER, ESC, CTRL_C = "\x1b[A", "\x1b[B", "\r", "\x1b", "\x03"
OPTIONS = [Option("a", "ראשון"), Option("b", "שני"), Option("c", "שלישי")]


def number(value):
    if not value.isdecimal():
        raise ValueError("יש להזין מספר")
    return int(value)


class ScreenTests(unittest.TestCase):
    def press(self, keys, question):
        with create_pipe_input() as pipe:
            pipe.send_text(keys)
            self.screen = Screen(input=pipe, output=DummyOutput(), reorder=False)
            return question(self.screen)

    def select(self, keys, **options):
        return self.press(keys, lambda ui: ui.select("כותרת", OPTIONS, **options))

    def check(self, keys, selected=("a",), **options):
        return self.press(keys, lambda ui: ui.check("כותרת", OPTIONS, selected, **options))

    def ask(self, keys, **options):
        return self.press(keys, lambda ui: ui.ask("כותרת", number, **options))

    def test_select_moves_wraps_and_starts_at_the_default(self):
        self.assertEqual(self.select(ENTER), "a")
        self.assertEqual(self.select(DOWN + "j" + ENTER), "c")
        self.assertEqual(self.select(UP + ENTER), "c")
        self.assertEqual(self.select(ENTER, default="b"), "b")

    def test_escape_goes_back_only_where_offered(self):
        with self.assertRaises(Back):
            self.select(ESC)
        self.assertEqual(self.select(ESC + "k" + ENTER, back=False), "c")
        with self.assertRaises(Back):
            self.ask("12" + ESC)

    def test_control_c_stops_everywhere(self):
        for question in (self.select, self.check, self.ask):
            with self.subTest(question.__name__), self.assertRaises(KeyboardInterrupt):
                question(CTRL_C)

    def test_check_toggles_all_and_keeps_display_order(self):
        self.assertEqual(self.check(DOWN + DOWN + " " + ENTER), ["a", "c"])
        for key in "aש":
            self.assertEqual(self.check(key + ENTER), ["a", "b", "c"])
        self.assertEqual(self.check("aa" + ENTER), [])

    def test_check_refuses_an_empty_required_list(self):
        self.assertEqual(self.check(" " + ENTER + DOWN + " " + ENTER, required="חובה"), ["b"])

    def test_ask_edits_validates_and_pastes(self):
        self.assertEqual(self.ask("x" + ENTER + "\x7f7" + ENTER), 7)
        self.assertEqual(self.ask("\x1b[200~42\n\x1b[201~" + ENTER), 42)
        self.assertEqual(self.ask(ENTER, default="8"), 8)

    def test_arrows_change_a_number_and_control_o_opens_the_link(self):
        def step(text, amount):
            return str(int(text) + amount)

        self.assertEqual(self.ask(UP + UP + DOWN + ENTER, default="8", step=step), 9)
        link = mock.Mock()
        self.assertEqual(self.ask("\x0f5" + ENTER, link=link), 5)
        link.assert_called_once_with()

    def test_r_switches_letter_order(self):
        for key in "rר":
            self.select(key + ENTER)
            self.assertTrue(self.screen.reorder)


class WorkingTests(unittest.TestCase):
    def test_returns_result_hides_output_and_restores_streams(self):
        with mock.patch("sys.stdout", io.StringIO()) as stream:

            def action(update):
                update("3")
                print("log line")
                return 5

            self.assertEqual(Screen(reorder=False).working("עבודה", action), 5)
            self.assertIs(terminal.sys.stdout, stream)
            self.assertNotIn("log line", stream.getvalue())
            self.assertTrue(stream.getvalue().endswith("\x1b[?25h"))
            for error in (ValueError, KeyboardInterrupt):
                with self.assertRaises(error):
                    Screen(reorder=False).working("עבודה", mock.Mock(side_effect=error))
                self.assertIs(terminal.sys.stdout, stream)


class PlainTests(unittest.TestCase):
    def answer(self, *lines):
        self.enterContext(mock.patch("builtins.input", side_effect=lines))
        self.enterContext(mock.patch("sys.stdout", io.StringIO()))
        return PlainScreen(reorder=False)

    def test_numbers_defaults_and_back(self):
        ui = self.answer("9", "2", "", "1 3", "", "0", "x", "4", "0")
        self.assertEqual(ui.select("כותרת", OPTIONS), "b")
        self.assertEqual(ui.select("כותרת", OPTIONS, default="c"), "c")
        self.assertEqual(ui.check("כותרת", OPTIONS, []), ["a", "c"])
        self.assertEqual(ui.check("כותרת", OPTIONS, ["b"]), ["b"])
        with self.assertRaises(Back):
            ui.select("כותרת", OPTIONS)
        self.assertEqual(ui.ask("כותרת", number), 4)
        with self.assertRaises(Back):
            ui.ask("כותרת", number)

    def test_end_of_input_stops(self):
        with self.assertRaises(KeyboardInterrupt):
            self.answer(EOFError).select("כותרת", OPTIONS)


class OrderTests(unittest.TestCase):
    def test_visual_order(self):
        for text, expected in {
            "עיתון": "ןותיע",
            "ynet": "ynet",
            "שעה 07:30": "07:30 העש",
            "בין 1 ל־100": "100־ל 1 ןיב",
            "חזרה Esc   המשך Enter": "הרזח Esc   ךשמה Enter",
            "כתבות (12) היום": "םויה (12) תובתכ",
        }.items():
            with self.subTest(text):
                self.assertEqual(terminal.visual(text), expected)

    def test_known_terminals(self):
        for env, expected in [
            ({"TERM_PROGRAM": "Apple_Terminal"}, False),
            ({"TERM_PROGRAM": "iTerm.app", "TERM_PROGRAM_VERSION": "3.6.11"}, False),
            ({"TERM_PROGRAM": "iTerm.app", "TERM_PROGRAM_VERSION": "3.5.2"}, True),
            ({"TERM_PROGRAM": "vscode"}, True),
            ({"ALACRITTY_WINDOW_ID": "1"}, True),
            ({}, False),
        ]:
            with self.subTest(env):
                self.assertEqual(terminal.needs_visual(env), expected)


if __name__ == "__main__":
    unittest.main()
