---
name: ek-reframe
description: Convert 16:9 video to 9:16 vertical with face-following crop per shot, or stacked split-screen for two-shot conversations (YuNet face detection, shot-cut aware, audio kept). Use for 'jadikan vertikal', reframe, 9:16, TikTok/Reels/Shorts format.
---

# ek-reframe
`python scripts/reframe.py VIDEO --out out.mp4 [--start S --end E --mode auto|follow|split --zoom 1.0 --size 1080x1920]`
- One face position per shot (median) so there is no jitter; two similar-size separated faces -> split screen (left person on top). Needs `editor-kit/assets/yunet.onnx`.
- Tested on a 34 s podcast cut: 11 shots, 5 split / 6 follow, 1080x1920, A/V in sync. Rendering is ~0.7x real time (CPU).
- Wide shots with 3+ people follow the largest face only.
