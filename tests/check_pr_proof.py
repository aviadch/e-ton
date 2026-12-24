"""Enforce PR verification proof rules (PR description + visual artifact checks).

Usage:
    .venv/bin/python -m tests.check_pr_proof --pr-body-file pr_body.md
    .venv/bin/python -m tests.check_pr_proof --manifest verification-report/manifest.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
PLACEHOLDER_RE = re.compile(
    r"Remove this placeholder comment before submitting", re.IGNORECASE
)
MEDIA_PATTERNS = (
    re.compile(r"!\[[^\]]*\]\([^)\s]+\)"),
    re.compile(r"<img\b[^>]*\bsrc\s*=", re.IGNORECASE),
    re.compile(r"<video\b[^>]*>", re.IGNORECASE),
    re.compile(r"https?://github\.com/user-attachments/assets/[A-Za-z0-9-]+", re.IGNORECASE),
    re.compile(
        r"https?://\S+\.(?:png|jpe?g|gif|webp|mp4|mov|webm)(?:\?\S*)?", re.IGNORECASE
    ),
)
CHECKED_BOX_RE = re.compile(r"^\s*-\s*\[[xX]\]\s+(.+)$", re.MULTILINE)


def extract_verification_section(body: str) -> str | None:
    """Return the markdown text under the 'Verification Proof' heading, if present."""
    lines = body.splitlines()
    start_idx = None
    start_level = None

    for idx, line in enumerate(lines):
        match = HEADING_RE.match(line)
        if not match:
            continue
        level = len(match.group(1))
        title = match.group(2).strip().lower()
        if start_idx is None:
            if "verification proof" in title:
                start_idx = idx + 1
                start_level = level
        elif level <= start_level:
            return "\n".join(lines[start_idx:idx]).strip()

    if start_idx is not None:
        return "\n".join(lines[start_idx:]).strip()
    return None


def validate_pr_body(body: str) -> list[str]:
    """Validate that a PR description satisfies the verification proof rule."""
    errors: list[str] = []
    if not body or not body.strip():
        return [
            "PR description is empty. Add a `## Verification Proof` section with screenshots, GIFs, or confirmed visual suite coverage."
        ]

    section = extract_verification_section(body)
    if section is None:
        return [
            (
                "PR description is missing a `## Verification Proof` section. "
                "Use `.github/pull_request_template.md` and attach screenshots/GIFs or confirm the automated visual verification suite."
            )
        ]

    if PLACEHOLDER_RE.search(section):
        errors.append(
            "Unfilled placeholder comment found in `## Verification Proof`. "
            "Add your screenshots/GIFs (or note how the automated suite verifies your change) and remove the placeholder comment."
        )

    has_media = any(pattern.search(section) for pattern in MEDIA_PATTERNS)
    checked_items = CHECKED_BOX_RE.findall(section)
    has_checked_visual_proof = any(
        any(
            keyword in item.lower()
            for keyword in ("screenshot", "gif", "visual", "verification", "recording")
        )
        for item in checked_items
    )

    if not has_media and not has_checked_visual_proof:
        errors.append(
            "`## Verification Proof` must include visual evidence: embed at least one screenshot/GIF/video "
            "or check off the visual verification checklist items confirming screenshots & GIFs were verified."
        )

    return errors


def validate_manifest(manifest_path: Path, *, require_gif: bool = True) -> list[str]:
    """Validate that visual_verify produced real, non-empty screenshots and GIFs."""
    errors: list[str] = []
    if not manifest_path.is_file():
        return [f"Visual verification manifest not found at {manifest_path}."]

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f"Could not parse {manifest_path}: {exc}"]

    scenarios = manifest.get("scenarios", [])
    if not scenarios:
        return ["Visual verification manifest contains 0 scenarios."]

    base_dir = manifest_path.parent
    screenshot_count = 0
    gif_count = 0

    for sc in scenarios:
        sc_id = sc.get("id", "<unknown>")
        if sc.get("status") != "passed":
            errors.append(
                f"Scenario `{sc_id}` did not pass (status={sc.get('status')!r}, error={sc.get('error')!r})."
            )

        for shot in sc.get("screenshots", []):
            rel = shot.get("file", "")
            path = base_dir / rel
            if not rel or not path.is_file() or path.stat().st_size == 0:
                errors.append(f"Scenario `{sc_id}` missing or empty screenshot: {rel}")
            else:
                header = path.read_bytes()[:8]
                if header != b"\x89PNG\r\n\x1a\n":
                    errors.append(f"Screenshot is not a valid PNG: {rel}")
                else:
                    screenshot_count += 1

        gif = sc.get("gif")
        if gif:
            rel = gif.get("file", "")
            path = base_dir / rel
            if not rel or not path.is_file() or path.stat().st_size == 0:
                errors.append(f"Scenario `{sc_id}` missing or empty GIF: {rel}")
            else:
                header = path.read_bytes()[:6]
                if header not in (b"GIF87a", b"GIF89a"):
                    errors.append(f"Capture is not a valid GIF: {rel}")
                else:
                    gif_count += 1

    if screenshot_count == 0:
        errors.append("Visual verification produced 0 valid PNG screenshots.")
    if require_gif and gif_count == 0:
        errors.append("Visual verification produced 0 valid animated GIFs.")

    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify PR description and generated visual artifacts meet E-Ton proof rules."
    )
    parser.add_argument(
        "--pr-body-file",
        type=Path,
        help="Path to file containing the PR description body.",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        help="Path to verification-report/manifest.json.",
    )
    parser.add_argument(
        "--allow-no-gif",
        action="store_true",
        help="Allow manifest validation without requiring GIF files.",
    )
    args = parser.parse_args(argv)

    if not args.pr_body_file and not args.manifest:
        parser.error("Provide at least one of --pr-body-file or --manifest.")

    all_errors: list[str] = []
    if args.pr_body_file:
        body = (
            args.pr_body_file.read_text(encoding="utf-8")
            if args.pr_body_file.is_file()
            else ""
        )
        all_errors.extend(validate_pr_body(body))

    if args.manifest:
        all_errors.extend(
            validate_manifest(args.manifest, require_gif=not args.allow_no_gif)
        )

    if all_errors:
        print("PR verification proof check FAILED:", file=sys.stderr)
        for err in all_errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print("PR verification proof check PASSED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
