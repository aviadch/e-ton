"""Exercise web/public/install.sh with a tiny signed app and no network."""

import os
import plistlib
import pty
import select
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "web" / "public" / "install.sh"


def apple_silicon():
    if sys.platform != "darwin":
        return False
    probe = subprocess.run(
        ["sysctl", "-n", "hw.optional.arm64"], capture_output=True, text=True
    )
    return probe.stdout.strip() == "1"


@unittest.skipUnless(apple_silicon(), "installer targets Apple Silicon Macs")
class InstallTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # hdiutil takes seconds per image, so build each one once, side by side.
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.images = Path(tmp.name)
        with ThreadPoolExecutor() as pool:
            list(pool.map(cls.build_dmg, ("one", "two", "tampered")))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.folder = self.tmp / "My Applications"
        self.app = self.folder / "E-Ton.app"
        self.dmg = self.tmp / "source.dmg"
        self.opened = self.tmp / "opened"
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.stub("curl", f'while [ "$1" != -o ]; do shift; done; cp "{self.dmg}" "$2"')
        self.stub("open", f'printf %s "$1" > "{self.opened}"')

    def stub(self, name, body):
        path = self.bin / name
        path.write_text(f"#!/bin/bash\n{body}\n")
        path.chmod(0o755)

    @classmethod
    def build_dmg(cls, version):
        stage = cls.images / version
        contents = stage / "E-Ton.app" / "Contents"
        (contents / "MacOS").mkdir(parents=True)
        (contents / "Resources").mkdir()
        # A script reports how the installer starts the app from a terminal.
        program = contents / "MacOS" / "E-Ton"
        program.write_text('#!/bin/bash\n[ -t 0 ] && printf "started %s" "$*"\n')
        program.chmod(0o755)
        (contents / "Resources" / "version").write_text(version)
        with (contents / "Info.plist").open("wb") as stream:
            plistlib.dump(
                {"CFBundleExecutable": "E-Ton", "CFBundleIdentifier": "org.eton.test"},
                stream,
            )
        subprocess.run(
            ["codesign", "--force", "--sign", "-", stage / "E-Ton.app"],
            check=True,
            capture_output=True,
        )
        if version == "tampered":
            (contents / "Resources" / "version").write_text("changed")
        subprocess.run(
            ["hdiutil", "create", "-quiet", "-srcfolder", stage, f"{stage}.dmg"],
            check=True,
        )

    def serve(self, version):
        shutil.copy(self.images / f"{version}.dmg", self.dmg)

    def env(self):
        path = f"{self.bin}:{os.environ['PATH']}"
        return {**os.environ, "HOME": str(self.home), "PATH": path}

    def install(self):
        # Pipe the script in, exactly as the published command does.
        return subprocess.run(
            ["/bin/bash", "-s", "--", str(self.folder)],
            input=SCRIPT.read_text(encoding="utf-8"),
            env=self.env(),
            capture_output=True,
            text=True,
        )

    def version(self):
        return (self.app / "Contents" / "Resources" / "version").read_text()

    def assert_clean(self):
        self.assertEqual([p.name for p in self.folder.iterdir()], ["E-Ton.app"])

    def test_installs_opens_and_upgrades(self):
        for version in ("one", "two"):
            self.serve(version)
            result = self.install()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(self.version(), version)
            self.assertEqual(self.opened.read_text(), str(self.app))
            self.assert_clean()
        attributes = subprocess.run(
            ["xattr", "-r", self.app], capture_output=True, text=True, check=True
        )
        self.assertNotIn("com.apple.quarantine", attributes.stdout)

    def test_mentions_the_settings_file_only_before_setup(self):
        self.serve("one")
        fresh = self.install()
        self.assertIn("E-Ton.settings.json", fresh.stdout)
        self.assertIn("https://e-ton.netlify.app/settings", fresh.stdout)
        profile = self.home / ".e-ton" / "profile.json"
        profile.parent.mkdir()
        profile.write_text("{}")
        update = self.install()
        self.assertEqual(update.returncode, 0, update.stderr)
        self.assertNotIn("E-Ton.settings.json", update.stdout)

    def test_new_readers_continue_in_the_terminal(self):
        self.serve("one")

        def run():
            # The script arrives on standard input while the output is a terminal.
            terminal, output = pty.openpty()
            with ThreadPoolExecutor() as pool, SCRIPT.open() as script:
                result = pool.submit(
                    subprocess.run,
                    ["/bin/bash", "-s", "--", str(self.folder)],
                    stdin=script,
                    stdout=output,
                    stderr=output,
                    env=self.env(),
                    timeout=30,
                )
                printed = b""
                while not result.done() or select.select([terminal], [], [], 0)[0]:
                    if select.select([terminal], [], [], 0.05)[0]:
                        printed += os.read(terminal, 4096)
            os.close(output)
            os.close(terminal)
            self.assertEqual(result.result().returncode, 0, printed.decode())
            return printed.decode()

        self.assertIn("started setup", run())
        self.assertFalse(self.opened.exists())
        self.assert_clean()
        profile = self.home / ".e-ton" / "profile.json"
        profile.parent.mkdir()
        profile.write_text("{}")
        self.assertNotIn("started", run())
        self.assertEqual(self.opened.read_text(), str(self.app))

    def test_failures_keep_the_installed_version(self):
        self.serve("one")
        self.assertEqual(self.install().returncode, 0)
        self.opened.unlink()

        def tampered():
            self.serve("tampered")

        def corrupt():
            self.dmg.write_bytes(b"not a disk image")

        def offline():
            self.stub("curl", "exit 6")

        for break_it in (tampered, corrupt, offline):
            with self.subTest(break_it.__name__):
                break_it()
                self.assertNotEqual(self.install().returncode, 0)
                self.assertEqual(self.version(), "one")
                self.assertFalse(self.opened.exists())
                self.assert_clean()

    def test_failed_swap_restores_the_previous_version(self):
        self.serve("one")
        self.assertEqual(self.install().returncode, 0)
        self.serve("two")
        self.stub("mv", 'case "$1" in */new.app) exit 1;; esac; exec /bin/mv "$@"')
        self.assertNotEqual(self.install().returncode, 0)
        self.assertEqual(self.version(), "one")
        self.assert_clean()

    def test_refuses_to_replace_a_running_app(self):
        self.serve("one")
        self.assertEqual(self.install().returncode, 0)
        self.stub("pgrep", "exit 0")
        self.serve("two")
        self.assertNotEqual(self.install().returncode, 0)
        self.assertEqual(self.version(), "one")


if __name__ == "__main__":
    unittest.main()
