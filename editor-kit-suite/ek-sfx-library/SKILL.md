---
name: ek-sfx-library
description: Build and manage sound effects: synthesise an original starter SFX pack (boom, pop, whoosh, ding, bonk, click, impact, shimmer, flash, riser, typewriter), index/search a folder by measured features, and extract SFX candidates from a V-SREA analysis. Use for sound effect library, SFX pack, tiru sound effect.
---

# ek-sfx-library
- `sfx.py gen DIR` | `sfx.py index DIR --json catalog.json` | `sfx.py search catalog.json --type boom --max-dur 1.5` | `sfx.py extract VSREA_DIR OUT --top 12`
- Synthetic pack classifies 11/11 on its own type guess. On real extracted clips the guess agrees only partly (music bleeds into the cut), treat `our_guess` as a hint.
- Extracted clips come from other people's videos: for reference/private study, not for publishing.
