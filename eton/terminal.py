"""Hebrew prompts for the terminal: menus, checklists, text fields and a spinner.

Terminals disagree about Hebrew. Terminal.app, iTerm2 and most Linux terminals reorder
each line themselves, always from a left-to-right base. Others print letters in the order
they arrive. Every line here is laid out for the first group, and reordered before
printing for the second, so both show the same picture. For that to work a string must
read the same from either base direction: no Latin words inside a Hebrew sentence and no
punctuation at its end.
"""

import getpass
import os
import re
import shutil
import sys
import textwrap
import threading
from contextlib import contextmanager, nullcontext
from typing import NamedTuple

from prompt_toolkit import Application, print_formatted_text
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.formatted_text import FormattedText
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.keys import Keys
from prompt_toolkit.layout import HSplit, Layout, Window
from prompt_toolkit.layout.controls import BufferControl, FormattedTextControl
from prompt_toolkit.layout.processors import PasswordProcessor
from prompt_toolkit.output import ColorDepth
from prompt_toolkit.styles import Style
from prompt_toolkit.utils import get_cwidth

WIDTH = 62
SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
# Named colors follow the reader's own light or dark terminal theme.
STYLE = Style.from_dict(
    {
        "brand": "ansigreen bold",
        "title": "bold",
        "hint": "ansibrightblack",
        "active": "ansigreen bold",
        "done": "ansigreen",
        "error": "ansired",
        "link": "ansicyan underline",
    }
)
HEBREW_RUN = re.compile(r"[\u0590-\u05ff](?:[^A-Za-z]*[\u0590-\u05ff\d])?")
NUMBER = re.compile(r"\d(?:[\d.:,/]*\d)?")
MIRROR = str.maketrans("()[]<>", ")(][><")


class Back(Exception):
    """The reader asked for the previous question."""


class Option(NamedTuple):
    value: object
    label: str
    note: str = ""


def visual(text):
    """Order Hebrew for a terminal that prints cells exactly as they arrive."""

    def reverse(match):
        flipped = match[0][::-1].translate(MIRROR)
        return NUMBER.sub(lambda number: number[0][::-1], flipped)

    return HEBREW_RUN.sub(reverse, text)


def needs_visual(env=os.environ):
    """True for terminals known to print Hebrew without reordering it."""
    program = env.get("TERM_PROGRAM", "")
    if program == "iTerm.app":
        version = re.match(r"(\d+)\.(\d+)", env.get("TERM_PROGRAM_VERSION", ""))
        return bool(version) and tuple(map(int, version.groups())) < (3, 6)
    return program in ("vscode", "ghostty", "WezTerm", "WarpTerminal", "Hyper") or any(
        key in env for key in ("ALACRITTY_WINDOW_ID", "WT_SESSION")
    )


def interactive():
    return sys.stdin.isatty() and sys.stdout.isatty()


@contextmanager
def quiet_input():
    """Hide typing between questions and discard whatever is left unread at the end."""
    try:
        import termios
    except ImportError:  # Windows
        termios = None
    if termios is None or not sys.stdin.isatty():
        yield
        return
    saved = termios.tcgetattr(sys.stdin)
    silent = list(saved)
    silent[3] &= ~termios.ECHO
    termios.tcsetattr(sys.stdin, termios.TCSANOW, silent)
    try:
        yield
    finally:
        termios.tcsetattr(sys.stdin, termios.TCSAFLUSH, saved)


class Screen:
    """Draws one question at a time and erases it once answered."""

    def __init__(self, *, input=None, output=None, reorder=None):
        self.input, self.output = input, output
        self.reorder = needs_visual() if reorder is None else reorder
        self.progress = None  # (current section, section names)

    def session(self):
        """Wrap a series of questions, so fast typing between two of them is not echoed."""
        return quiet_input()

    def show(self, text):
        return visual(text) if self.reorder else text

    def width(self):
        return max(20, min(WIDTH, shutil.get_terminal_size().columns - 2))

    def row(self, style, text, mark="", mark_style=""):
        """One right-aligned line. The mark sits at its right edge."""
        tail = f" {mark}" if mark else ""
        pad = self.width() - get_cwidth(text) - get_cwidth(tail)
        return [
            ("", " " * max(1, pad + 1)),
            (style, self.show(text)),
            (mark_style, f"{tail}\n"),
        ]

    def paragraph(self, style, text, indent=""):
        lines = textwrap.wrap(text, self.width() - 4) or [""]
        return [part for line in lines for part in self.row(style, line, indent, style)]

    def header(self, title, hint):
        out = [("", "\n"), *self.row("class:brand", "עיתון", "E-Ton", "class:brand")]
        if self.progress:
            now, names = self.progress
            out += self.row("class:hint", f"שלב {now + 1} מתוך {len(names)}, {names[now]}")
            line = [("", " " * (self.width() + 1 - 4 * len(names)))]
            for i in reversed(range(len(names))):
                line.append(("class:done" if i <= now else "class:hint", " ━━━"))
            out += [*line, ("", "\n")]
        out += [("", "\n"), *self.row("class:title", title)]
        for item in hint:
            style, text = item if isinstance(item, tuple) else ("hint", item)
            # Links stay on one line so the terminal can recognise them.
            if text.startswith("https://"):
                out += self.row("class:link", text)
            else:
                out += self.paragraph(f"class:{style}" if style else "", text)
        return [*out, ("", "\n")]

    def footer(self, *keys, error=""):
        out = [("", "\n")]
        if error:
            out += self.paragraph("class:error", error, "✕")
        # First key on the right. Latin key names keep each Hebrew label separate.
        text = "   ".join(f"{label} {key}" for key, label in reversed(keys))
        return [*out, *self.row("class:hint", text)]

    def run(self, body, keys, *, back, focus=None):
        keys.add("c-c")(lambda event: event.app.exit(exception=KeyboardInterrupt))
        keys.add("c-d")(lambda event: event.app.exit(exception=KeyboardInterrupt))
        if back:
            keys.add("escape", eager=True)(lambda event: event.app.exit(exception=Back))
        app = Application(
            layout=Layout(HSplit(body), focused_element=focus),
            key_bindings=keys,
            style=STYLE,
            input=self.input,
            output=self.output,
            erase_when_done=True,
        )
        app.ttimeoutlen = 0.05
        return app.run()

    def _menu(self, title, options, checked, *, hint, default, back, required=""):
        values = [option.value for option in options]
        cursor = values.index(default) if default in values else 0
        error = ""
        many = checked is not None
        keys = KeyBindings()

        def draw():
            out = self.header(title, hint)
            for i, option in enumerate(options):
                here = i == cursor
                mark = ("◉" if option.value in checked else "○") if many else ""
                mark += (" " if many else "") + ("‹" if here else " ")
                if here:  # Keeps the choice in view when the window is short.
                    out.append(("[SetCursorPosition]", ""))
                out += self.row("class:active" if here else "", option.label, mark, "class:done")
            if options[cursor].note:
                out += [("", "\n"), *self.paragraph("class:hint", options[cursor].note)]
            hints = [("↑↓", "מעבר")]
            if many:
                hints += [("Space", "סימון"), ("A", "הכול")]
            hints.append(("Enter", "המשך" if many else "בחירה"))
            hints.append(("Esc", "חזרה") if back else ("Ctrl+C", "יציאה"))
            out += self.footer(*hints, error=error)
            if not self.progress:
                out += self.row("class:hint", "Hebrew looks reversed? Press R")
            return out

        def move(step):
            def handler(_event):
                nonlocal cursor
                cursor = (cursor + step) % len(options)

            return handler

        for key, step in (("up", -1), ("k", -1), ("down", 1), ("j", 1), ("tab", 1), ("s-tab", -1)):
            keys.add(key)(move(step))

        # The same physical keys on a Hebrew keyboard layout count too.
        @keys.add("r")
        @keys.add("ר")
        def _(_event):
            self.reorder = not self.reorder

        if many:

            @keys.add("space")
            def _(_event):
                nonlocal error
                checked.symmetric_difference_update([values[cursor]])
                error = ""

            @keys.add("a")
            @keys.add("ש")
            def _(_event):
                nonlocal error
                everything = len(checked) == len(values)
                checked.clear()
                checked.update(() if everything else values)
                error = ""

        @keys.add("enter")
        def _(event):
            nonlocal error
            if many and required and not checked:
                error = required
            else:
                event.app.exit(
                    [v for v in values if v in checked] if many else values[cursor]
                )

        control = FormattedTextControl(draw, focusable=True, show_cursor=False)
        return self.run([Window(control, dont_extend_height=True)], keys, back=back)

    def select(self, title, options, *, hint=(), default=None, back=True):
        return self._menu(title, options, None, hint=hint, default=default, back=back)

    def check(self, title, options, selected, *, hint=(), required=""):
        """Return the chosen values in display order. `required` explains an empty list."""
        return self._menu(
            title, options, set(selected), hint=hint, default=None, back=True, required=required
        )

    def ask(self, title, validate, *, hint=(), default="", secret=False, link=None, step=None):
        """Read one line. `validate` returns the value or raises ValueError in Hebrew.

        `link` is a callable for Ctrl+O. `step` lets the arrow keys change a number.
        """
        error = ""
        keys = KeyBindings()

        def changed(_buffer):
            nonlocal error
            error = ""

        buffer = Buffer(multiline=False, on_text_changed=changed)
        buffer.insert_text(default)

        @keys.add("enter")
        def _(event):
            nonlocal error
            try:
                event.app.exit(validate(buffer.text.strip()))
            except ValueError as exc:
                error = str(exc)

        @keys.add(Keys.BracketedPaste)
        def _(event):
            # Codes and paths often arrive with a trailing newline.
            buffer.insert_text(" ".join(event.data.split("\n")).strip())

        if link:
            keys.add("c-o")(lambda _event: link())
        if step:

            def nudge(amount):
                def handler(_event):
                    buffer.text = step(buffer.text, amount)
                    buffer.cursor_position = len(buffer.text)

                return handler

            keys.add("up")(nudge(1))
            keys.add("down")(nudge(-1))

        def foot():
            hints = [("Enter", "המשך"), ("Esc", "חזרה")]
            if link:
                hints.append(("Ctrl+O", "פתיחה בדפדפן"))
            if step:
                hints.insert(0, ("↑↓", "שינוי"))
            line = [("class:hint", " " + "─" * self.width() + "\n")]
            return line + self.footer(*hints, error=error)

        field = Window(
            BufferControl(buffer, input_processors=[PasswordProcessor("•")] if secret else []),
            height=1,
            get_line_prefix=lambda *_: [("class:active", " › ")],
        )
        body = [
            Window(
                FormattedTextControl(lambda: self.header(title, hint)[:-1]),
                dont_extend_height=True,
            ),
            field,
            Window(FormattedTextControl(foot), dont_extend_height=True),
        ]
        return self.run(body, keys, back=True, focus=field)

    def say(self, *lines):
        """Print lines that stay on screen: (style, text) or (style, text, mark)."""
        out = []
        for style, text, *mark in lines:
            style = f"class:{style}" if style else ""
            out += self.row(style, text, *mark, *([style] if mark else []))
        print_formatted_text(FormattedText(out), style=STYLE, end="", output=self.output)

    def working(self, title, action):
        """Run `action(update)` here, so Ctrl+C reaches it, while a thread animates.

        The work's own output is dropped: it is English and meant for logs.
        """
        stream, real_error = sys.stdout, sys.stderr
        status, stop = "", threading.Event()
        depth = ColorDepth.from_env()
        green, plain = ("", "") if depth == ColorDepth.DEPTH_1_BIT else ("\x1b[32m", "\x1b[0m")

        def update(text):
            nonlocal status
            status = text

        def animate():
            tick = 0
            while not stop.is_set():
                text = f"{title}  {status}".rstrip()
                pad = " " * max(1, self.width() - 1 - get_cwidth(text))
                frame = SPINNER[tick % len(SPINNER)]
                stream.write(f"\r\x1b[2K{pad}{self.show(text)} {green}{frame}{plain}")
                stream.flush()
                tick += 1
                stop.wait(0.08)

        stream.write("\x1b[?25l")
        thread = threading.Thread(target=animate, daemon=True)
        # Leaving quiet_input drops a stray Enter, which could answer the next question.
        with quiet_input(), open(os.devnull, "w", encoding="utf-8") as null:
            sys.stdout = sys.stderr = null
            thread.start()
            try:
                return action(update)
            finally:
                stop.set()
                thread.join()
                sys.stdout, sys.stderr = stream, real_error
                stream.write("\r\x1b[2K\x1b[?25h")
                stream.flush()


class PlainScreen(Screen):
    """Numbered questions without cursor movement, for screen readers and basic terminals."""

    def session(self):
        return nullcontext()  # Answers are typed on ordinary, visible lines.

    def write(self, text=""):
        print(self.show(text))

    def _read(self, secret=False):
        try:
            return (getpass.getpass if secret else input)("> ").strip()
        except EOFError:
            raise KeyboardInterrupt from None

    def _title(self, title, hint):
        self.write()
        if self.progress:
            now, names = self.progress
            self.write(f"שלב {now + 1} מתוך {len(names)}, {names[now]}")
        for item in (title, *hint):
            self.write(item[1] if isinstance(item, tuple) else item)

    def _menu(self, title, options, checked, *, hint, default, back, required=""):
        self._title(title, hint)
        values = [option.value for option in options]
        many = checked is not None
        start = values.index(default) if default in values else 0
        for i, option in enumerate(options, 1):
            on = option.value in checked if many else i == start + 1
            self.write(f"{'*' if on else ' '} {i}. {option.label}")
            if option.note:
                self.write(f"      {option.note}")
        self.write("מספרים מופרדים ברווח" if many else "מספר הבחירה")
        self.write("Enter = *" + ("   0 = חזרה" if back else ""))
        while True:
            answer = self._read()
            if answer == "0" and back:
                raise Back
            if not answer and not many:
                return values[start]
            picks = answer.replace(",", " ").split()
            if all(p.isdecimal() and 1 <= int(p) <= len(values) for p in picks):
                if many:
                    chosen = {values[int(p) - 1] for p in picks} if picks else checked
                    if chosen or not required:
                        return [v for v in values if v in chosen]
                elif len(picks) == 1:
                    return values[int(picks[0]) - 1]
            self.write(required if many and required and not picks else "יש להקליד מספר מהרשימה")

    def ask(self, title, validate, *, hint=(), default="", secret=False, link=None, step=None):
        self._title(title, hint)
        self.write("0 = חזרה" + (f"   Enter = {default}" if default else ""))
        while True:
            answer = self._read(secret)
            if answer == "0":
                raise Back
            try:
                return validate(answer or default)
            except ValueError as exc:
                self.write(str(exc))

    def say(self, *lines):
        for _style, text, *mark in lines:
            self.write(" ".join([*mark, text]))

    def working(self, title, action):
        self.write(title)
        stream, real_error = sys.stdout, sys.stderr
        with quiet_input(), open(os.devnull, "w", encoding="utf-8") as null:
            sys.stdout = sys.stderr = null
            try:
                return action(lambda _text: None)
            finally:
                sys.stdout, sys.stderr = stream, real_error


def open_screen(plain=False):
    return PlainScreen() if plain or os.environ.get("TERM", "dumb") == "dumb" else Screen()
