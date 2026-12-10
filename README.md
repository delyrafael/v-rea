<p align="center">
  <img src="assets/banner.png" alt="V-SREA: Video Style Reverse-Engineer" width="100%">
</p>

<p align="center">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-2ea043"></a>
  <img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-3776ab">
  <img alt="Requires ffmpeg" src="https://img.shields.io/badge/requires-ffmpeg-555">
  <img alt="Claude Code skill" src="https://img.shields.io/badge/Claude%20Code-skill-d97757">
</p>

<p align="center">
  <b>Show it a video you like. Get back how it was edited, and how to edit yours the same way.</b>
</p>

---

## Contents

- [What it does](#what-it-does)
- [Quick start](#quick-start)
- [How it works](#how-it-works)
- [What you get](#what-you-get)
- [Colour grading](#colour-grading)
- [Editor-kit suite](#editor-kit-suite)
- [Limits](#limits)
- [License](#license)

## What it does

V-SREA is a [Claude Code](https://claude.com/claude-code) skill. Give it a reference video (a file, a TikTok/YouTube link or
a few screenshots) and it writes a report that explains the editing style and tells you how to rebuild it in CapCut,
Premiere, After Effects or DaVinci Resolve.

Claude cannot watch video or hear audio, so the skill **measures the video first** with Python and ffmpeg, then turns the
motion into frame strips Claude can read. Every claim in the report is labelled as measured, `[Inferensi]` (inferred) or
`[Asumsi Rekomendasi]` (a recommendation), so you know what to trust.

| Pillar | What it finds |
|---|---|
| ✂️ **Pacing** | Cuts, average shot length, cuts per minute, how the hook is built |
| 🔀 **Transitions** | Hard cut, punch-in/out with scale, jump cut, dissolve, white flash, dip to black, whip pan, blur, glitch |
| 🎥 **Digital camera** | Keyframed zooms (from/to %, frames, easing), pans, rotation, shake, speed ramps, freeze frames |
| 🔤 **Typography** | On-screen text in/out to the frame, animation length, position, size, colours, words per caption |
| 🎨 **Colour** | Warmth, tint, saturation, contrast, black/white points, palette |
| 🔊 **Audio** | Voice and music stems, ducking, BPM, cuts on the beat, J/L cuts, loudness, SFX matched to visual events |

## Quick start

**1. Install** (Python 3.10+ and `ffmpeg` on your PATH):

```bash
git clone https://github.com/delyrafael/v-rea ~/.claude/skills/video-style-reverse-engineer
pip install -r ~/.claude/skills/video-style-reverse-engineer/requirements.txt
```

**2. Ask Claude Code**, in any language:

```text
bedah gaya editing video ini https://www.tiktok.com/@creator/video/123
```

```text
break down the editing style of ./reference.mp4
```

**3. Or run the measuring step yourself:**

```bash
python scripts/ingest.py "reference.mp4" --out ./vsrea_myclip --transcribe --lang id
```

<details>
<summary>Useful flags</summary>

| Flag | Effect |
|---|---|
| `--scene 0.2` | More sensitive cut detection |
| `--no-ocr` | Skip on-screen text reading (faster) |
| `--no-stems` | Skip voice/music separation (much faster) |
| `--max-bursts N`, `--burst-fps N` | How many close-up frame strips to make, and how dense |
| `--model base` | Whisper model size for the transcript |

</details>

Demucs, Whisper and RapidOCR download their models the first time they run. A CPU is enough: a 10-second clip takes
about 40 seconds with stems and OCR.

## How it works

```mermaid
flowchart LR
    A[Reference video<br/>file / link / screenshots] --> B[ingest.py<br/>measure everything]
    B --> C[Cuts and shots]
    B --> D[Camera motion]
    B --> E[On-screen text]
    B --> F[Colour]
    B --> G[Audio stems and SFX]
    C & D & E & F & G --> H[Burst sheets<br/>frame strips around each event]
    H --> I[Claude checks each label by eye]
    I --> J[style-report.md]
```

## What you get

A report in your language (Bahasa Indonesia by default):

| # | Section | Contents |
|---|---|---|
| 1 | **Style DNA** | The style in a few lines, the best tool for it, three golden rules |
| 2 | **Master Style Guide** | Fonts and text animation, colour and texture, audio palette |
| 3 | **Timestamped Breakdown** | One row per shot: time, visual, transition, text, audio |
| 4 | **Blueprint Eksekusi** | Project setup, track layout, step-by-step presets, optional JSON for automation |

Give it several reference videos and it adds a **Pola Bersama** (shared pattern) section: the rules all of them follow,
which is the real template.

## Colour grading

`scripts/grade.py` applies a look to your own video and writes a `.cube` LUT you can import into Premiere, DaVinci or CapCut.

```bash
python scripts/grade.py input.mp4 --preset warm-punchy
python scripts/grade.py input.mp4 --ref reference.mp4            # copy the look of another video
python scripts/grade.py input.mp4 --preset cool-dark --preview   # before/after image only
python scripts/grade.py --list
```

| Preset | Good for |
|---|---|
| `cool-dark` | Serious talking-head clips: motivation, finance, business |
| `warm-punchy` | Comedy and casual podcasts |
| `clean-bright` | Tutorials and business explainers |
| `teal-orange` | Cinematic split-tone |
| `moody-cinematic` | Dark, low saturation, film grain |
| `vintage-fade` | Lifted blacks, warm cast |
| `bleach-bypass` | High contrast, desaturated, gritty |
| `bw-contrast` | Punchy black and white |
| `neon-night` | Magenta/cyan night look |

## Editor-kit suite

`editor-kit-suite/` is a companion set of 12 skills that turn a long video (podcast, interview) into finished vertical
shorts. Copy every folder into `~/.claude/skills/` side by side.

| Skill | What it does |
|---|---|
| `editor-kit` | Shared core and `pipeline.py` that chains the steps below |
| `ek-clipper` | Shortlists moments worth clipping from transcript and audio, skips ad reads |
| `ek-reframe` | 16:9 to 9:16 with face-following crop, or split screen for two people |
| `ek-jumpcut` | Removes silences and filler words |
| `ek-captions` | Karaoke-style word-highlight subtitles, SRT/ASS, burn-in |
| `ek-audio-clean` | Denoise, loudness to -14 LUFS, music bed with ducking |
| `ek-hook-lab` | Grades the first 3 seconds and rebuilds a hook-first version |
| `ek-qc` | Pre-upload check: format, loudness, black or frozen frames |
| `ek-social-copy` | Captions for TikTok, Reels, Shorts and YouTube, with a linter |
| `ek-asset-finder` | Licensed B-roll, images and audio with a licence file per download |
| `ek-sfx-library` | Original synthesised SFX pack, searchable catalogue |
| `ek-analytics` | Reads your stats export and says what to change per video |

Extra requirements: `numpy`, `soundfile`, `faster-whisper`, `librosa`, `opencv-python`, `requests` and a full ffmpeg build
(with libx264). Each skill's `SKILL.md` has its usage and measured test results.

## Limits

- SFX names are a guess from the sound's spectrum. Listen to the exported stems to confirm.
- Pan amounts can be off on repeating textures or when the subject moves inside the frame. Check the burst sheets.
- OCR misses stylised or handwritten fonts and text under heavy motion.
- `ek-clipper` makes a shortlist, not final picks. Read the candidates and choose.

> [!IMPORTANT]
> Only download and process videos you own or have permission to use, and credit the original creator. Downloading
> with yt-dlp is subject to each platform's terms.

## License

[MIT](LICENSE) © 2026 Dely Rafael Sefriansya.
The bundled YuNet face model (`editor-kit-suite/editor-kit/assets/yunet.onnx`) is from
[OpenCV Zoo](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet), MIT License, © 2020 Shiqi Yu.
