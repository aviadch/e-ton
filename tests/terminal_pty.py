"""Run a command in a real pseudo-terminal and read back the cells it draws.

Needs `pyte`, like the other optional verification tools.
"""

import fcntl
import os
import pty
import re
import select
import signal
import struct
import termios
import time

import pyte

KEYS = {
    "up": "\x1b[A",
    "down": "\x1b[B",
    "enter": "\r",
    "esc": "\x1b",
    "space": " ",
    "ctrl-c": "\x03",
}


class Terminal:
    def __init__(self, argv, env, *, cwd=None, columns=80, rows=30):
        self.screen = pyte.Screen(columns, rows)
        self.screen.write_process_input = lambda data: os.write(self.fd, data.encode())
        self.stream = pyte.ByteStream(self.screen)
        self.raw = b""
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            if cwd:
                os.chdir(cwd)
            # Start with the right size: the program may draw before the parent runs.
            fcntl.ioctl(1, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))
            os.execvpe(argv[0], argv, env)

    def read(self, quiet=0.15):
        """Feed output to the screen until nothing arrives for a moment."""
        while select.select([self.fd], [], [], quiet)[0]:
            try:
                data = os.read(self.fd, 65536)
            except OSError:
                return False
            if not data:
                return False
            self.raw += data
            self.stream.feed(data)
        return True

    def text(self):
        return "\n".join(line.rstrip() for line in self.screen.display)

    def wait(self, text, timeout=20):
        deadline = time.monotonic() + timeout
        while text not in self.text():
            alive = self.read(0.05)
            if text in self.text():
                break
            if not alive or time.monotonic() > deadline:
                raise AssertionError(f"Never saw {text!r}. Screen:\n{self.text()}")
        self.read(0.05)

    def press(self, *keys):
        for key in keys:
            os.write(self.fd, KEYS.get(key, key).encode())
            self.read(0.12)

    def close(self):
        """Return the exit status, ending the program if it still runs."""
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            self.read(0.02)
            pid, status = os.waitpid(self.pid, os.WNOHANG)
            if pid:
                os.close(self.fd)
                return os.waitstatus_to_exitcode(status)
        os.kill(self.pid, signal.SIGKILL)
        os.waitpid(self.pid, 0)
        os.close(self.fd)
        return None

    def plain_output(self):
        """Everything ever printed, without control sequences."""
        return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", self.raw.decode("utf-8", "replace"))
