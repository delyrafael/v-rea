---
name: ek-clipper
description: Find the best clip-worthy moments in a long video from transcript + audio (laughter/loud reactions, banter, questions), skip sponsor reads, output ranked candidates with full text and optionally cut them. Use for 'cari momen terbaik', clip candidates, highlight finder, podcast clipping.
---

# ek-clipper
`python scripts/clipper.py VIDEO [--transcript t.json --lang id --min 25 --max 60 --top 12 --avoid REGEX --exclude S-E,S-E --review picks.md --cut DIR --out picks.json]`
- Scores sliding windows on segment boundaries: laughter tokens, loud-reaction rise (dB above rolling 30 s median), banter density, ?/!, energy; penalises ad words, slow/fast speech.
- `--avoid` hits create ad zones (first hit -10 s .. last hit +35 s) that are excluded; `--exclude` adds manual zones.
- It is a SHORTLIST. Measured on a 62-min comedy podcast against 8 hand-picked moments: recall 2/8 @10, 3/8 @20, 4/8 @40, 5/8 @60. Always read `--review` text and choose; do not publish top-N blindly.
