"""Deterministic unit & integration tests for scripts/sfx_studio.py."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CLI = REPO_ROOT / "scripts" / "sfx_studio.py"


def run_cli(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        capture_output=True,
        text=True,
        check=check,
    )


class TestSFXStudio(unittest.TestCase):
    def test_doctor_and_catalog(self) -> None:
        doc = run_cli("doctor")
        self.assertIn("[OK  ] ffmpeg", doc.stdout)
        cat = run_cli("catalog")
        self.assertIn("blade-slash", cat.stdout)
        self.assertIn("cyberpunk-pulse", cat.stdout)

    def test_auto_cue_render_wav_preview_and_mux(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            sb = tdir / "storyboard.json"
            sb.write_text(
                json.dumps(
                    {
                        "title": "Unit Test Short",
                        "fps": 20,
                        "shots": [
                            {"duration": 1.0, "camera": "pan-up", "fx": ["rain"], "transition": "whip-left"},
                            {"duration": 0.9, "camera": "crash-zoom", "fx": ["flash", "speedlines", "chromatic"], "transition": "flash"},
                            {"duration": 1.0, "camera": "dolly-out", "fx": ["embers"], "transition": "cut"},
                        ],
                    }
                )
            )

            cues = tdir / "cues.json"
            run_cli("auto-cue", str(sb), "-o", str(cues))
            cue_data = json.loads(cues.read_text())
            self.assertEqual(cue_data["bed"], "cyberpunk-pulse")
            self.assertGreaterEqual(len(cue_data["cues"]), 5)

            # Create tiny silent synthetic mp4 via ffmpeg
            silent_mp4 = tdir / "silent.mp4"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=black:s=160x284:d=2.5",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(silent_mp4),
                ],
                check=True,
                capture_output=True,
            )

            wav_out = tdir / "mix.wav"
            png_out = tdir / "timeline.png"
            mp4_out = tdir / "with_sound.mp4"
            run_cli(
                "render", str(cues),
                "--wav", str(wav_out),
                "--preview-png", str(png_out),
                "--video", str(silent_mp4),
                "-o", str(mp4_out),
            )
            self.assertTrue(wav_out.exists() and wav_out.stat().st_size > 40000)
            self.assertTrue(png_out.exists() and png_out.stat().st_size > 2000)
            self.assertTrue(mp4_out.exists() and mp4_out.stat().st_size > 4000)

            with wave.open(str(wav_out), "rb") as wf:
                self.assertEqual(wf.getnchannels(), 2)
                self.assertEqual(wf.getframerate(), 48000)

            # Verify muxed MP4 actually carries an AAC audio stream
            probe = subprocess.run(
                ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_name", "-of", "default=noprint_wrappers=1:nokey=1", str(mp4_out)],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(probe.stdout.strip(), "aac")


if __name__ == "__main__":
    unittest.main()
