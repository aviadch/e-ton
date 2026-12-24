# E-Ton Repository Rules

## Mandatory Pull Request Workflow (Every Change Requires a PR)

Every code, configuration, or documentation change in this repository **must** be delivered through a Pull Request targeting `main` — never commit or push changes directly to `main`.

1. **Branch first:** Create a dedicated branch from an up-to-date `main` (e.g., `feat/<short-name>`, `fix/<short-name>`, `chore/<short-name>`) before committing changes.
2. **Verify locally before opening the PR:** Run unit tests (`.venv/bin/python -m unittest discover -s tests -v`), the visual verification suite (`.venv/bin/python -m tests.visual_verify`), and the proof validator (`.venv/bin/python -m tests.check_pr_proof --manifest verification-report/manifest.json`).
3. **Open a PR for every change:** Push the branch and open a Pull Request against `main` with a completed `## Verification Proof` section containing screenshots and/or animated GIFs.

## Mandatory PR Verification Proof (Screenshots, GIFs, & Visual Evidence)

Every pull request in this repository **must** include concrete visual verification proof demonstrating that the changes actually work — unit tests alone are not sufficient.

### Required for every PR

1. **Run the visual verification suite (screenshots + GIFs):**
   - Run locally before opening or updating a PR:
     ```sh
     npm --prefix web run build && npm --prefix web run offline
     .venv/bin/python -m tests.visual_verify
     .venv/bin/python -m tests.check_pr_proof --manifest verification-report/manifest.json
     ```
   - Inspect `verification-report/index.html` and the generated screenshots/GIFs to visually confirm there are no layout, RTL, typography, or behavioral regressions.
   - Pass `--publish-assets` to `tests.visual_verify` to publish commit-scoped screenshots/GIFs to the orphan `pr-verification-assets` branch and generate `verification-report/summary.md` with ready-to-embed GitHub image/GIF URLs for the PR description (or upload screenshots/GIFs directly in the GitHub PR UI).

2. **Expand verification coverage for new behavior:**
   - Whenever a PR adds a new UI flow, onboarding step, EPUB layout change, Chrome extension behavior, or user-visible feature, **add or update a scenario in `tests/visual_verify.py`** so the new behavior is captured in the screenshots and GIFs.
   - For changes outside the browser suite (e.g. macOS Cocoa dialogs, CLI interactive output, delivery/scheduling flows), attach manual screenshots, screen recordings/GIFs, or terminal output captures directly in the PR description.

3. **PR description must contain a `## Verification Proof` section:**
   - Fill out the `## Verification Proof` section from `.github/pull_request_template.md` before requesting review or merging.
   - Include embedded screenshots/GIFs, remove all template placeholder comments, and optionally validate your PR body with `.venv/bin/python -m tests.check_pr_proof --pr-body-file <file>`.
