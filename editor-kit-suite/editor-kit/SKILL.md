---
name: editor-kit
description: Editor-kit master skill: turn a long video (podcast, interview, YouTube) into finished vertical shorts by chaining the ek-* skills (clipper, reframe, jump-cut, captions, audio-clean, hook-lab, qc, social-copy, asset-finder, sfx-library, analytics). Use when the user wants clips/shorts/reels/TikTok from a long video, a full edit pipeline, or asks which editing tool to use. Triggers: buatkan klip, cliper, potong video, shorts, reels, tiktok, pipeline editing.
---

# editor-kit

Shared core `ek.py` (ffmpeg/ffprobe discovery, whisper transcription with cache, loudness, word grouping) + `pipeline.py`.
All scripts run with the anaconda Python (`C:\Users\dely\anaconda3\python.exe`) and the full ffmpeg build (`C:\ffmpeg\bin`).

## Which skill for what
| Need | Skill |
|---|---|
| find moments worth clipping | ek-clipper (shortlist, then YOU pick from picks.md) |
| 16:9 -> 9:16, face follow / split screen | ek-reframe |
| cut dead air / fillers | ek-jumpcut |
| karaoke subtitles, SRT/ASS | ek-captions |
| denoise, -14 LUFS, music ducking | ek-audio-clean |
| grade the first 3 s, hook-first rebuild | ek-hook-lab |
| pre-upload checks | ek-qc |
| per-platform captions + lint | ek-social-copy |
| licensed B-roll / images / audio | ek-asset-finder |
| SFX pack, catalog, extract from V-SREA analysis | ek-sfx-library |
| diagnose posted-video stats | ek-analytics |
| colour grade / copy an editing style | `video-style-reverse-engineer` (V-SREA) |

## Standard flow
1. Transcript once: `ek.transcribe` caches next to the media (or reuse an existing transcript.json).
2. `python pipeline.py VIDEO --find --transcript t.json --top 12 --out-dir DIR` -> `picks.md`. Read the full text of each candidate and choose
   by setup + punchline; the heuristic score only shortlists (measured recall on 8 hand-picked funny moments: 2/8 in the top 10, 5/8 in the top 60).
   Pass `--avoid "sponsor|promo|<product words>"` so ad reads are skipped.
3. `python pipeline.py VIDEO --start S --end E --name slug --out-dir DIR [--jumpcut] [--music bed.mp3] [--vocab "Names"]`
   -> reframe, (jumpcut), captions burn, audio-clean, qc, and a `<name>.clips.json` stub.
4. Fill hook/context/cta in the stub, `ek-social-copy build`, then `ek-hook-lab analyze` on the result if retention matters.

## Rules
- Credit the source in every caption; do not publish clips from other people's videos as your own.
- Never scrape Pinterest/Instagram for B-roll; use ek-asset-finder sources.
- Pipeline stops at the first failing step and names it; QC exit 1 means at least one FAIL (fix before upload).
