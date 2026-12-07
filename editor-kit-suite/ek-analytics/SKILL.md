---
name: ek-analytics
description: Diagnose posted-video performance from a CSV/JSON export (English or Indonesian headers): engagement, watch ratio, completion, retention-curve drop-offs, and concrete fixes per video. Use for analisis performa, views rendah, retention, kenapa video tidak FYP.
---

# ek-analytics
`python scripts/analytics.py STATS.csv|json [--out report.md --json r.json --retention retention.csv]`
- Fuzzy header mapping (judul, tayangan, suka, komentar, dibagikan, disimpan, rata-rata waktu tonton, durasi ...); values like `12.5K`, `28%`, `0:21` are parsed.
- Diagnoses compare each video to the batch median; with few videos they are indicative only. Tested on synthetic data, not on a real TikTok export.
