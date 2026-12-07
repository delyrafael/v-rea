---
name: ek-social-copy
description: Build per-platform captions (TikTok, Reels, Shorts, YouTube) from a clips JSON and lint any captions file for length, hashtag count/duplicates, credit line, #shorts and spam phrasing. Use for caption postingan, hashtag, deskripsi, copywriting sosmed.
---

# ek-social-copy
- `python scripts/copy.py build clips.json --out captions.txt --platforms tiktok,reels,shorts,youtube`
- `python scripts/copy.py lint captions.txt` (exit 1 if issues). clips.json schema is in the script docstring.
- You (the model) write hook/context/cta in the creator's voice; the script only formats, trims and lints. Platform limits are conventions that change; check current ones before relying on them.
