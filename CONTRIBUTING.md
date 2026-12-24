# Contributing

Thanks for your interest! This project is intentionally small:
pure Python standard library + FFmpeg, no third-party dependencies.
Please keep it that way.

## Getting started

1. Install Python 3.10+ and FFmpeg (see README).
2. Run the tests: `python -m unittest discover -s tests -v`
3. Try the CLI on `examples/test-project/` with your own clips in
   `assets/01.mp4` … `03.mp4`.

## Guidelines

- Keep the storyboard as the source of truth: never silently change
  shot order, durations, or dialogue.
- Source media is read-only; never overwrite or delete user files.
- QC gate 4 (content review) must stay "pending human review" —
  do not add code that claims it passed automatically.
- Add or update a test in `tests/` for behavior changes.
- Small, focused pull requests with a clear description are easiest
  to review. Bug reports should include the run log from `logs/`
  (please remove any private paths or media first).
