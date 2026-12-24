"""Tests for web app versioning metadata and build outputs."""

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")


class WebVersionTests(unittest.TestCase):
    def test_package_and_lockfile_versions_match(self):
        pkg = json.loads((WEB / "package.json").read_text(encoding="utf-8"))
        lock = json.loads((WEB / "package-lock.json").read_text(encoding="utf-8"))
        version = pkg.get("version")
        self.assertIsInstance(version, str)
        self.assertRegex(version, SEMVER_RE)
        self.assertEqual(lock.get("version"), version)
        self.assertEqual(lock.get("packages", {}).get("", {}).get("version"), version)

    def test_version_helper_resolution_and_overrides(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not available on PATH")

        script = r"""
import assert from "node:assert/strict"
import { readPackageVersion, resolveAppBuildInfo } from "./version.js"

const pkgVersion = readPackageVersion()
assert.match(pkgVersion, /^\d+\.\d+\.\d+/)

const fixedNow = new Date("2026-12-24T10:30:00.000Z")
const base = resolveAppBuildInfo({
  pkgVersion: "1.2.3",
  mode: "production",
  env: {},
  gitCommit: "abcdef1234567890",
  now: fixedNow,
})
assert.deepEqual(base, {
  version: "1.2.3",
  commit: "abcdef1",
  builtAt: "2026-12-24T10:30:00.000Z",
  mode: "production",
})

const overridden = resolveAppBuildInfo({
  pkgVersion: "1.2.3",
  mode: "offline",
  env: {
    ETON_WEB_VERSION: "2.0.0-rc.1",
    COMMIT_REF: "9876543210fedcba",
    ETON_WEB_BUILT_AT: "2026-12-25T08:00:00.000Z",
  },
  gitCommit: "ignored",
  now: fixedNow,
})
assert.deepEqual(overridden, {
  version: "2.0.0-rc.1",
  commit: "9876543",
  builtAt: "2026-12-25T08:00:00.000Z",
  mode: "offline",
})

const noGit = resolveAppBuildInfo({
  pkgVersion: "1.0.0",
  mode: "development",
  env: {},
  gitCommit: null,
  now: fixedNow,
})
assert.equal(noGit.commit, null)
assert.equal(noGit.version, "1.0.0")
console.log("ok")
"""
        proc = subprocess.run(
            [node, "--input-type=module", "-e", script],
            cwd=WEB,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(
            proc.returncode,
            0,
            f"node test failed:\nstdout: {proc.stdout}\nstderr: {proc.stderr}",
        )
        self.assertEqual(proc.stdout.strip(), "ok")

    def test_built_static_and_offline_outputs_embed_version(self):
        version = json.loads((WEB / "package.json").read_text(encoding="utf-8"))[
            "version"
        ]
        dist_html = WEB / "dist/index.html"
        dist_json = WEB / "dist/version.json"
        if dist_html.is_file():
            html = dist_html.read_text(encoding="utf-8")
            self.assertIn(f'<meta name="eton-version" content="{version}"', html)
            self.assertTrue(dist_json.is_file(), "web/dist/version.json should exist")
            payload = json.loads(dist_json.read_text(encoding="utf-8"))
            self.assertEqual(payload["version"], version)
            self.assertEqual(payload["mode"], "production")
            self.assertTrue(payload.get("builtAt"))

        offline_html = ROOT / "dist/onboarding/index.html"
        if offline_html.is_file():
            html = offline_html.read_text(encoding="utf-8")
            self.assertIn(f'<meta name="eton-version" content="{version}"', html)


if __name__ == "__main__":
    unittest.main()
