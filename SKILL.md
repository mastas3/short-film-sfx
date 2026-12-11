---
name: short-film-sfx
description: Procedural Foley, synced sound effects, and genre backing music for AI short films, Shorts, Reels, and animations — 100% local and deterministic with zero external audio APIs. Reads `nano-banana-video` `storyboard.json` files directly, maps camera transitions (`whip-left`, `flash`) and VFX (`rain`, `speedlines`, `embers`, `stars`, `grain90s`) to frame-accurate stereo cues, auto-ducks music under impact hits, muxes 48 kHz stereo AAC onto MP4s, and renders visual waveform + cue-timeline strips. Use whenever the user wants sound effects, foley, whooshes, impact hits, ambient rain/portals, 90s cartoon audio, or background music synced to an AI video or storyboard.
license: MIT
metadata:
  author: mastas3
  version: 1.0.0
---

# Short Film SFX

Give silent AI short films, anime trailers, 90s cartoons, and motion graphics real **stereo sound design, Foley, and auto-ducked backing tracks** — 100% locally with `numpy` + `ffmpeg`, zero audio API keys required.

Designed as the audio companion to [`mastas3/nano-banana-video`](https://github.com/mastas3/nano-banana-video): feed any `storyboard.json` straight into `scripts/sfx_studio.py`.

## Workflow

Resolve `<SKILL_DIR>` to the folder holding this `SKILL.md` (typically `$HOME/.agents/skills/short-film-sfx`).

### 1. Preflight & Inspect Sound Palette
```bash
python3 <SKILL_DIR>/scripts/sfx_studio.py doctor
python3 <SKILL_DIR>/scripts/sfx_studio.py catalog
```

### 2. Auto-Cue from a `nano-banana-video` Storyboard
Automatically maps every shot's `transition`, `camera`, and `fx` tags to frame-accurate timestamps and picks a matching genre bed (`cyberpunk-pulse`, `cartoon-90s-funk`, `imax-drone`, or `none`):

```bash
python3 <SKILL_DIR>/scripts/sfx_studio.py auto-cue storyboard.json -o cues.json
```

Inspect or customize `cues.json` — every cue supports `time` (seconds), `sfx`, `duration`, `gain`, and stereo `pan` (`-1.0` left to `+1.0` right).

### 3. Synthesize, Preview Waveform & Mux onto MP4
```bash
python3 <SKILL_DIR>/scripts/sfx_studio.py render cues.json \
  --video silent_short.mp4 \
  -o final_with_sound.mp4 \
  --preview-png qa/audio_timeline.png
```
*(You can also pass `storyboard.json` directly to `render` to skip writing an intermediate `cues.json`, or pass `--wav mix.wav` to export an uncompressed 48 kHz stereo master.)*

### 4. Visual & Stream Verification
1. Inspect `qa/audio_timeline.png` with `read_file` to verify cues align with visual cuts and peaks aren't clipped flat.
2. Verify the output MP4 carries a valid stereo AAC stream:
   ```bash
   ffprobe -v error -select_streams a:0 -show_entries stream=codec_name,sample_rate,channels,duration -of default=noprint_wrappers=1 final_with_sound.mp4
   ```

## Available Instruments & Beds

- **Impact & Motion:** `whip-whoosh`, `impact-hit`, `sub-drop`, `blade-slash`, `electric-crackle`, `gravity-riser`
- **90s Cartoon Foley:** `cartoon-boing`, `cartoon-shock`, `rocket-blast`, `sparkle-chime`, `vinyl-90s-bed`
- **Atmospheres:** `rain-bed`, `embers-bed`, `portal-hum`
- **Auto-Ducked Music Beds:** `cyberpunk-pulse` (128 BPM dark synthwave), `cartoon-90s-funk` (136 BPM playful retro synth-bass & stabs), `imax-drone` (swelling C-minor brass/sub drone), `none`
