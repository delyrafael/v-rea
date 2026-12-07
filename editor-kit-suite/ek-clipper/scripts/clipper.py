#!/usr/bin/env python
"""ek-clipper: find the best short-form moments in a long video (comedy / podcast / talk) and optionally cut them.

  python clipper.py VIDEO [--transcript t.json] [--lang id] [--min 25] [--max 60] [--top 8]
                    [--avoid "diskon|sponsor"] [--out clips.json] [--cut DIR] [--model small]

Score = laughter (laugh tokens + loud non-speech bursts) + dialogue density (short turns) + questions/exclamations
+ energy dynamics, minus ads/lyrics-like segments and unnatural speech rate. Windows start and end on segment
boundaries, never overlap, and are ranked.
"""
import argparse
import json
import re
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "editor-kit"))
import ek  # noqa: E402

RISE = np.zeros(1)
DEFAULT_AVOID = r"\.com|\.co\.id|kode (promo|voucher)|diskon|sponsor|link di (deskripsi|bio)|subscribe|follow (kami|akun)"
EDGE_HEAD, EDGE_TAIL = 20.0, 75.0     # intro / outro seconds skipped by default
LAUGH_RE = re.compile(r"\b(ha){2,}h?\b|\bwk(wk)+\b|\bhe(he)+\b|\bngakak\b|\bkocak\b|\blucu\b|\bgila\b|\bbau tai\b|\bastaga\b|\bwah\b", re.I)
HAHA_RE = re.compile(r"\b(ha){2,}h?\w*", re.I)


def rms_track(audio, sr=16000, hop=0.5):
    n = int(hop * sr)
    m = len(audio) // n
    return np.sqrt((audio[:m * n].reshape(m, n) ** 2).mean(1))


def rise_track(audio, sr=16000):
    """dB above a rolling 30 s median per 0.25 s: group laughter / loud reactions stand out as +4..+15 dB."""
    from scipy.ndimage import median_filter
    hop = sr // 4
    n = len(audio) // hop
    fr = audio[:n * hop].reshape(n, hop)
    db = 20 * np.log10(np.sqrt((fr ** 2).mean(1)) + 1e-6)
    return db - median_filter(db, size=121, mode="nearest")


def audio_features(video, duration, segs):
    audio = ek.load_audio(video, 16000)
    global RISE
    RISE = rise_track(audio)
    rms = rms_track(audio)
    cover = np.zeros(len(rms), bool)
    for s in segs:
        for w in s["words"]:
            cover[int(w["s"] * 2):int(w["e"] * 2) + 1] = True
    voiced = rms[rms > 0.004]
    med = float(np.median(voiced)) if len(voiced) else 1e-3
    laugh = (rms > med * 1.25) & ~cover[:len(rms)]
    return rms, laugh, med


def score_window(segs, a, b, rms, laugh, med, avoid_re):
    ss = [s for s in segs if s["s"] >= a - 1e-3 and s["e"] <= b + 1e-3]
    if not ss:
        return None
    txt = " ".join(s["text"] for s in ss)
    dur = b - a
    nwords = sum(len(s["words"]) for s in ss)
    rate = nwords / max(dur, 1)
    reasons = []
    # laughter: tokens + loud non-speech bursts (2+ consecutive half-seconds)
    tokens = len(HAHA_RE.findall(txt)) + len(LAUGH_RE.findall(txt))
    i0, i1 = int(a * 2), int(b * 2)
    lw = laugh[i0:i1]
    bursts, run = 0, 0
    for x in lw:
        run = run + 1 if x else 0
        if run == 2:
            bursts += 1
    rr = RISE[int(a * 4):int(b * 4)]
    rise_frac = float((rr > 4).mean()) if len(rr) else 0.0
    peak = float(rr.max()) if len(rr) else 0.0
    laugh_score = tokens * 1.5 + bursts * 2.5 + rise_frac * 45 + max(0.0, peak - 6) * 0.6
    if rise_frac > 0.06:
        reasons.append(f"loud reaction {rise_frac:.0%}")
    if laugh_score:
        reasons.append(f"laughter x{tokens + bursts}")
    # dialogue: many short segments = quick back-and-forth
    short = sum(1 for s in ss if (s["e"] - s["s"]) < 1.6)
    dialog = short / max(len(ss), 1)
    if dialog > 0.45:
        reasons.append("fast banter")
    q = txt.count("?") + txt.count("!")
    if q:
        reasons.append(f"{q} ?/!")
    # energy dynamics
    r = rms[i0:i1]
    dyn = float(np.std(20 * np.log10(r + 1e-5))) if len(r) > 4 else 0.0
    score = laugh_score * 2.0 + dialog * 6 + min(q, 12) * 0.5 + dyn * 0.35
    # ads / lyrics penalty
    if avoid_re.search(txt):
        score -= 8
        reasons.append("ad-like (penalised)")
    if rate < 1.8:
        score -= 3
        reasons.append("slow speech")
    if rate > 5.2:
        score -= 3
    # repeated-token lyric / chant penalty
    toks = re.findall(r"\w+", txt.lower())
    if toks and len(set(toks)) / len(toks) < 0.35:
        score -= 4
        reasons.append("repetitive")
    # density per second so 25 s and 60 s windows compete fairly, mild length bonus up to 45 s
    return dict(start=round(a, 2), end=round(b, 2), dur=round(dur, 1), score=round(score / (dur ** 0.3) * 3.0, 2),
                reasons=reasons, text=txt[:160])


def ad_zones(segs, avoid_re, extra=()):
    """Spans around sponsor/ad talk: first hit -10 s .. last hit +35 s (hits closer than 30 s are one zone)."""
    hits = [s for s in segs if avoid_re.search(s["text"])]
    zones, cur = [], None
    for h in hits:
        if cur and h["s"] - cur[1] <= 30:
            cur[1] = h["e"]
        else:
            if cur:
                zones.append(cur)
            cur = [h["s"], h["e"]]
    if cur:
        zones.append(cur)
    return [(a - 10, b + 35) for a, b in zones] + list(extra)


def overlap(a, b, zones):
    return sum(max(0.0, min(b, z1) - max(a, z0)) for z0, z1 in zones) / max(b - a, 1e-6)


def find(segs, video, duration, lo, hi, top, avoid, exclude=()):
    rms, laugh, med = audio_features(video, duration, segs)
    avoid = f"{DEFAULT_AVOID}|{avoid}" if avoid else DEFAULT_AVOID
    avoid_re = re.compile(avoid, re.I)
    zones = ad_zones(segs, avoid_re, exclude)
    if duration > 600:                                   # skip greeting + sign-off on long videos
        zones += [(0, EDGE_HEAD), (duration - EDGE_TAIL, duration)]
    cands = []
    n = len(segs)
    for i in range(n):
        a = segs[i]["s"]
        for j in range(i, n):
            b = segs[j]["e"]
            if b - a > hi:
                break
            if b - a < lo:
                continue
            if j + 1 < n and segs[j + 1]["s"] - b < 0.25 and b - a < hi - 3:
                continue          # prefer to end at a natural pause
            if zones and overlap(a, b, zones) > 0.25:
                continue
            sc = score_window(segs, a, b, rms, laugh, med, avoid_re)
            if sc:
                cands.append(sc)
    cands.sort(key=lambda c: -c["score"])
    picked = []
    for c in cands:
        if all(c["end"] <= p["start"] - 3 or c["start"] >= p["end"] + 3 for p in picked):
            picked.append(c)
        if len(picked) >= top:
            break
    for k, p in enumerate(picked, 1):
        p["rank"] = k
    return picked


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--transcript")
    ap.add_argument("--lang", default="id")
    ap.add_argument("--model", default="small")
    ap.add_argument("--min", type=float, default=25)
    ap.add_argument("--max", type=float, default=60)
    ap.add_argument("--top", type=int, default=12)
    ap.add_argument("--exclude", default="", help="START-END[,START-END] seconds to skip (ads, intros)")
    ap.add_argument("--review", help="write a markdown with full candidate text for the final human/LLM pick")
    ap.add_argument("--avoid", default=r"diskon|sponsor|promo|beli sekarang|subscribe|link di bio|biskuit|rasa matcha|checkout")
    ap.add_argument("--out")
    ap.add_argument("--cut")
    a = ap.parse_args()
    info = ek.probe(a.video)
    segs = ek.load_transcript(a.transcript) if a.transcript else ek.transcribe(a.video, a.lang, a.model)
    segs = [s for s in segs if s["words"]]
    ex = [tuple(float(x) for x in r.split("-")) for r in a.exclude.split(",") if r.strip()]
    picks = find(segs, a.video, info["duration"], a.min, a.max, a.top, a.avoid, ex)
    out = Path(a.out) if a.out else Path(a.video).with_name(Path(a.video).stem + "_clips.json")
    out.write_text(json.dumps(picks, ensure_ascii=False, indent=1), encoding="utf-8")
    for p in picks:
        print(f"#{p['rank']} {ek.fmt_ts(p['start'], '.')[:-4]}-{ek.fmt_ts(p['end'], '.')[:-4]} ({p['dur']}s) score {p['score']} "
              f"[{', '.join(p['reasons'])}]\n    {p['text'][:110]}")
    print("JSON:", out)
    if a.review:
        L = ["# Clip candidates (pick the ones with a real setup + punchline)", ""]
        for p in picks:
            full = " ".join(x["text"] for x in segs if x["s"] >= p["start"] - 1e-3 and x["e"] <= p["end"] + 1e-3)
            L += [f"## #{p['rank']}  {p['start']}-{p['end']}s  ({p['dur']}s)  score {p['score']}  {', '.join(p['reasons'])}", "", full, ""]
        Path(a.review).write_text(chr(10).join(L), encoding="utf-8")
        print("REVIEW:", a.review)
    if a.cut:
        d = Path(a.cut)
        d.mkdir(parents=True, exist_ok=True)
        for p in picks:
            dest = d / f"clip{p['rank']:02d}_{int(p['start'])}-{int(p['end'])}.mp4"
            ek.ff(["-ss", f"{p['start']:.2f}", "-i", a.video, "-t", f"{p['dur']:.2f}", "-c:v", "libx264", "-crf", "20", "-preset", "veryfast", "-c:a", "aac", "-b:a", "160k", str(dest)])
            print("CUT:", dest)


if __name__ == "__main__":
    main()
