---
name: ek-hook-lab
description: Grade the first 3 seconds of a short video (time to first word, words/3s, dark opening, cuts, loudness, length) with fixes, and rebuild a hook-first version that opens with a punchline teaser (optional flash and title). Use for hook, 3 detik pertama, retention opening, teaser.
---

# ek-hook-lab
- `python scripts/hook.py analyze VIDEO [--transcript t.json --json out.json]` -> score /100 + notes + teaser candidates.
- `python scripts/hook.py rebuild VIDEO --punch S E [--flash] [--title "TEKS" --title-y 0.18] --out OUT` -> teaser + full video.
- The score is a heuristic checklist, not a measured retention prediction. Scene-change detection does not see caption pops/zooms.
