import asyncio
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import edge_tts

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
AUDIO_DIR = ROOT / "audio"
BOOKS_DIR = ROOT / "books"
CATALOG_PATH = ROOT / "catalog.json"
CACHE_PATH = ROOT / ".cache_hashes.json"

REPO_RAW_BASE = "https://raw.githubusercontent.com/ahebwalambertdev/qora-content/main"
DEFAULT_MALE_VOICE = "en-US-BrianMultilingualNeural"
DEFAULT_FEMALE_VOICE = "en-AU-NatashaNeural"
DEFAULT_PAUSE_MS = 300

LAUNCH_BUNDLED = {
    "01_zero_to_one",
    "02_personal_mba",
    "03_michael_porter",
    "04_hard_things",
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_script(path: Path):
    meta = {
        "EpisodeId": f"ep_{path.stem}",
        "Title": path.stem.replace("_", " ").title(),
        "Book": "Qora Library",
        "Author": "Qora",
        "Hosts": "Brian and Natasha",
        "MaleVoice": DEFAULT_MALE_VOICE,
        "FemaleVoice": DEFAULT_FEMALE_VOICE,
        "PauseMs": str(DEFAULT_PAUSE_MS),
    }
    turns = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#"):
            kv = line[1:].strip()
            if ":" in kv:
                k, v = kv.split(":", 1)
                meta[k.strip()] = v.strip()
            continue
        upper = line.upper()
        if upper.startswith("HOST:"):
            text = line.split(":", 1)[1].strip()
            if text:
                turns.append((meta["MaleVoice"], text))
        elif upper.startswith("COHOST:"):
            text = line.split(":", 1)[1].strip()
            if text:
                turns.append((meta["FemaleVoice"], text))
        elif upper.startswith("BRIAN:"):
            text = line.split(":", 1)[1].strip()
            if text:
                turns.append((meta["MaleVoice"], text))
        elif upper.startswith("NATASHA:"):
            text = line.split(":", 1)[1].strip()
            if text:
                turns.append((meta["FemaleVoice"], text))
    return meta, turns


def probe_duration_seconds(mp3_path: Path) -> int:
    try:
        res = subprocess.run(
            [
                "ffprobe",
                "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                str(mp3_path),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        return max(1, int(round(float(res.stdout.strip()))))
    except Exception:
        return max(1, int(round(mp3_path.stat().st_size / 8000.0)))


async def synth_turn(voice: str, text: str, out_path: Path):
    last_err = None
    for attempt in range(1, 6):
        try:
            comm = edge_tts.Communicate(text, voice)
            await comm.save(str(out_path))
            if out_path.exists() and out_path.stat().st_size > 1000:
                await asyncio.sleep(0.4)
                return
        except Exception as e:
            last_err = e
            wait_s = 1.5 * attempt
            print(f"  RETRY {out_path.name} ({voice}) attempt {attempt}/5 wait={wait_s:.1f}s err={type(e).__name__}", flush=True)
            await asyncio.sleep(wait_s)
    raise RuntimeError(f"Failed synthesizing {voice} for {out_path.name}: {last_err}")


async def build_episode(script_path: Path, cache: dict, prev_by_id: dict) -> dict:
    stem = script_path.stem
    meta, turns = parse_script(script_path)
    ep_id = meta["EpisodeId"]
    script_sha = sha256_file(script_path)
    mp3_path = AUDIO_DIR / f"{stem}.mp3"

    if mp3_path.exists() and cache.get(stem) == script_sha:
        print(f"SKIP {stem}.mp3 (script unchanged)", flush=True)
        size_bytes = mp3_path.stat().st_size
        duration_sec = prev_by_id.get(ep_id, {}).get("duration_seconds") or probe_duration_seconds(mp3_path)
        audio_sha = sha256_file(mp3_path)
    else:
        print(f"BUILD {stem}.mp3 ({len(turns)} turns)...", flush=True)
        if not turns:
            raise ValueError(f"No HOST:/COHOST: lines found in {script_path}")
        tmp_dir = AUDIO_DIR / f"_tmp_{stem}"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        try:
            part_paths = []
            for idx, (voice, text) in enumerate(turns):
                part = tmp_dir / f"turn_{idx:03d}.mp3"
                await synth_turn(voice, text, part)
                part_paths.append(part)
                if (idx + 1) % 6 == 0 or idx + 1 == len(turns):
                    print(f"  {stem}: synthesized {idx + 1}/{len(turns)} turns", flush=True)

            pause_s = max(0.1, int(meta.get("PauseMs", DEFAULT_PAUSE_MS)) / 1000.0)
            silence_path = tmp_dir / "silence.mp3"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
                    "-t", f"{pause_s:.2f}", "-ac", "1", "-ar", "24000", "-acodec", "libmp3lame", "-b:a", "64k",
                    str(silence_path),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

            concat_file = tmp_dir / "concat.txt"
            with concat_file.open("w", encoding="utf-8") as f:
                for i, p in enumerate(part_paths):
                    safe_p = str(p).replace("\\", "/")
                    f.write(f"file '{safe_p}'\n")
                    if i < len(part_paths) - 1:
                        safe_s = str(silence_path).replace("\\", "/")
                        f.write(f"file '{safe_s}'\n")

            subprocess.run(
                [
                    "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_file),
                    "-ac", "1", "-ar", "24000", "-acodec", "libmp3lame", "-b:a", "64k",
                    str(mp3_path),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        finally:
            for p in tmp_dir.glob("*"):
                try:
                    p.unlink()
                except OSError:
                    pass
            try:
                tmp_dir.rmdir()
            except OSError:
                pass

        cache[stem] = script_sha
        size_bytes = mp3_path.stat().st_size
        duration_sec = probe_duration_seconds(mp3_path)
        audio_sha = sha256_file(mp3_path)
        print(f"DONE {stem}.mp3: {size_bytes} bytes, {duration_sec}s", flush=True)

    entry = {
        "id": ep_id,
        "title": meta["Title"],
        "book_title": meta["Book"],
        "author": meta["Author"],
        "hosts": meta["Hosts"],
        "duration_seconds": duration_sec,
        "size_bytes": size_bytes,
        "sha256": audio_sha,
        "script_sha256": script_sha,
        "audio_url": f"{REPO_RAW_BASE}/audio/{stem}.mp3",
    }
    if stem in LAUNCH_BUNDLED:
        entry["bundled_asset"] = f"audio_mp3/{stem}.mp3"
    return entry


async def main():
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    cache = {}
    if CACHE_PATH.exists():
        try:
            cache = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        except Exception:
            cache = {}

    prev_by_id = {}
    if CATALOG_PATH.exists():
        try:
            prev_cat = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
            for ep in prev_cat.get("episodes", []):
                prev_by_id[ep.get("id")] = ep
                if "script_sha256" in ep and ep.get("audio_url"):
                    url_stem = Path(ep["audio_url"]).stem
                    cache.setdefault(url_stem, ep["script_sha256"])
        except Exception:
            pass

    scripts = sorted(SCRIPTS_DIR.glob("*.txt"))
    if not scripts:
        print("No scripts found in scripts/", file=sys.stderr)
        sys.exit(1)

    episodes = []
    for sp in scripts:
        episodes.append(await build_episode(sp, cache, prev_by_id))

    curriculum_path = BOOKS_DIR / "book_curriculum.json"
    curriculum_sha = sha256_file(curriculum_path) if curriculum_path.exists() else ""

    catalog = {
        "version": 1,
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "default_hosts": "Brian and Natasha",
        "curriculum_url": f"{REPO_RAW_BASE}/books/book_curriculum.json",
        "curriculum_sha256": curriculum_sha,
        "episodes": episodes,
    }

    CATALOG_PATH.write_text(json.dumps(catalog, indent=2) + "\n", encoding="utf-8")
    CACHE_PATH.write_text(json.dumps(cache, indent=2) + "\n", encoding="utf-8")
    print(f"WROTE catalog.json with {len(episodes)} episodes.", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
