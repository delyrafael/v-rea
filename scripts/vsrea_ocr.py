"""On-screen text tracking with RapidOCR: what text appears, when, where, how big, which colors."""
import os
import re
from collections import Counter
from difflib import SequenceMatcher

import cv2
import numpy as np


def _norm(s):
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", "", s.lower())).strip()


def _iou(a, b):
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, x1 - x0) * max(0, y1 - y0)
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / u if u > 0 else 0


def _hex(bgr):
    b, g, r = (int(round(float(v))) for v in bgr)
    return f"#{r:02x}{g:02x}{b:02x}"


def _colors(img, box):
    h, w = img.shape[:2]
    x0, y0, x1, y1 = int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h)
    if x1 - x0 < 6 or y1 - y0 < 6:
        return None
    crop = img[y0:y1, x0:x1].reshape(-1, 3).astype(np.float32)
    ring = np.concatenate([img[y0, x0:x1], img[y1 - 1, x0:x1], img[y0:y1, x0], img[y0:y1, x1 - 1]]).astype(np.float32)
    bg = np.median(ring, axis=0)
    k = 3 if len(crop) >= 30 else 1
    _, lab, cen = cv2.kmeans(crop, k, None, (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, 1.0), 2,
                             cv2.KMEANS_PP_CENTERS)
    share = np.bincount(lab.ravel(), minlength=k) / len(lab)
    cands = [(np.linalg.norm(cen[i] - bg), i) for i in range(k) if share[i] >= 0.08]
    fill = cen[max(cands)[1]] if cands else cen[0]
    return {"fill": _hex(fill), "bg": _hex(bg),
            "clusters": [{"hex": _hex(cen[i]), "share": round(float(share[i]), 2)} for i in np.argsort(-share)]}


def _refine_in(cap, src_fps, tr, dt):
    """Frame-accurate text-in time + in-animation length, by watching the text box region
    change between the last sample without the text and the first sample with it."""
    t1 = tr["start"]
    t0 = max(0.0, t1 - dt)
    f0, f1 = int(round(t0 * src_fps)), int(round(t1 * src_fps))
    if f1 - f0 < 2:
        tr["in_frame_exact"] = False
        return
    cap.set(cv2.CAP_PROP_POS_FRAMES, f0)
    crops = []
    x0, y0, x1, y1 = tr["box"]
    for _ in range(f1 - f0 + 1):
        ok, fr = cap.read()
        if not ok:
            break
        h, w = fr.shape[:2]
        c = fr[int(y0 * h):max(int(y1 * h), int(y0 * h) + 2), int(x0 * w):max(int(x1 * w), int(x0 * w) + 2)]
        crops.append(cv2.resize(c, (96, 24), interpolation=cv2.INTER_AREA).astype(np.float32))
    if len(crops) < 3:
        return
    final = crops[-1]
    dist = np.array([float(np.abs(c - final).mean()) for c in crops])
    if dist[0] < 4:           # the box already looked like this: text was there (or region static)
        tr["in_frame_exact"] = False
        return
    start_k = int(np.argmax(dist < dist[0] * 0.8))   # first frame that moved toward the final look
    done_k = int(np.argmax(dist < max(dist[0] * 0.1, 2.0)))
    tr["start"] = (f0 + start_k) / src_fps
    tr["in_anim_frames"] = max(1, done_k - start_k + 1)
    tr["in_frame_exact"] = True


def ocr_track(video, duration, fps_sample=2.0, max_samples=240, long_side=1280, min_score=0.6):
    os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
    from rapidocr_onnxruntime import RapidOCR
    eng = RapidOCR()
    dt = max(1.0 / fps_sample, duration / max_samples)
    cap = cv2.VideoCapture(str(video))
    src_fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    targets = list(np.arange(0, duration, dt))
    tracks, active = [], []
    last_small, last_items = None, []
    n, k = -1, 0
    fh = fw = 0
    while k < len(targets) and cap.grab():
        n += 1
        t = n / src_fps
        if t + 0.5 / src_fps < targets[k]:
            continue
        while k < len(targets) and targets[k] <= t + 0.5 / src_fps:
            k += 1
        ok, fr = cap.retrieve()
        if not ok:
            break
        fh, fw = fr.shape[:2]
        sc = min(1.0, long_side / max(fh, fw))
        img = cv2.resize(fr, (int(fw * sc), int(fh * sc)), interpolation=cv2.INTER_AREA) if sc < 1 else fr
        small = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (64, 64))
        if last_small is not None and float(np.abs(small.astype(int) - last_small.astype(int)).mean()) < 1.5:
            items = last_items
        else:
            res, _ = eng(img)
            ih, iw = img.shape[:2]
            items = []
            for box, text, score in res or []:
                if float(score) < min_score or len(_norm(text)) < 2:
                    continue
                xs, ys = [p[0] for p in box], [p[1] for p in box]
                items.append((text.strip(), (min(xs) / iw, min(ys) / ih, max(xs) / iw, max(ys) / ih), img))
            last_items = items
        last_small = small
        seen = []
        for text, box, im in items:
            nt = _norm(text)
            hit = next((tr for tr in active if tr not in seen and _iou(tr["box"], box) > 0.3
                        and SequenceMatcher(None, tr["norm"], nt).ratio() > 0.75), None)
            if hit:
                hit["end"] = t + dt
                seen.append(hit)
            else:
                tr = {"text": text, "norm": nt, "start": t, "end": t + dt, "box": box, "colors": _colors(im, box)}
                active.append(tr)
                seen.append(tr)
        tracks += [tr for tr in active if tr not in seen]
        active = [tr for tr in active if tr in seen]
    tracks += active
    for tr in tracks:
        _refine_in(cap, src_fps, tr, dt)
    cap.release()

    events = []
    for tr in sorted(tracks, key=lambda x: x["start"]):
        x0, y0, x1, y1 = tr["box"]
        cy = (y0 + y1) / 2
        letters = [c for c in tr["text"] if c.isalpha()]
        events.append({
            "text": tr["text"], "start": round(tr["start"], 2), "end": round(min(tr["end"], duration), 2),
            "dur": round(min(tr["end"], duration) - tr["start"], 2),
            "box_pct": [round(v * 100, 1) for v in tr["box"]],
            "box_height_pct": round((y1 - y0) * 100, 1),
            "zone": "top" if cy < 0.33 else "middle" if cy < 0.66 else "bottom",
            "words": len(tr["text"].split()),
            "uppercase": bool(letters) and sum(c.isupper() for c in letters) / len(letters) > 0.8,
            "colors": tr["colors"],
            "in_frame_exact": tr.get("in_frame_exact", False),
            "in_anim_frames": tr.get("in_anim_frames"),
        })
    stats = {}
    if events:
        stats = {
            "events": len(events),
            "sample_step_s": round(dt, 2),
            "median_on_screen_s": round(float(np.median([e["dur"] for e in events])), 2),
            "mean_words": round(float(np.mean([e["words"] for e in events])), 1),
            "uppercase_ratio": round(float(np.mean([e["uppercase"] for e in events])), 2),
            "zones": dict(Counter(e["zone"] for e in events)),
            "median_box_height_pct": round(float(np.median([e["box_height_pct"] for e in events])), 1),
            "top_fill_colors": Counter(e["colors"]["fill"] for e in events if e["colors"]).most_common(4),
            "text_coverage_pct": round(100 * _coverage(events, duration), 1),
        }
    return {"events": events, "stats": stats}


def _coverage(events, duration):
    iv = sorted((e["start"], e["end"]) for e in events)
    tot, cs, ce = 0.0, None, None
    for s, e in iv:
        if cs is None or s > ce:
            if cs is not None:
                tot += ce - cs
            cs, ce = s, e
        else:
            ce = max(ce, e)
    if cs is not None:
        tot += ce - cs
    return tot / max(duration, 1e-6)
