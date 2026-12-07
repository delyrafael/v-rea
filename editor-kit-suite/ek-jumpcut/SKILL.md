---
name: ek-jumpcut
description: Remove silences and optionally filler words (eee, emm) from a talking video with tiny audio fades, reporting how much was cut. Use for jump cut, hapus jeda, potong diam, tighten pacing.
---

# ek-jumpcut
`python scripts/jumpcut.py VIDEO [--out OUT --thresh -35 --min-silence 0.4 --pad 0.08 --keep-gap 0.12 --fillers --transcript t.json --dry-run]`
- `--dry-run` prints the kept spans. Output duration is verified against the plan.
- Tested: synthetic 12 s with two gaps -> 7.33 s, no silence left; podcast excerpt (few gaps) removed only 1.6%. Raise `--thresh` (e.g. -30) for noisy rooms.
- Filler removal depends on Whisper writing the filler words; it often drops them, so expect few hits.
