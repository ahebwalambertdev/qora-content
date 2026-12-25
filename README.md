# Qora Content Feed

Over-the-air book curriculum and 2-host audio discussions for **Qora** (default hosts: **Brian** `en-US-BrianMultilingualNeural` and **Natasha** `en-AU-NatashaNeural`).

## How to add a new episode (no APK rebuild needed)

1. Open `scripts/` on GitHub (web or mobile app) and create a new file such as `scripts/05_psychology_of_money.txt`.
2. Start the file with metadata headers and alternating `HOST:` / `COHOST:` lines:

```text
# EpisodeId: ep_psychology_of_money
# Title: Wealth Is What You Do Not See
# Book: The Psychology of Money
# Author: Morgan Housel
# Hosts: Brian and Natasha
# MaleVoice: en-US-BrianMultilingualNeural
# FemaleVoice: en-AU-NatashaNeural
# PauseMs: 300

HOST: Welcome back to Qora. Today we are unpacking Morgan Housel's The Psychology of Money.
COHOST: Love this one! Spending money to show people how much money you have is the fastest way to have less money.
```

3. Commit the file to `main`. GitHub Actions automatically generates `audio/05_psychology_of_money.mp3`, updates `catalog.json`, and publishes it within about 2 minutes.
4. Open **Qora -> Book Library -> Episodes -> Check Updates** to pull and listen offline.

## Updating Book Nuggets

Edit `books/book_curriculum.json` on `main` and commit. GitHub Actions updates `curriculum_sha256` inside `catalog.json`, and Qora pulls the updated lessons automatically on the next sync.

## Local Build

```bash
pip install edge-tts
python tools/build_catalog.py
```

Requires `ffmpeg` (and `ffprobe` for exact durations) in your `PATH`.
