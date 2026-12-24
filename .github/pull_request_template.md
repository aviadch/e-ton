## Summary

<!-- Describe what changed and why. -->

## Verification Proof

> **Required:** Every PR must include visual proof (screenshots, GIFs, or recordings) showing that the change works.

### Visual Evidence (Screenshots / GIFs)

<!-- Paste `verification-report/summary.md` (generated with `--publish-assets`) or drag-and-drop screenshots/GIFs here. Remove this placeholder comment before submitting. -->

- [ ] Ran `.venv/bin/python -m tests.visual_verify` and `.venv/bin/python -m tests.check_pr_proof --manifest verification-report/manifest.json`
- [ ] Visually inspected screenshots & GIFs for RTL, typography, and layout regressions
- [ ] Added or updated a scenario in `tests/visual_verify.py` (required for new/changed UI, EPUB, or Chrome extension flows)
- [ ] Attached extra screenshots / GIFs / terminal captures above for any changes outside the browser suite (e.g. macOS app, CLI)

### Commands Verified Locally

```sh
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m tests.visual_verify
.venv/bin/python -m tests.check_pr_proof --manifest verification-report/manifest.json
```
