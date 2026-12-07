---
name: ek-captions
description: Generate subtitles from speech: word-highlight karaoke .ass, .srt, optional burn-in with fonts; supports vocab hints, word fixes, and clean non-overlapping cues. Use for caption, subtitle, teks otomatis, karaoke text.
---

# ek-captions
`python scripts/captions.py VIDEO [--lang id --model small --vocab "A,B" --fixes fixes.json --transcript t.json --start S --end E --style karaoke|plain --max-words 3 --font "Arial Black" --size 84 --y 0.66 --burn --out-dir DIR]`
- fixes.json: `{"words": {"salah":"benar"}, "pairs": {"dua kata":"satu"}}`. Cues never overlap (verified: 41 cues, 0 overlaps).
- `--start/--end` cut from the source; with a pre-cut clip, omit them. Whisper small can misspell names: pass `--vocab`.
