"""Dense visual analysis: per-frame signals, transition classification, digital camera
motion (zoom/pan/rotate/shake), speed changes, freezes, and adaptive burst sheets."""
import math
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

SIG_W = 192      # width used for histogram / flow signals
BLEND_W = 96     # width of the tiny frames kept for the dissolve blend test
PAIR_W = 320     # width of frame pairs kept around discontinuities (punch-in check)


def _font(size):
    for f in ("arialbd.ttf", "arial.ttf", "DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(f, size)
        except OSError:
            continue
    return ImageFont.load_default()


def fmt_t(t):
    m, s = divmod(max(t, 0), 60)
    return f"{int(m):02d}:{s:05.2f}"


# ---------------------------------------------------------------- dense pass
def dense_pass(video, max_fps=30):
    cap = cv2.VideoCapture(str(video))
    src_fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    step = max(1, int(round(src_fps / max_fps)))
    keys = ("t", "hist_d", "pix_d", "luma", "blur", "scale", "rot", "dx", "dy", "inlier", "flow")
    S = {k: [] for k in keys}
    hists, blends, pairs = [], [], {}
    prev = prev_hist = prev_pair = None
    n = -1
    while cap.grab():
        n += 1
        if n % step:
            continue
        ok, fr = cap.retrieve()
        if not ok:
            break
        h0, w0 = fr.shape[:2]
        sm = cv2.resize(fr, (SIG_W, max(2, int(SIG_W * h0 / w0))), interpolation=cv2.INTER_AREA)
        g = cv2.cvtColor(sm, cv2.COLOR_BGR2GRAY)
        hsv = cv2.cvtColor(sm, cv2.COLOR_BGR2HSV)
        hist = cv2.calcHist([hsv], [0, 1, 2], None, [12, 8, 8], [0, 180, 0, 256, 0, 256]).flatten()
        hist /= max(hist.sum(), 1)
        pair = cv2.resize(cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY), (PAIR_W, max(2, int(PAIR_W * h0 / w0))),
                          interpolation=cv2.INTER_AREA)
        d = pd = 0.0
        s, r, mx, my, ir, fl = 1.0, 0.0, 0.0, 0.0, 1.0, 0.0
        if prev is not None:
            d = float(cv2.compareHist(prev_hist, hist, cv2.HISTCMP_BHATTACHARYYA))
            pd = float(np.abs(g.astype(np.int16) - prev.astype(np.int16)).mean() / 255)
            s, r, mx, my, ir, fl = _lk_motion(prev, g)
            if pd > 0.03 or d > 0.10:
                pairs[len(S["t"])] = (prev_pair, pair)
        for k, v in zip(keys, (n / src_fps, d, pd, float(g.mean()), float(cv2.Laplacian(g, cv2.CV_64F).var()),
                               s, r, mx, my, ir, fl)):
            S[k].append(v)
        hists.append(hist)
        blends.append(cv2.resize(g, (BLEND_W, max(2, int(BLEND_W * h0 / w0))), interpolation=cv2.INTER_AREA))
        prev, prev_hist, prev_pair = g, hist, pair
    cap.release()
    S = {k: np.asarray(v, dtype=np.float64) for k, v in S.items()}
    S.update(src_fps=src_fps, step=step, fps=src_fps / step, hists=hists, blends=blends, pairs=pairs)
    return S


def _lk_motion(a, b):
    h, w = a.shape
    pts = cv2.goodFeaturesToTrack(a, 150, 0.01, 5)
    if pts is None or len(pts) < 8:
        return 1.0, 0.0, 0.0, 0.0, 0.0, 0.0
    nxt, st, _ = cv2.calcOpticalFlowPyrLK(a, b, pts, None, winSize=(15, 15), maxLevel=3)
    ok = st.ravel() == 1
    p0, p1 = pts[ok].reshape(-1, 2), nxt[ok].reshape(-1, 2)
    if len(p0) < 8:
        return 1.0, 0.0, 0.0, 0.0, 0.0, 0.0
    M, inl = cv2.estimateAffinePartial2D(p0, p1, method=cv2.RANSAC, ransacReprojThreshold=1.5)
    fl = float(np.median(np.linalg.norm(p1 - p0, axis=1)) / w)
    if M is None:
        return 1.0, 0.0, 0.0, 0.0, 0.0, fl
    s = math.hypot(M[0, 0], M[1, 0])
    c = M @ np.array([w / 2, h / 2, 1.0])
    return (s, math.degrees(math.atan2(M[1, 0], M[0, 0])), (c[0] - w / 2) / w, (c[1] - h / 2) / h,
            float(inl.sum()) / len(pts), fl)


# ---------------------------------------------------------- transitions
def _orb_scale(a, b):
    """Same footage re-framed? -> (scale, dx, dy) else None."""
    if a is None or b is None:
        return None
    orb = cv2.ORB_create(800)
    k1, d1 = orb.detectAndCompute(a, None)
    k2, d2 = orb.detectAndCompute(b, None)
    if d1 is None or d2 is None or len(k1) < 25 or len(k2) < 25:
        return None
    m = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True).match(d1, d2)
    if len(m) < 20:
        return None
    p1 = np.float32([k1[x.queryIdx].pt for x in m])
    p2 = np.float32([k2[x.trainIdx].pt for x in m])
    M, inl = cv2.estimateAffinePartial2D(p1, p2, method=cv2.RANSAC, ransacReprojThreshold=3)
    if M is None or inl.sum() < 18 or inl.sum() / len(m) < 0.35:
        return None
    h, w = a.shape
    s = math.hypot(M[0, 0], M[1, 0])
    if not 0.5 < s < 2.5:
        return None
    c = M @ np.array([w / 2, h / 2, 1.0])
    return s, (c[0] - w / 2) / w, (c[1] - h / 2) / h


def _runs(mask):
    out, start = [], None
    for i, v in enumerate(mask):
        if v and start is None:
            start = i
        elif not v and start is not None:
            out.append((start, i - 1))
            start = None
    if start is not None:
        out.append((start, len(mask) - 1))
    return out


def _blend_ok(A, B, X):
    A, B, X = (v.astype(np.float32) for v in (A, B, X))
    D = A - B
    den = float((D * D).sum())
    if den < 1e-3:
        return None
    alpha = float(((X - B) * D).sum() / den)
    resid = X - (alpha * A + (1 - alpha) * B)
    return alpha, math.sqrt(float((resid * resid).sum()) / den)


def _dissolve_check(S, a0, b0):
    """Monotonic blend from frame a0 to b0? Robust to motion inside the incoming shot."""
    n = b0 - a0
    if n < 4:
        return None
    tests = [_blend_ok(S["blends"][a0], S["blends"][b0], S["blends"][a0 + max(1, min(n - 1, int(round(n * q))))])
             for q in (0.15, 0.3, 0.5, 0.7, 0.85)]
    if any(t is None for t in tests):
        return None
    al = [t[0] for t in tests]
    mono = all(y <= x + 0.05 for x, y in zip(al, al[1:]))
    if mono and al[0] - al[-1] > 0.5 and max(t[1] for t in tests) < 0.6 and -0.3 < al[-1] and al[0] < 1.3:
        return al, max(t[1] for t in tests)
    return None


def detect_transitions(S, sens=0.30):
    T, d, pd, lum, bl = S["t"], S["hist_d"], S["pix_d"], S["luma"], S["blur"]
    sc, dx, dy, ir = S["scale"], S["dx"], S["dy"], S["inlier"]
    fps, step, N = S["fps"], S["step"], len(T)
    W = max(3, int(fps * 0.5))
    logs = np.log(np.clip(sc, 1e-3, None))

    raw = []
    for i in range(1, N):
        lo, hi = max(1, i - W), min(N, i + W + 1)
        nd = np.r_[d[lo:i], d[i + 1:hi]]
        npd = np.r_[pd[lo:i], pd[i + 1:hi]]
        md = float(np.median(nd)) if len(nd) else 0.0
        mp = float(np.median(npd)) if len(npd) else 0.0
        hist_cut = d[i] > sens and d[i] > 2.5 * md + 0.08
        pix_cut = pd[i] > 0.05 and pd[i] > 4 * mp + 0.03 and (ir[i] < 0.35 or abs(logs[i]) > 0.04)
        if hist_cut or pix_cut:
            raw.append(i)

    events, used = [], set()

    def hist_between(a, b):
        a, b = max(0, a), min(N - 1, b)
        return float(cv2.compareHist(S["hists"][a], S["hists"][b], cv2.HISTCMP_BHATTACHARYYA))

    # flashes and dips (luma excursions), which also swallow cuts hidden inside them
    base = np.array([np.median(lum[max(0, i - int(fps)):i + int(fps) + 1]) for i in range(N)])
    for kind, mask, max_len in (("flash (white)", (lum - base > 50) & (lum > 170), 0.4),
                                ("dip to black", (lum < 18) & (base > 35), 1.5)):
        for a, b in _runs(mask):
            if (b - a + 1) / fps > max_len:
                continue
            if a == 0 and kind == "dip to black":
                kind_ = "fade in from black"
            elif b == N - 1 and kind == "dip to black":
                kind_ = "fade out to black"
            else:
                kind_ = kind
            inside = [i for i in raw if a - 2 <= i <= b + 2]
            used.update(inside)
            changes = hist_between(a - 2, b + 2) > sens * 0.7
            events.append({"t": round(T[a], 3), "t_end": round(T[b], 3), "type": kind_,
                           "frames": int((b - a + 1) * step), "boundary": bool(changes),
                           "evidence": f"luma {lum[a]:.0f} vs base {base[a]:.0f}"
                                       + ("" if changes else "; same scene before/after = flash effect, not a cut")})

    rest = [i for i in raw if i not in used]
    clusters, cur = [], []
    for i in rest:
        if cur and (T[i] - T[cur[-1]]) > 0.25:
            clusters.append(cur)
            cur = []
        cur.append(i)
    if cur:
        clusters.append(cur)

    for cl in clusters:
        if len(cl) >= 2:
            a0, b0 = max(0, cl[0] - 1), min(N - 1, cl[-1] + 1)
            changes = hist_between(a0, b0) > sens * 0.7
            contiguous = all(y - x <= 2 for x, y in zip(cl, cl[1:])) and len(cl) >= 3
            base = dict(t=round(T[a0], 3), t_end=round(T[b0], 3), frames=int((b0 - a0) * step),
                        boundary=bool(changes))
            n = b0 - a0
            outside = np.r_[bl[max(0, a0 - W):a0], bl[b0 + 1:b0 + 1 + W]]
            blur_ratio = float(bl[a0:b0 + 1].min() / max(np.median(outside), 1e-6)) if len(outside) else 1.0
            dis = _dissolve_check(S, a0, b0)
            if dis:
                kind = "cross dissolve" if blur_ratio > 0.15 else "blur dissolve"
                ev = f"frames between blend the two shots, alpha {' > '.join(f'{x:.2f}' for x in dis[0])}"
                if blur_ratio <= 0.15:
                    ev += f"; sharpness drops to x{blur_ratio:.2f}"
            elif contiguous and blur_ratio < 0.5:
                kind, ev = "blur transition (zoom/directional blur)", f"sharpness drops to x{blur_ratio:.2f} over {n} frames"
            elif contiguous:
                kind, ev = "animated transition (wipe / slide / morph?) [Inferensi]", \
                    f"{n} frames of continuous change, not a plain blend: check the burst sheet"
            else:
                kind = "glitch / stutter cut" if len(cl) >= 3 else "flash-frame / double cut"
                ev = f"{len(cl)} separate cuts in {T[cl[-1]] - T[cl[0]]:.2f}s"
            events.append({**base, "type": kind, "evidence": ev})
            continue
        i = cl[0]
        lo, hi = max(0, i - 4), min(N, i + 5)
        around = [j for j in range(lo, hi) if j != i]
        shot_blur = float(np.median(bl[max(0, i - W):min(N, i + W)])) or 1.0
        blur_drop = min(bl[j] for j in around) / shot_blur if around else 1.0
        move = max((math.hypot(dx[j], dy[j]) for j in around), default=0)
        zoomv = max((abs(logs[j]) for j in around), default=0)
        ev = {"t": round(T[i], 3), "t_end": round(T[i], 3), "frames": 1, "boundary": True}
        same = _orb_scale(*S["pairs"].get(i, (None, None)))
        if blur_drop < 0.35 and move > 0.03:
            ev.update(type="whip pan (motion blur)", evidence=f"blur x{blur_drop:.2f}, move {move:.3f}/frame")
        elif blur_drop < 0.35 and zoomv > 0.03:
            ev.update(type="zoom (blur) transition", evidence=f"blur x{blur_drop:.2f}, zoom {zoomv:.3f}/frame")
        elif same:
            s, ox, oy = same
            if abs(s - 1) > 0.03:
                ev.update(type="punch-in" if s > 1 else "punch-out",
                          scale_change=round(s, 3),
                          evidence=f"same footage re-framed: x{s:.3f} (offset {ox:+.2f},{oy:+.2f} of frame)")
            else:
                ev.update(type="jump cut (same framing)", evidence="same footage, scale ~1")
        else:
            ev.update(type="hard cut", evidence=f"hist {d[i]:.2f}, pix {pd[i]:.3f}")
        events.append(ev)

    # dissolves: gradual change, no global camera motion, middle frame = linear blend of endpoints
    cut_set = set(raw)
    noise = float(np.percentile(pd[1:], 30)) if N > 2 else 0.0
    thr = max(0.006, 2.5 * noise)
    still = (np.abs(logs) < 0.01) & (np.abs(dx) < 0.01) & (np.abs(dy) < 0.01)
    mask = (pd > thr) & (d < sens) & still
    mask[list(cut_set)] = False
    for a, b in _runs(mask):
        n = b - a + 1
        if not (0.2 * fps <= n <= 2.5 * fps):
            continue
        a0, b0 = a - 1, min(N - 1, b)
        if a0 < 0 or hist_between(a0, b0) < sens * 0.6:
            continue
        dis = _dissolve_check(S, a0, b0)
        if dis:
            events.append({"t": round(T[a0], 3), "t_end": round(T[b0], 3), "type": "cross dissolve",
                           "frames": int(n * step), "boundary": True,
                           "evidence": "frames between blend the two shots, alpha "
                                       + " > ".join(f"{x:.2f}" for x in dis[0])})
    events.sort(key=lambda e: (e["t"], -(e["t_end"] - e["t"])))
    kept = []
    for e in events:   # the same transition can be found by two detectors: keep the first/longer one
        if kept and e["t"] <= kept[-1]["t_end"] + 0.05:
            kept[-1]["t_end"] = max(kept[-1]["t_end"], e["t_end"])
            continue
        kept.append(e)
    return kept


def shots_from(events, duration):
    cuts = []
    for e in events:
        if e.get("boundary"):
            cuts.append(round((e["t"] + e["t_end"]) / 2, 3))
    cuts = sorted(c for c in set(cuts) if 0.05 < c < duration - 0.05)
    b = [0.0] + cuts + [duration]
    return cuts, [{"start": round(x, 3), "end": round(y, 3), "dur": round(y - x, 3)} for x, y in zip(b, b[1:])
                  if y - x > 0.01]


# ---------------------------------------------------------- camera motion
def _movavg(x, k):
    if len(x) < k:
        return np.asarray(x, dtype=float)
    return np.convolve(x, np.ones(k) / k, mode="same")


def easing(v):
    v = np.abs(np.asarray(v, dtype=float))
    if len(v) < 4 or v.sum() == 0:
        return "Linear (terlalu pendek untuk diukur)"
    if v.max() / max(v.mean(), 1e-9) < 1.35:
        return "Linear"
    t50 = np.searchsorted(np.cumsum(v) / v.sum(), 0.5) / (len(v) - 1)
    if t50 < 0.38:
        return "Ease-Out (cepat di awal, melambat)"
    if t50 > 0.62:
        return "Ease-In (lambat di awal, cepat di akhir)"
    return "Ease-In-Out"


def _segments(series, act_thr, min_total, fps, step, T, offset):
    """Contiguous same-sign active runs of a per-frame velocity series."""
    v = _movavg(series, 3)
    out = []
    gap = max(2, int(0.2 * fps))
    for sign in (1, -1):
        runs = []
        for a, b in _runs(sign * v > act_thr):
            if runs and a - runs[-1][1] <= gap:   # bridge short tracking dropouts
                runs[-1] = (runs[-1][0], b)
            else:
                runs.append((a, b))
        for a, b in runs:
            tot = float(np.sum(series[a:b + 1]))
            if abs(tot) >= min_total and b - a >= 2:
                out.append((a + offset, b + offset, tot, easing(series[a:b + 1])))
    return out


def camera_motion(S, shots, events):
    T, fps, step = S["t"], S["fps"], S["step"]
    logs = np.log(np.clip(S["scale"], 1e-3, None))
    dx, dy, rot, ir, fl, pd = S["dx"], S["dy"], S["rot"], S["inlier"], S["flow"], S["pix_d"]
    busy = np.zeros(len(T), bool)
    for e in events:
        busy[(T >= e["t"] - 0.05) & (T <= e["t_end"] + 0.05)] = True
    moves, speed, freezes, shot_info = [], [], [], []
    for si, sh in enumerate(shots):
        idx = np.where((T > sh["start"] + 0.02) & (T < sh["end"] - 0.02) & ~busy)[0]
        if len(idx) < 4:
            shot_info.append({"shot": si})
            continue
        rel = ir[idx] >= 0.25
        L = np.where(rel, logs[idx], 0)
        X = np.where(rel, dx[idx], 0)
        Y = np.where(rel, dy[idx], 0)
        R = np.where(rel, rot[idx], 0)
        o = idx[0]
        for a, b, tot, ez in _segments(L, 0.0015, math.log(1.03), fps, step, T, o):
            moves.append({"shot": si, "type": "zoom in" if tot > 0 else "zoom out", "t": round(T[a], 2),
                          "t_end": round(T[b], 2), "frames": int((b - a + 1) * step),
                          "from_pct": 100, "to_pct": round(100 * math.exp(tot)), "easing": ez})
        for ser, axis in ((X, "x"), (Y, "y")):
            for a, b, tot, ez in _segments(ser, 0.002, 0.04, fps, step, T, o):
                name = ("pan right" if tot < 0 else "pan left") if axis == "x" else ("tilt down" if tot < 0 else "tilt up")
                moves.append({"shot": si, "type": f"{name} (content moves {'+' if tot > 0 else '-'}{axis})",
                              "t": round(T[a], 2), "t_end": round(T[b], 2), "frames": int((b - a + 1) * step),
                              "amount_pct_frame": round(abs(tot) * 100, 1), "easing": ez})
        for a, b, tot, ez in _segments(R, 0.08, 2.0, fps, step, T, o):
            moves.append({"shot": si, "type": "rotate", "t": round(T[a], 2), "t_end": round(T[b], 2),
                          "frames": int((b - a + 1) * step), "degrees": round(tot, 1), "easing": ez})
        hx, hy = X - _movavg(X, 7), Y - _movavg(Y, 7)
        jitter = math.hypot(float(np.std(hx)), float(np.std(hy)))
        zc = float(np.mean(np.diff(np.sign(hx)) != 0)) if len(hx) > 2 else 0
        info = {"shot": si, "zoom_total_pct": round(100 * math.exp(float(L.sum()))),
                "tracking_reliable_pct": round(100 * float(rel.mean()))}
        dominant = math.hypot(float(np.mean(X)), float(np.mean(Y)))
        if jitter > 0.004 and zc > 0.25 and dominant < jitter:
            info["shake"] = {"intensity_pct_frame": round(jitter * 100, 2), "zero_cross_rate": round(zc, 2)}
            moves.append({"shot": si, "type": "camera shake", "t": round(T[idx[0]], 2), "t_end": round(T[idx[-1]], 2),
                          "frames": int(len(idx) * step), "intensity_pct_frame": round(jitter * 100, 2),
                          "easing": "-"})
        shot_info.append(info)

        F = fl[idx]
        win = max(3, int(0.3 * fps))
        if len(F) > 2 * win:
            sm = np.array([np.median(F[max(0, k - win):k + win]) for k in range(len(F))])
            hi, lo = sm.max(), sm.min()
            if lo > 0.0015 and hi / lo > 3:
                k = int(np.argmax(np.abs(np.diff(sm))))
                speed.append({"shot": si, "t": round(T[idx[k]], 2), "ratio": round(hi / lo, 1),
                              "note": "motion speed changes x%.1f inside one shot: speed ramp? [Inferensi]" % (hi / lo)})
        P = pd[idx]
        for a, b in _runs(P < 0.0015):
            if (b - a + 1) / fps >= 0.5 and P.mean() > 0.004:
                freezes.append({"shot": si, "t": round(T[idx[a]], 2), "t_end": round(T[idx[b]], 2),
                                "note": "frame hold / freeze frame"})
        if step == 1 and len(P) > 10:
            dup = P < 0.0008
            if 0.3 < dup.mean() < 0.7 and np.mean(dup[1:] != dup[:-1]) > 0.6:
                speed.append({"shot": si, "t": round(T[idx[0]], 2), "ratio": 0.5,
                              "note": "alternating duplicate frames: ~50% slow motion (frame duplication)"})
    moves.sort(key=lambda m: m["t"])
    return moves, speed, freezes, shot_info


# ---------------------------------------------------------- adaptive bursts
def make_bursts(video, events, out, duration, burst_fps=12, max_bursts=30):
    d = Path(out) / "bursts"
    d.mkdir(parents=True, exist_ok=True)
    for old in d.glob("*.jpg"):
        old.unlink()
    wins = []
    for e in events:
        s = max(0.0, e["t"] - e.get("pre", 0.35))
        en = min(duration, max(e.get("t_end", e["t"]), e["t"]) + e.get("post", 0.45))
        en = min(en, s + 2.0)
        wins.append([s, en, e.get("priority", 1), [e["label"]], e["t"]])
    wins.sort(key=lambda w: w[0])
    merged = []
    for w in wins:
        if merged and w[0] <= merged[-1][1] and w[1] - merged[-1][0] <= 2.4:
            m = merged[-1]
            m[1] = max(m[1], w[1])
            m[2] = max(m[2], w[2])
            m[3] += [x for x in w[3] if x not in m[3]]
        else:
            merged.append(w)
    if len(merged) > max_bursts:
        keep = sorted(merged, key=lambda w: (-w[2], w[0]))[:max_bursts]
        merged = sorted(keep, key=lambda w: w[0])

    cap = cv2.VideoCapture(str(video))
    src_fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    font, small = _font(18), _font(15)
    res = []
    for bi, (s, en, pr, labels, anchor) in enumerate(merged):
        cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, int(s * src_fps) - 1))
        pos = int(cap.get(cv2.CAP_PROP_POS_FRAMES))
        frames, target, n = [], s, pos
        while n / src_fps <= en + 1e-6:
            ok, fr = cap.read()
            if not ok:
                break
            t = n / src_fps
            n += 1
            if t + 0.5 / src_fps >= target:
                frames.append((t, fr))
                target += 1 / burst_fps
        if not frames:
            continue
        h0, w0 = frames[0][1].shape[:2]
        tw = 200 if h0 > w0 else 300
        th = int(tw * h0 / w0)
        cols = 6
        rows = math.ceil(len(frames) / cols)
        head = 34
        sheet = Image.new("RGB", (cols * (tw + 4) + 4, head + rows * (th + 4) + 4), (18, 18, 18))
        dr = ImageDraw.Draw(sheet)
        dr.text((8, 7), f"{fmt_t(s)}-{fmt_t(en)} @ {burst_fps} fps | " + " + ".join(labels)[:150],
                fill=(255, 220, 0), font=font)
        anchor_k = int(np.argmin([abs(t - anchor) for t, _ in frames]))
        for k, (t, fr) in enumerate(frames):
            img = Image.fromarray(cv2.cvtColor(cv2.resize(fr, (tw, th), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGB))
            x, y = 4 + (k % cols) * (tw + 4), head + 4 + (k // cols) * (th + 4)
            sheet.paste(img, (x, y))
            rel = int(round((t - anchor) * src_fps))
            lab = f"{fmt_t(t)}  f{rel:+d}"
            bb = dr.textbbox((x + 3, y + 3), lab, font=small)
            dr.rectangle([bb[0] - 2, bb[1] - 2, bb[2] + 2, bb[3] + 2], fill=(0, 0, 0))
            dr.text((x + 3, y + 3), lab, fill=(255, 80, 80) if k == anchor_k else (255, 255, 255), font=small)
        slug = labels[0].split(" ")[0].replace("/", "-").replace(":", "")[:14]
        p = d / f"burst_{bi + 1:02d}_{s:07.2f}s_{slug}.jpg"
        sheet.save(p, quality=85)
        res.append({"path": str(p), "from": round(s, 2), "to": round(en, 2), "labels": labels})
    cap.release()
    return res
