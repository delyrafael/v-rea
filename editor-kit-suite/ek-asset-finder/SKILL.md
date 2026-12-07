---
name: ek-asset-finder
description: Find and download licensed B-roll, images and audio (Openverse without a key; Pexels, Pixabay, Freesound with env API keys) with a license/attribution sidecar; refuses Pinterest/Instagram/stock-paywall hosts. Use for cari b-roll, gambar, sound effect berlisensi.
---

# ek-asset-finder
- `python scripts/assets.py search "query" --kind image|video|audio [--source openverse|pexels|pixabay|freesound] [--limit 8 --json r.json]`
- `python scripts/assets.py get URL --out DIR [--meta '{...}' --max-mb 200]` -> file + `.license.json`.
- Env keys: PEXELS_API_KEY, PIXABAY_API_KEY, FREESOUND_API_KEY. Live-tested: Openverse image/audio search and a CC0 download. Pexels/Pixabay/Freesound only tested for the no-key error path.
- CC-BY results need the credit line (`attribution` field) in the caption.
