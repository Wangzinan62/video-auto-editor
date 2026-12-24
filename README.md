# Video Auto Editor

Storyboard-driven automated video editing: give it a shot list (CSV/JSON)
and a folder of clips, and it assembles a finished vertical video —
trimming, transitions, subtitles, BGM/SFX mixing, loudness normalization,
beat ducking, and a four-gate QC report — unattended and resumable.

Pure Python standard library (zero third-party dependencies) + FFmpeg.
Windows / Linux / macOS. NVENC is used automatically when available,
with libx264 fallback. Defaults: 9:16, 720x1280, 60fps — everything is
configurable per project in `project.json`.

Source media is treated as read-only: originals are never overwritten or
deleted. Runs are resumable — unchanged shots are skipped, so replacing
one shot only re-renders that shot. The storyboard is the source of
truth: script, dialogue, and shot order are never modified by the tool.

<!-- Screenshot placeholder: docs/screenshot.png (GUI) -->
<!-- Demo placeholder: docs/demo.gif -->

## Features

1. Storyboard input: CSV (English or Chinese headers) or JSON
2. Automatic ordering by shot number, precise in/out trimming, assembly
3. Missing / duplicate / corrupt / numbering-gap detection (gate 1)
4. Unified resolution, frame rate, codec (scale+pad, never stretched;
   yuv420p, AAC 48kHz)
5. Per-shot timing in seconds or `00:01.500` notation
6. Subtitles: SRT import; burn-in, soft track (mov_text), or none;
   auto-generated from storyboard `subtitle_text` when no SRT is given
7. BGM (looped), ambience, and timed sound-effect mixing
8. Loudness normalization (loudnorm, default -16 LUFS / TP -1.5) + limiter
9. Beat ducking: BGM dips at `beat_points`; optional cut-to-beat snapping
   (off by default); QC reports cut-vs-beat offsets
10. Transitions: hard cut (stream copy, very fast) or FFmpeg xfade
    (fade, fadeblack, slide, wipe, …)
11. Replace a single shot and re-assemble; storyboard auto-backed-up
12. Outputs: final video + edit log (md/json) + QC report (md/json)

### Four QC gates

1. Media integrity — measured
2. Order / duration / subtitle / audio timeline — measured
3. Technical quality (blackdetect, silencedetect, volumedetect,
   freezedetect, ffprobe) — measured
4. Content review (character consistency, story, lip-sync) — **always
   "pending human review"**; the tool supplies a contact sheet and
   numbers, and never claims this gate passed automatically.

Also included: a Tkinter GUI (project/shot list, check/render/QC/replace/
export, progress + log), and a `watch` mode that executes
`*.task.json` job files dropped into a folder, for scheduler or
pipeline integration. `--json` emits a machine-readable summary;
exit code 0 = success, 1 = gate failure.

## Install

1. Python 3.10+ — https://www.python.org/downloads/
   (on Windows, tick "Add to PATH")
2. FFmpeg — Windows: `winget install Gyan.FFmpeg`, or download from
   https://www.gyan.dev/ffmpeg/builds/ and add `bin` to PATH.
   Linux: `sudo apt install ffmpeg`. macOS: `brew install ffmpeg`.
3. Clone or unzip this repo anywhere. No `pip install` needed.

## Usage

GUI: double-click `start-gui.bat` (Windows) or run `./start.sh`.

CLI:

```bash
python vae.py init    ./my-project --name my-project
python vae.py check   ./my-project     # gates 1+2
python vae.py render  ./my-project     # assemble (resumable)
python vae.py qc      ./my-project     # four-gate QC
python vae.py replace ./my-project 03 assets/03-v2.mp4
python vae.py export  ./my-project --dest ./exports
python vae.py watch   ./inbox          # run *.task.json jobs automatically
```

On Windows, `vae.bat` wraps the same commands.

## Project format

```
<project>/project.json    resolution / fps / subtitles / music / beats
<project>/storyboard.csv  shot list (id / order / file / in / out / …)
<project>/subtitles.srt   optional
<project>/assets/         clips, BGM, ambience, SFX
<project>/output/         final video + edit log + QC report (generated)
<project>/logs/           per-run logs
<project>/_vae_work/      intermediates + resume state (do not edit)
```

Templates live in `templates/`; the full handoff standard is in
[`docs/project-format.md`](docs/project-format.md). A minimal example
project (bring your own clips) is in `examples/test-project/`.

## Tests

```bash
python -m unittest discover -s tests -v
```

## Known limitations

- Gate 4 content judgement is never automated (see above); frozen-frame
  detection can false-positive on intentionally static shots.
- loudnorm is single-pass: close to target, not broadcast-exact.
- Beat ducking is a fixed 0.35s dip, not sidechain compression.
- Subtitle burn-in depends on system fonts (set `subtitle_font` in
  project.json, e.g. "Microsoft YaHei" on Windows).

## License

MIT — see [LICENSE](LICENSE). 中文说明：[README.zh-CN.md](README.zh-CN.md)
