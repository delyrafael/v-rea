---
name: ek-qc
description: Pre-upload quality check for vertical short videos: codec, 9:16 resolution, fps, duration, size, loudness/true peak, black and frozen frames, silent open/end, A/V mismatch -> PASS/WARN/FAIL with exit code. Use for cek kualitas video sebelum upload, QC.
---

# ek-qc
`python scripts/qc.py VIDEO... [--profile tiktok|reels|shorts --json out.json]` (exit 1 if any FAIL).
- Tested: finished comedy clips 9/9 PASS; synthetic bad file flagged non-9:16, -70 LUFS, black opening, silence; corrupt file reported as FAIL not crash.
