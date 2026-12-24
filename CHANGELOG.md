# Changelog

## 1.0.0 - 2026-12-24

Initial public release.

- Storyboard-driven assembly (CSV/JSON, English or Chinese headers)
- Precise per-shot trimming, xfade transitions, hard-cut stream copy
- Subtitles: SRT burn-in / soft track / auto-generated from storyboard
- BGM + ambience + timed SFX mixing, loudnorm, beat ducking
- Four-gate QC report (media, timeline, technical, human-review gate)
- Resumable renders; single-shot replace with storyboard backup
- Tkinter GUI, CLI with `--json` summaries, watch-folder job runner
- NVENC auto-detection with libx264 fallback; zero third-party deps
