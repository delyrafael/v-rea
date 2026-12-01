"""Audio: loudness/silence, Demucs stem separation (vocals vs music), VO segments,
ducking, music cuts/drops, beat grid, SFX candidates with heuristic type, J/L-cut flags."""
import os
import re
import subprocess
from pathlib import Path

import numpy as np

SR = 22050
HOP = 512


def _run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")


def _smooth(x, k):
    k = max(1, int(k))
    if k == 1 or len(x) < 2:
        return np.asarray(x, dtype=float)
    xp = np.pad(np.asarray(x, dtype=float), (k // 2, k - 1 - k // 2), mode="edge")
    return np.convolve(xp, np.ones(k) / k, mode="valid")


def _db(x):
    return 20 * np.log10(np.maximum(x, 1e-9))


def basic(video, out, duration):
    out = Path(out)
    wav = out / "audio.wav"
    _run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(video), "-vn", "-ac", "1", "-ar", str(SR), str(wav)])
    res = {"wav": str(wav)}
    r = _run(["ffmpeg", "-hide_banner", "-i", str(wav), "-af", "silencedetect=n=-40dB:d=0.25", "-f", "null", "-"])
    st = [float(x) for x in re.findall(r"silence_start: ([0-9.]+)", r.stderr)]
    en = [float(x) for x in re.findall(r"silence_end: ([0-9.]+)", r.stderr)]
    res["silences"] = [{"start": round(s, 2), "end": round(e, 2)} for s, e in zip(st, en + [duration])]
    r = _run(["ffmpeg", "-hide_banner", "-i", str(wav), "-af", "ebur128", "-f", "null", "-"])
    m = re.search(r"Integrated loudness:\s+I:\s+(-?[0-9.]+) LUFS", r.stderr)
    res["integrated_lufs"] = float(m.group(1)) if m else None
    return res


def separate(video, out):
    """htdemucs -> stem_vocals.wav / stem_music.wav (drums+bass+other) at 44.1 kHz."""
    os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
    import soundfile as sf
    import torch
    from demucs.apply import apply_model
    from demucs.pretrained import get_model
    out = Path(out)
    src = out / "audio_44k.wav"
    _run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(video), "-vn", "-ac", "2", "-ar", "44100", str(src)])
    torch.set_num_threads(max(1, os.cpu_count() or 1))
    model = get_model("htdemucs")
    model.eval()
    wav, sr = sf.read(str(src), always_2d=True, dtype="float32")
    x = torch.from_numpy(wav.T.copy())
    ref = x.mean(0)
    mu, sd = ref.mean(), ref.std() + 1e-8
    with torch.no_grad():
        y = apply_model(model, ((x - mu) / sd)[None], device="cpu", split=True, overlap=0.25, progress=False)[0]
    y = y * sd + mu
    stems = dict(zip(model.sources, y))
    music = sum(v for k, v in stems.items() if k != "vocals")
    paths = {}
    for name, sig in (("vocals", stems["vocals"]), ("music", music)):
        p = out / f"stem_{name}.wav"
        sf.write(str(p), sig.numpy().T, sr)
        paths[name] = str(p)
    src.unlink(missing_ok=True)
    return paths


def _segments(mask, t, gap=0.3, min_len=0.2):
    segs, s = [], None
    for i, v in enumerate(mask):
        if v and s is None:
            s = t[i]
        elif not v and s is not None:
            segs.append([s, t[i]])
            s = None
    if s is not None:
        segs.append([s, t[-1]])
    merged = []
    for a, b in segs:
        if merged and a - merged[-1][1] < gap:
            merged[-1][1] = b
        else:
            merged.append([a, b])
    return [(round(float(a), 2), round(float(b), 2)) for a, b in merged if b - a >= min_len]


def _foreground(y, librosa):
    """Remove the repeating part (music loops/beats) with REPET-SIM nearest-neighbour filtering;
    what is left on the music stem is mostly one-off sounds = SFX."""
    S, ph = librosa.magphase(librosa.stft(y, n_fft=2048, hop_length=HOP))
    width = int(librosa.time_to_frames(0.6, sr=SR, hop_length=HOP))
    if S.shape[1] <= 3 * width:
        return y
    Sf = np.minimum(S, librosa.decompose.nn_filter(S, aggregate=np.median, metric="cosine", width=width))
    mask = librosa.util.softmask(S - Sf, 2 * Sf, power=2)
    return librosa.istft(mask * S * ph, hop_length=HOP, length=len(y))


def _sfx_type(y, t, t_end, beats, librosa):
    i0, i1 = int(max(0, t - 0.02) * SR), int(min(len(y) / SR, max(t_end, t + 0.05) + 0.02) * SR)
    seg = y[i0:i1]
    if len(seg) < 256:
        return None
    dur = t_end - t
    n_fft = 512
    cen_t = librosa.feature.spectral_centroid(y=seg, sr=SR, n_fft=n_fft, hop_length=128)[0]
    cen = float(np.median(cen_t))
    flat = float(np.mean(librosa.feature.spectral_flatness(y=seg, n_fft=n_fft, hop_length=128)[0]))
    rms = _db(librosa.feature.rms(y=seg, frame_length=n_fft, hop_length=128)[0])
    peak_pos = float(np.argmax(rms)) / max(len(rms) - 1, 1)
    rising = len(cen_t) > 6 and cen_t[-3:].mean() > cen_t[:3].mean() * 1.3
    if dur >= 0.5 and peak_pos > 0.7 and rising:
        kind = "riser (build-up)"
    elif flat > 0.12 and dur >= 0.12:
        kind = "whoosh / swoosh (noise sweep)"
    elif dur < 0.12 and cen > 2000:
        kind = "click / pop / tick"
    elif cen < 500 and dur >= 0.15:
        kind = "boom / sub hit / bass drop"
    elif cen > 4500:
        kind = "shimmer / ding / sparkle"
    else:
        kind = "impact / hit"
    on_beat = bool(len(beats)) and float(np.min(np.abs(beats - t))) <= 0.07
    return {"type": kind, "dur_s": round(dur, 2), "centroid_hz": int(cen), "flatness": round(flat, 2),
            "peak_at": round(peak_pos, 2), "on_beat": on_beat}


def analyze(video, out, duration, cuts, visual_events, use_stems=True):
    import librosa
    res = basic(video, out, duration)
    stems = None
    if use_stems:
        try:
            stems = separate(video, out)
            res["stems"] = stems
        except Exception as e:  # keep going on mix-only analysis
            res["stems_error"] = f"{type(e).__name__}: {e}"
    mix, _ = librosa.load(res["wav"], sr=SR, mono=True)
    if not len(mix):
        return res
    if stems:
        voc, _ = librosa.load(stems["vocals"], sr=SR, mono=True)
        mus, _ = librosa.load(stems["music"], sr=SR, mono=True)
    else:
        voc, mus = None, mix

    tempo, bf = librosa.beat.beat_track(y=mus, sr=SR)
    beats = librosa.frames_to_time(bf, sr=SR)
    res["tempo_bpm"] = round(float(np.atleast_1d(tempo)[0]), 1)
    res["beats"] = [round(float(b), 2) for b in beats]
    res["cuts_on_beat"] = f"{sum(1 for c in cuts if len(beats) and np.min(np.abs(beats - c)) <= 0.08)}/{len(cuts)}"

    rt = librosa.frames_to_time(np.arange(1 + len(mix) // HOP), sr=SR, hop_length=HOP)
    mdb = _db(librosa.feature.rms(y=mus, hop_length=HOP)[0])
    rt = rt[:len(mdb)]
    res["rms_db_per_0_5s"] = [round(float(mdb[(rt >= a) & (rt < a + 0.5)].mean()), 1) if np.any((rt >= a) & (rt < a + 0.5)) else None
                              for a in np.arange(0, duration, 0.5)]

    vo_mask = np.zeros(len(mdb), bool)
    if voc is not None:
        vdb = _db(librosa.feature.rms(y=voc, hop_length=HOP)[0])[:len(mdb)]
        floor = float(np.percentile(vdb, 20))   # separation leakage level
        thr = max(-50.0, floor + 12, float(np.percentile(vdb, 95)) - 25)
        vo_mask = vdb > thr
        vo = _segments(vo_mask, rt)
        vo_mask = np.zeros(len(mdb), bool)
        for a, b in vo:
            vo_mask[(rt >= a) & (rt <= b)] = True
        res["vo_segments"] = vo
        res["vo_coverage_pct"] = round(100 * float(vo_mask.mean()), 1)
        present = mdb > -55
        if (vo_mask & present).sum() * HOP / SR > 1 and (~vo_mask & present).sum() * HOP / SR > 1:
            res["music_ducking_db"] = round(float(np.median(mdb[vo_mask & present]) - np.median(mdb[~vo_mask & present])), 1)
        res["music_present_pct"] = round(100 * float(present.mean()), 1)

    k = max(3, int(1.0 * SR / HOP))         # 1 s windows: ignore beat-level pulsing
    sm = _smooth(mdb, k)
    lag = int(0.75 * SR / HOP)
    mev, last = [], -9
    for i in range(lag, len(sm) - lag):
        a, b = sm[i - lag], sm[i + lag]
        kind = None
        if a - b > 15 and b < -50:
            kind = "music cut / stop"
        elif b - a > 10 and b > -40:
            kind = "music in / drop / hit"
        if kind and rt[i] - last > 0.6:
            mev.append({"t": round(float(rt[i]), 2), "type": kind, "delta_db": round(float(b - a), 1)})
            last = rt[i]
    res["music_events"] = mev

    fg = _foreground(mus, librosa)
    fdb = _db(librosa.feature.rms(y=fg, hop_length=HOP)[0])[:len(rt)]
    fsm = _smooth(fdb, 3)
    thr = max(float(np.percentile(fsm, 50)) + 12, float(fsm.max()) - 35, -55)
    sfx = []
    for a, b in _segments(fsm > thr, rt[:len(fsm)], gap=0.08, min_len=0.04):
        sel = (rt >= a) & (rt <= b)
        f = _sfx_type(fg, a, b, beats, librosa)
        if not f:
            continue

        def dist(e):
            return 0.0 if e["t"] <= a <= e.get("t_end", e["t"]) else min(abs(e["t"] - a), abs(e.get("t_end", e["t"]) - a))
        near = min(visual_events, key=dist, default=None)
        linked = near["label"] if near and dist(near) <= 0.15 else None
        peak = float(fsm[sel].max()) if sel.any() else float(thr)
        sfx.append({"t": a, "t_end": b, **f, "peak_db": round(peak, 1), "linked_visual": linked,
                    "score": round(peak + (6 if linked else 0), 1)})
    sfx = sorted(sorted(sfx, key=lambda x: -x["score"])[:40], key=lambda x: x["t"])
    res["sfx_candidates"] = sfx
    res["sfx_method"] = "REPET-SIM foreground of music stem (repeating music removed), threshold %.1f dB" % thr

    if voc is not None and cuts:
        def frac(a, b):
            sel = (rt >= a) & (rt <= b)
            return float(vo_mask[sel].mean()) if sel.any() else 0.0
        jl = []
        for c in cuts:
            if frac(c - 0.3, c - 0.05) > 0.6 and frac(c + 0.05, c + 0.3) > 0.6:
                jl.append({"cut": c, "type": "VO continues across cut (L/J-cut or VO over B-roll)"})
            for a, b in res["vo_segments"]:
                if c - 0.6 <= a <= c - 0.08:
                    jl.append({"cut": c, "type": f"J-cut candidate: speech starts {c - a:.2f}s before the cut"})
                if a < c - 0.3 and c + 0.08 <= b <= c + 0.6:
                    jl.append({"cut": c, "type": f"L-cut candidate: speech runs {b - c:.2f}s past the cut"})
        res["jl_cuts"] = jl
    return res
