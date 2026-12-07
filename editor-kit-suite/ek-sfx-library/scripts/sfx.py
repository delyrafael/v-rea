#!/usr/bin/env python
"""ek-sfx-library: procedural SFX pack, catalog/search, and extraction from V-SREA analyses.

  python sfx.py gen OUT_DIR                       # synthesise the starter pack (wav 48 kHz mono, original, royalty-free)
  python sfx.py index DIR [--json catalog.json]   # measure duration/peak/rms/centroid/attack + guess a type
  python sfx.py search catalog.json --type boom [--max-dur 1.5]
  python sfx.py extract ANALYSIS_DIR OUT_DIR [--top 12]   # cut sfx_candidates out of a V-SREA analysis.json + audio.wav

Extracted clips come from someone else's video: use them only as reference / for private study, not in published edits.
"""
import argparse
import json
import re
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

SR = 48000
RNG = np.random.default_rng(7)


def t(d):
    return np.arange(int(d * SR)) / SR


def env(x, a=0.002, r=None):
    n = len(x)
    e = np.ones(n)
    na = max(1, int(a * SR))
    e[:na] = np.linspace(0, 1, na)
    nr = int((r if r else (n / SR) * 0.5) * SR)
    nr = min(nr, n)
    e[-nr:] *= np.linspace(1, 0, nr) ** 2
    return x * e


def lp(x, fc):
    a = np.exp(-2 * np.pi * fc / SR)
    y = np.zeros_like(x)
    s = 0.0
    for i, v in enumerate(x):
        s = (1 - a) * v + a * s
        y[i] = s
    return y


def norm(x, peak=0.89):
    return x / (np.max(np.abs(x)) + 1e-9) * peak


def sweep(f0, f1, d):
    tt = t(d)
    ph = 2 * np.pi * (f0 * tt + (f1 - f0) * tt ** 2 / (2 * d))
    return np.sin(ph)


def boom():
    x = np.sin(2 * np.pi * (55 * t(1.4) + 40 * (1 - np.exp(-t(1.4) * 8)) / 8 * 0)) * np.exp(-t(1.4) * 3.2)
    x = sweep(120, 38, 1.4) * np.exp(-t(1.4) * 3.0) + 0.5 * lp(RNG.normal(size=int(1.4 * SR)), 300) * np.exp(-t(1.4) * 6)
    return norm(env(x, 0.001, 0.4))


def pop():
    x = sweep(900, 250, 0.12) * np.exp(-t(0.12) * 35)
    return norm(env(x, 0.0005, 0.03))


def whoosh():
    n = RNG.normal(size=int(0.7 * SR))
    f = lp(n, 2500) - lp(n, 300)
    sw = np.sin(np.pi * np.linspace(0, 1, len(f))) ** 2
    return norm(f * sw)


def ding():
    tt = t(1.2)
    x = sum(a * np.sin(2 * np.pi * f * tt) * np.exp(-tt * d) for f, a, d in [(1760, 1, 3.5), (2637, .5, 5), (3520, .25, 7)])
    return norm(env(x, 0.001, 0.5))


def bonk():
    tt = t(0.35)
    x = np.sin(2 * np.pi * 220 * tt * np.exp(-tt * 4)) * np.exp(-tt * 14) + 0.2 * lp(RNG.normal(size=len(tt)), 3000) * np.exp(-tt * 60)
    return norm(env(x, 0.0005, 0.1))


def click():
    n = int(0.03 * SR)
    x = RNG.normal(size=n) * np.exp(-t(0.03) * 220)
    x = x - lp(x, 400)
    return norm(x)


def impact():
    tt = t(0.9)
    x = (sweep(200, 45, 0.9) * np.exp(-tt * 6) + 0.7 * RNG.normal(size=len(tt)) * np.exp(-tt * 40) +
         0.4 * lp(RNG.normal(size=len(tt)), 600) * np.exp(-tt * 10))
    return norm(env(x, 0.0005, 0.3))


def shimmer():
    tt = t(1.6)
    x = sum(np.sin(2 * np.pi * f * tt + RNG.uniform(0, 6)) * (0.6 + 0.4 * np.sin(2 * np.pi * RNG.uniform(3, 7) * tt)) for f in (2093, 2793, 3322, 4186, 5274))
    return norm(env(x * np.sin(np.pi * tt / 1.6) ** 0.6, 0.02, 0.6))


def flash():
    tt = t(0.45)
    x = (RNG.normal(size=len(tt)) * np.exp(-tt * 14)) * 0.6 + np.sin(2 * np.pi * 3000 * tt) * np.exp(-tt * 30) * 0.5
    return norm(env(x, 0.0005, 0.15))


def riser():
    tt = t(2.0)
    x = sweep(150, 3000, 2.0) * (tt / 2.0) ** 1.5 + lp(RNG.normal(size=len(tt)), 4000) * (tt / 2.0) ** 2 * 0.5
    return norm(x * np.minimum(1, (2.0 - tt) * 30 + 0.05))


def typewriter():
    out = np.zeros(int(1.6 * SR))
    c = click()
    for k in range(7):
        s = int((0.05 + k * 0.205) * SR)
        out[s:s + len(c)] += c * (0.8 + 0.2 * RNG.random())
    return norm(out)


PACK = dict(boom=boom, pop=pop, whoosh=whoosh, ding=ding, bonk=bonk, click=click, impact=impact, shimmer=shimmer,
            flash=flash, riser=riser, typewriter=typewriter)


def features(x, sr):
    n = len(x)
    rms = float(np.sqrt((x ** 2).mean()) + 1e-12)
    pk = float(np.abs(x).max())
    S = np.abs(np.fft.rfft(x * np.hanning(n))) ** 2
    f = np.fft.rfftfreq(n, 1 / sr)
    cen = float((f * S).sum() / (S.sum() + 1e-12))
    flat = float(np.exp(np.log(S[(f > 100)] + 1e-12).mean()) / (S[f > 100].mean() + 1e-12))
    hop = int(0.01 * sr)
    e = np.array([np.sqrt((x[i:i + hop] ** 2).mean()) for i in range(0, n - hop, hop)]) if n > hop else np.array([rms])
    att = float(np.argmax(e > 0.5 * e.max()) * 0.01)
    on = int(((e[1:] > 0.35 * e.max()) & (e[:-1] <= 0.35 * e.max())).sum()) if len(e) > 1 else 1
    peak_t = float(np.argmax(e) * 0.01)
    rise = float(peak_t / (n / sr))
    return dict(duration=round(n / sr, 3), peak_db=round(20 * np.log10(pk + 1e-12), 1), rms_db=round(20 * np.log10(rms), 1),
                centroid_hz=round(cen), flatness=round(flat, 5), attack_s=round(att, 3), onsets=on, peak_pos=round(rise, 2))


def guess(m):
    d, c, o, fl, pp = m["duration"], m["centroid_hz"], m["onsets"], m["flatness"], m["peak_pos"]
    if o >= 5 and d < 2.5 and c > 1500:
        return "typewriter"
    if d < 0.08:
        return "click"
    if pp > 0.6 and d >= 1.2:
        return "riser"
    if c < 500 and d >= 1.1:
        return "boom"
    if c < 500 and d >= 0.5:
        return "impact"
    if d < 0.3 and c < 1200:
        return "pop"
    if d < 0.5 and c < 1500:
        return "bonk"
    if fl > 0.08 and d < 1.3 and pp < 0.3 and c > 1500:
        return "flash"
    if fl > 0.02 and c > 800 and pp >= 0.15:
        return "whoosh"
    if c > 1500 and fl < 0.01:
        return "shimmer" if pp >= 0.2 else "ding"
    return "other"


def cmd_gen(a):
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for k, fn in PACK.items():
        sf.write(out / f"{k}.wav", fn().astype(np.float32), SR, subtype="PCM_16")
    print("wrote", len(PACK), "files to", out)


def load_mono(p):
    x, sr = sf.read(p, always_2d=True)
    return x.mean(1), sr


def cmd_index(a):
    d = Path(a.dir)
    cat = []
    for p in sorted(list(d.glob("*.wav")) + list(d.glob("*.mp3")) + list(d.glob("*.flac"))):
        try:
            x, sr = load_mono(p)
        except Exception as e:
            print("skip", p.name, e)
            continue
        m = features(x, sr)
        m.update(file=p.name, path=str(p), type_guess=guess(m))
        cat.append(m)
        print(f"{p.name:24s} {m['type_guess']:10s} dur {m['duration']:.2f}s cen {m['centroid_hz']}Hz onsets {m['onsets']}")
    out = Path(a.json) if a.json else d / "catalog.json"
    out.write_text(json.dumps(cat, indent=1), encoding="utf-8")
    print("catalog:", out, len(cat), "items")


def cmd_search(a):
    cat = json.loads(Path(a.catalog).read_text(encoding="utf-8"))
    r = [c for c in cat if (not a.type or c.get("type_guess") == a.type or a.type in c["file"].lower())
         and (a.max_dur is None or c["duration"] <= a.max_dur)]
    for c in r:
        print(f"{c['file']:28s} {c['type_guess']:10s} {c['duration']:.2f}s {c['path']}")
    print(len(r), "matches")
    return 0 if r else 1


def cmd_extract(a):
    d = Path(a.analysis)
    if not (d / "analysis.json").exists():
        sys.exit(f"{d / 'analysis.json'} not found (point at a V-SREA output folder)")
    an = json.loads((d / "analysis.json").read_text(encoding="utf-8"))
    cands = an.get("audio", {}).get("sfx_candidates", [])
    wav = d / "audio.wav"
    if not cands or not wav.exists():
        sys.exit("analysis.json has no audio.sfx_candidates or audio.wav is missing")
    x, sr = load_mono(wav)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    cands = sorted(cands, key=lambda c: -c.get("score", 0))[:a.top]
    meta = []
    for i, c in enumerate(cands, 1):
        s0 = max(0, int((c["t"] - 0.03) * sr))
        s1 = min(len(x), int((max(c.get("t_end", c["t"] + 0.3), c["t"] + 0.12) + 0.08) * sr))
        seg = x[s0:s1].copy()
        if len(seg) < sr * 0.05:
            continue
        seg *= np.minimum(1, np.linspace(0, 1, len(seg)) * len(seg) / (0.005 * sr))
        seg *= np.minimum(1, np.linspace(1, 0, len(seg)) * len(seg) / (0.03 * sr))
        seg = seg / (np.abs(seg).max() + 1e-9) * 0.89
        slug = re.sub(r"[^a-z0-9]+", "-", str(c.get("type", "sfx")).lower()).strip("-")[:24] or "sfx"
        name = f"{i:02d}_{slug}_{c['t']:.2f}s.wav"
        sf.write(out / name, seg.astype(np.float32), sr, subtype="PCM_16")
        m = features(seg, sr)
        meta.append(dict(file=name, at_s=c["t"], vsrea_type=c.get("type"), our_guess=guess(m), score=c.get("score"), **m))
    (out / "extracted.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    for m in meta:
        print(f"{m['file']:34s} vsrea={m['vsrea_type']!s:10s} guess={m['our_guess']:10s} {m['duration']:.2f}s")
    print("extracted", len(meta), "->", out)


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    g = sp.add_parser("gen"); g.add_argument("out")
    i = sp.add_parser("index"); i.add_argument("dir"); i.add_argument("--json")
    s = sp.add_parser("search"); s.add_argument("catalog"); s.add_argument("--type"); s.add_argument("--max-dur", type=float)
    e = sp.add_parser("extract"); e.add_argument("analysis"); e.add_argument("out"); e.add_argument("--top", type=int, default=12)
    a = ap.parse_args()
    r = dict(gen=cmd_gen, index=cmd_index, search=cmd_search, extract=cmd_extract)[a.cmd](a)
    sys.exit(r or 0)


if __name__ == "__main__":
    main()
