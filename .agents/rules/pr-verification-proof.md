---
description: Enforce PR-per-change workflow and visual verification proof (screenshots, GIFs, and automated suite coverage) on every pull request.
---

# PR Workflow & Visual Verification Proof Rule

Every change MUST go through a Pull Request targeting `main` — never commit or push directly to `main` — and every PR MUST provide visual verification proof (screenshots, animated GIFs, or screen recordings) proving that the change works as intended.

1. **Always open a PR for every change.** Create a dedicated branch (`feat/...`, `fix/...`, `chore/...`) from `main`, push the branch, and open a Pull Request targeting `main` instead of committing or pushing directly to `main`.
2. **Never open or finalize a PR without visual proof.** Before creating or updating a PR, run `.venv/bin/python -m tests.visual_verify` (after rebuilding `web` when web files change), validate the artifacts with `.venv/bin/python -m tests.check_pr_proof --manifest verification-report/manifest.json`, and inspect the generated screenshots/GIFs in `verification-report/`.
3. **Cover new features in `tests/visual_verify.py`.** If the PR introduces or modifies user-facing UI, EPUB rendering, or Chrome extension flows, add or update assertions, screenshots, and GIF walkthroughs in `tests/visual_verify.py` so the change is visually verified.
4. **Include `## Verification Proof` in the PR body.** Embed screenshots/GIFs of the changed behavior (use `--publish-assets` to generate GitHub-hosted Markdown URLs on the `pr-verification-assets` orphan branch, or upload them directly in GitHub), and validate the PR body with `tests.check_pr_proof`.
