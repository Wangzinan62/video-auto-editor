# Project Format / Handoff Standard

This document defines the standard project layout so that any person or
automation tool (a script, a scheduler, or an AI assistant) can produce a
project that Video Auto Editor can render without further interpretation.

## 1. Project layout

```
<project>/
├── project.json       Settings: resolution / fps / subtitles / music / beats
├── storyboard.csv     Shot list (or storyboard.json; pick one)
├── subtitles.srt      Optional; or fill subtitle_text in the storyboard
├── assets/            Shot clips, BGM, ambience, sound effects
│   ├── 01.mp4  02.mp4 …
│   ├── bgm.mp3
│   └── sfx-ding.wav
├── output/            Generated: final video, edit log, QC report
├── logs/              One log per run: run-YYYYMMDD-HHMMSS.log
└── _vae_work/         Intermediate files and resume state (do not edit)
```

## 2. Naming

- Shot clips: `assets/<shot_id>.mp4`, two digits or more (`01`, `02`, …),
  matching `shot_id` in the storyboard.
- Re-takes: `assets/03-v2.mp4`; note the version in the storyboard `notes`
  column and swap it in with
  `python vae.py replace <project> 03 assets/03-v2.mp4`
  (the old storyboard is backed up automatically).
- Final video: `output/output.mp4` (change `output_name` in project.json).
- Source media is read-only: the tool never overwrites, deletes, or renames
  your original clips.

## 3. Storyboard format (CSV or JSON, same fields)

| Field | Required | Meaning |
|---|---|---|
| shot_id | yes | Shot number, e.g. `01` |
| order | yes | Playback order, unique |
| file | yes | Clip path (relative to project dir, or absolute) |
| start | no | In-point in seconds (or `00:01.500`), default 0 |
| end | either | Out-point in seconds |
| duration | either | Shot length in seconds (end wins if both given) |
| transition | no | Transition into this shot: `cut`, `fade`, `fadeblack`, `fadewhite`, `slideleft`, … (FFmpeg xfade names) |
| transition_duration | no | Transition length in seconds, default 0.5 |
| subtitle_text | no | Subtitle for this shot (auto-generated timeline if no SRT) |
| notes | no | Free notes (dialogue, version info); never modified by the tool |

Chinese CSV headers are also accepted.
JSON form: `{"shots": [{...same fields...}]}`.

## 4. project.json key fields

See `templates/project-template.json`. Defaults: 720x1280, 60fps,
encoder `auto` (NVENC when a supported GPU is present, otherwise libx264).
Subtitle mode: `burn`, `soft` (mov_text track), or `none`.
`beat_points` are beat times on the final timeline; with `beat_duck` on,
the BGM dips briefly at each beat. `snap_to_beats` is off by default so
shot durations are never changed silently.

## 5. Handing a job to the tool

A producer (human or automation) only needs to supply:

1. `storyboard.csv` with shot numbers, order, files, in/out points,
   transitions, and subtitles filled in;
2. any `project.json` changes (resolution, music, beats, subtitle mode).

Or trigger runs through the watch folder: drop
`{"project": "<project dir>", "action": "export"}` as `<name>.task.json`
into the watched directory; the tool renders, runs QC, and archives the
result under `done/` or `failed/` with a `result.json`.

The storyboard is the source of truth: the tool never rewrites script,
dialogue, shot order, or character settings. Missing media or timing
mismatches are reported as gate 1/2 issues instead of being silently fixed.

## 6. QC report format

`output/` contains a QC report (`.md` for humans, `.json` for machines)
with four gates:

1. Media integrity (missing / duplicate / corrupt / numbering gaps) — measured
2. Order / duration / subtitle / audio timeline — measured
3. Technical quality of the final video (black frames, abnormal silence,
   clipping, frozen frames, resolution/codec via ffprobe) — measured
4. Content review (character consistency, story, lip-sync, visual defects) —
   **always marked "pending human review"**; the tool only provides a
   contact sheet and beat-offset numbers.
   Gate 4 must never be reported as automatically passed.

The edit log (`.md`/`.json`) records each shot's source range, output range,
transition, and whether it was rendered or skipped on a resumed run.

## 7. Sharing projects between machines / collaborators

- Same code and project format everywhere; a project directory can be copied
  as-is between machines.
- Hand over: the project directory (project.json, storyboard, asset list),
  the latest QC report, and the list of items pending human review.
  `_vae_work/state.json` is optional (with it, runs resume; without it,
  everything re-renders to the same result).
- Whoever edits the storyboard keeps a backup (the `replace` command does
  this automatically); `output/` holds the authoritative final video.
