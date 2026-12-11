<div align="center">

# 🔊🎬 short-film-sfx

**Zero-API procedural Foley, stereo sound effects, and auto-ducked backing music synced directly to your AI short films and `nano-banana-video` storyboards.**

[![Agent Skill](https://img.shields.io/badge/Agent_Skill-skills.sh-black?style=flat-square)](https://skills.sh)
[![100% Local](https://img.shields.io/badge/Audio_Engine-100%25_Local_DSP-10b981?style=flat-square)](#sound-design-catalog)
[![Works With](https://img.shields.io/badge/Works_With-Antigravity_%7C_Claude_Code_%7C_Codex_%7C_Cursor-6366f1?style=flat-square)](#quick-install)
[![License: MIT](https://img.shields.io/badge/License-MIT-f59e0b?style=flat-square)](LICENSE)

<br />

<img src="examples/timeline-neon-blade.png" alt="NEON BLADE Waveform and Synced SFX Cue Timeline" width="820" />

*Auto-generated 48 kHz stereo waveform & synced cue timeline for a 9:16 anime short — rain ambience, stereo whip-pan whoosh, plasma blade slashes, impact sub-hits, and auto-ducked cyberpunk synthwave bass.*

</div>

---

## Why This Skill Exists

Silent AI animations look like tech demos. The moment you add **stereo whip-pan whooshes on camera cuts, sub-bass drops on impact flashes, rain ambience, plasma sword slashes, or 90s cartoon boings**, the exact same 5-second clip feels like a real trailer.

**`short-film-sfx`** eliminates external audio subscriptions and manual timeline dragging:
- **Drop-in `storyboard.json` sync:** Reads [`nano-banana-video`](https://github.com/mastas3/nano-banana-video) storyboards directly and maps camera transitions (`whip-left`, `flash`) and VFX (`rain`, `speedlines`, `embers`, `stars`, `grain90s`) to frame-accurate timestamps.
- **Pure Python DSP + FFmpeg mastering:** Synthesizes 14 layered stereo Foley instruments + 3 genre backing tracks at 48 kHz with **automatic sidechain ducking** under foreground hits and soft-clipping limiting.
- **Visual DAW-style QA:** Exports a color-coded waveform + cue-lane timeline PNG so your coding agent can visually inspect audio sync before delivering the final MP4.

---

## Quick Install

```bash
npx skills add mastas3/short-film-sfx
```

Or clone directly:

```bash
git clone https://github.com/mastas3/short-film-sfx.git ~/.agents/skills/short-film-sfx
pip install -r ~/.agents/skills/short-film-sfx/requirements.txt
python3 ~/.agents/skills/short-film-sfx/scripts/sfx_studio.py doctor
```

---

## Real Sounded 9:16 Short Film Examples

Each example below was auto-cued straight from its `storyboard.json`, synthesized locally in <1 second, and muxed to **48 kHz 192 kbps stereo AAC** (download the `.mp4` files in `examples/` to hear them!):

### 1. Anime Sakuga — *"NEON BLADE"* (`cyberpunk-pulse` · 11 synced cues)
- **Playable sounded MP4:** [`examples/neon-blade-sound.mp4`](examples/neon-blade-sound.mp4) · **Cue sheet:** [`examples/cues-neon-blade.json`](examples/cues-neon-blade.json)
- Syncs `rain-bed`, stereo `whip-whoosh`, `blade-slash`, `impact-hit`, `embers-bed`, and climax `sub-drop` over a 128 BPM dark synthwave pulse.

<img src="examples/timeline-neon-blade.png" alt="NEON BLADE Audio Timeline" width="760" />

---

### 2. 90s Cel Cartoon — *"ASTRO CAT '94"* (`cartoon-90s-funk` · 8 synced cues)
- **Playable sounded MP4:** [`examples/astro-cat-94-sound.mp4`](examples/astro-cat-94-sound.mp4) · **Cue sheet:** [`examples/cues-astro-cat-94.json`](examples/cues-astro-cat-94.json)
- Syncs `vinyl-90s-bed`, `sparkle-chime`, `cartoon-shock`, `whip-whoosh`, `rocket-blast`, and `impact-hit` over an upbeat 136 BPM 90s synth-funk groove.

<img src="examples/timeline-astro-cat-94.png" alt="ASTRO CAT 94 Audio Timeline" width="760" />

---

### 3. IMAX VFX Cinema — *"THE RIFT"* (`imax-drone` · 9 synced cues)
- **Playable sounded MP4:** [`examples/the-rift-sound.mp4`](examples/the-rift-sound.mp4) · **Cue sheet:** [`examples/cues-the-rift.json`](examples/cues-the-rift.json)
- Syncs `portal-hum`, tension `gravity-riser`, `electric-crackle`, `whip-whoosh`, `impact-hit`, and `sub-drop` over a swelling C-minor brass drone.

<img src="examples/timeline-the-rift.png" alt="THE RIFT Audio Timeline" width="760" />

---

## Usage

```bash
# 1. Auto-generate an editable cue sheet from any nano-banana-video storyboard.json
python3 scripts/sfx_studio.py auto-cue storyboard.json -o cues.json

# 2. Synthesize 48 kHz stereo mix, render QA waveform, and mux AAC onto MP4
python3 scripts/sfx_studio.py render cues.json \
  --video silent_short.mp4 \
  -o final_short_with_sound.mp4 \
  --preview-png qa/timeline.png

# One-liner directly from storyboard.json (skipping intermediate cues.json)
python3 scripts/sfx_studio.py render storyboard.json \
  --video silent_short.mp4 -o final_short_with_sound.mp4 --bed cyberpunk-pulse
```

---

## Sound Design Catalog

| Category | Instruments / Styles |
|---|---|
| **Action & Transitions** | `whip-whoosh` · `impact-hit` · `sub-drop` · `blade-slash` · `electric-crackle` · `gravity-riser` |
| **90s Cartoon Foley** | `cartoon-boing` · `cartoon-shock` · `rocket-blast` · `sparkle-chime` · `vinyl-90s-bed` |
| **Ambience & Sci-Fi** | `rain-bed` · `embers-bed` · `portal-hum` |
| **Auto-Ducked Music Beds** | `cyberpunk-pulse` · `cartoon-90s-funk` · `imax-drone` · `none` |

---

## Part of the Nano Banana 3 Creative Studio Suite

| Skill | Role in Pipeline | Install |
|---|---|---|
| [`mastas3/nano-banana-character-bible`](https://github.com/mastas3/nano-banana-character-bible) | Lock character turnarounds, expressions & hex palettes | `npx skills add mastas3/nano-banana-character-bible` |
| [`mastas3/nano-banana-video`](https://github.com/mastas3/nano-banana-video) | Direct 9:16 shorts, 5 subtitle styles, sprite loops, material swaps & 2.5D parallax | `npx skills add mastas3/nano-banana-video` |
| **`mastas3/short-film-sfx`** *(this repo)* | Sync procedural Foley, stereo SFX & auto-ducked music | `npx skills add mastas3/short-film-sfx` |
| [`mastas3/short-film-director`](https://github.com/mastas3/short-film-director) | Orchestrate 15s–60s narrated, captioned episodes in any genre | `npx skills add mastas3/short-film-director` |

---

## Security & Local Verification

- **100% offline, zero network calls, zero API keys.** Everything synthesizes locally with `numpy` + `ffmpeg`.
- Run tests: `python3 -m unittest discover -s tests -v`

## License

MIT © 2026 [Stas Maksin](https://github.com/mastas3)
