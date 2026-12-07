# V-REA: Video Style Reverse-Engineer

A [Claude Code](https://claude.com/claude-code) skill that reverse-engineers the **editing style** of a reference video (file, URL, or screenshots) into a style guide, a timestamped edit breakdown and a step-by-step blueprint for CapCut, Premiere, After Effects or DaVinci.

Claude cannot watch video or hear audio, so the skill first **measures** the video with Python + ffmpeg and renders the motion as frame strips Claude can read. Every statement in the report is either measured, marked `[Inferensi]` or marked `[Asumsi Rekomendasi]`.

## What it measures

| Pillar | How |
|---|---|
| Pacing | Dense per-frame pass: cuts, shot lengths (ASL), cuts/min, hook structure |
| Transitions | Classified: hard cut, punch-in/out (with scale factor), jump cut, cross/blur dissolve, white flash, dip/fade to black, whip pan, blur transition, glitch, animated transition |
| Digital camera | Optical flow per shot: keyframed zoom (from% to%, frames, easing), pan/tilt, rotation, shake, speed ramp, freeze frame, frame-dup slow-mo |
| Typography | OCR (RapidOCR) refined to the exact frame: text in/out, in-animation length, position, size, fill/stroke color, caps, words per caption |
| Color | Warmth, tint, saturation, contrast, black/white points, palette |
| Audio | Demucs stems (vocals/music), VO segments, ducking dB, BPM, cuts on beat, J/L cuts, loudness (LUFS), SFX candidates (whoosh, pop, boom, impact, riser, shimmer) linked to visual events |

It also writes **burst sheets** (12 fps frame strips around every transition, text-in and camera move) so Claude can verify each label by eye.

## Output

A report in the user's language (default Bahasa Indonesia):

1. **Style DNA**: the style in a few lines
2. **Master Style Guide**: typography, color and texture, audio palette
3. **Timestamped Breakdown**: one row per shot
4. **Blueprint Eksekusi**: setup, track structure, steps and presets, plus optional JSON for automation

## Install

```bash
git clone https://github.com/delyrafael/v-rea ~/.claude/skills/video-style-reverse-engineer
pip install -r ~/.claude/skills/video-style-reverse-engineer/requirements.txt
```

Requires Python 3.10+ and `ffmpeg` on PATH. Demucs, Whisper and RapidOCR download their models on first use. CPU is enough: about 40 s for a 10 s clip with stems + OCR.

## Use

In Claude Code:

```
bedah gaya editing video ini https://www.tiktok.com/@.../video/...
```

or run the ingest step directly:

```bash
python scripts/ingest.py "<file-or-url>" --out ./vsrea_myclip --transcribe --lang id
```

Useful flags: `--scene 0.2` (more sensitive cut detection), `--no-ocr`, `--no-stems`, `--max-bursts N`, `--burst-fps N`, `--model base` (Whisper size).

## Limits

- SFX identity is a spectral guess; listen to the exported stems to confirm.
- Pan amounts on repetitive textures, or with subjects moving inside the frame, can be off: check the burst sheets.
- OCR misses stylised or handwritten fonts and text under heavy motion.
- Downloading videos with yt-dlp is subject to each platform's terms; analyse only content you are allowed to use.

## License

MIT

## Editor-kit suite

`editor-kit-suite/` contains a companion set of Claude Code skills for turning long videos into finished vertical shorts:
`editor-kit` (shared core + `pipeline.py`), `ek-clipper`, `ek-reframe`, `ek-jumpcut`, `ek-captions`, `ek-audio-clean`,
`ek-hook-lab`, `ek-qc`, `ek-social-copy`, `ek-asset-finder`, `ek-sfx-library`, `ek-analytics`.
Copy each folder into `~/.claude/skills/`. Each has its own `SKILL.md` with usage and measured test results.
Requires Python with numpy, soundfile, faster-whisper, librosa, opencv, requests and a full ffmpeg build (libx264).
