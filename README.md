# Stock Video Tool

A desktop app (Python / PySide6) for preparing stock video clips for sale on
Envato and Shutterstock. Drag in video files and the tool helps you describe,
title, tag, and convert each clip, then exports a CSV for either marketplace.

## What it does

- **Drag-and-drop** video files; stats and four 720p thumbnails are generated
  automatically (via `ffmpeg`/`ffprobe`).
- **AI assist** (through [OpenRouter](https://openrouter.ai)): generate a
  description from the thumbnails, then marketable titles, then ~45 keywords and
  an Envato category. Every step is editable, and the per-request cost is shown.
- **Batch AI**: "Generate AI" fills in the missing fields of every selected clip,
  after a confirmation showing the models and estimated cost. Existing text is
  kept, and it can be cancelled.
- **List filters**: show only clips that need metadata, need processing, or
  haven't been exported to the active marketplace.
- **Editable prompts**: the description, titles, and tags prompts are all
  configurable in Settings.
- **Copy metadata** (title, description, tags, category) from one clip to others.
- **Processing queue**: convert H265 clips to H264 (near-lossless, muted) and
  strip audio from clips that have it — written atomically so interrupted runs
  leave no partial files. Shows progress and can be cancelled; conversions from
  earlier sessions are recognized when you re-add a clip.
- **Local persistence**: generated fields are saved by filename and reloaded when
  you re-add a file (thumbnails are always regenerated).
- **CSV export, import, and conversion** for Envato and Shutterstock. Before an
  export, problems such as missing fields, unconverted H265 (Envato), or forbidden
  title characters (Shutterstock) are listed, and selecting one opens that clip.
  The 50-keyword limit must be met. Export dates are remembered per clip; they
  don't show whether the marketplace accepted it.

## Requirements

- Python 3.13
- `ffmpeg` and `ffprobe` on your `PATH`
- An OpenRouter API key (added in Settings) for the AI steps

## Setup

```bash
python3.13 -m venv .venv
.venv/bin/pip install -e .
```

## Run

```bash
PYTHONPATH=src .venv/bin/python -m stock_video_tool.app
```

## Tests

```bash
.venv/bin/python -m pytest -q
```

See [TESTS.md](TESTS.md) for a description of every test in the suite.
