#!/usr/bin/env python
"""ek-reframe: 16:9 -> 9:16 with face-following crop (single speaker) or split-screen (two-shot).

  python reframe.py VIDEO --out out.mp4 [--start S --end E] [--mode auto|follow|split] [--zoom 1.0]
                    [--size 1080x1920] [--cut-threshold 18] [--keep-audio/--no-audio]

auto: shots with two well separated faces of similar size become a stacked split screen (left person on top),
all other shots follow the largest face. One face position per shot (median), so framing never jitters.
"""
import argparse
import json
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "editor-kit"))
import ek  # noqa: E402

MODEL = ek.KIT / "assets" / "yunet.onnx"


def analyse(src, thr, rate, scale_w=480):
    info = ek.probe(src)
    W, H = info["width"], info["height"]
    sh = int(round(scale_w * H / W / 2) * 2)
    sx = W / scale_w
    det = cv2.FaceDetectorYN.create(str(MODEL), "", (scale_w, sh), 0.6)
    import subprocess
    p = subprocess.Popen([ek.FFMPEG, "-loglevel", "error", "-i", str(src), "-vf", f"fps={rate},scale={scale_w}:{sh}", "-f", "rawvideo",
                          "-pix_fmt", "bgr24", "-"], stdout=subprocess.PIPE)
    prev, fi, cuts, faces = None, 0, [0], {}
    fsz = scale_w * sh * 3
    while True:
        buf = p.stdout.read(fsz)
        if len(buf) < fsz:
            break
        im = np.frombuffer(buf, np.uint8).reshape(sh, scale_w, 3)
        g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY).astype(np.float32)
        if prev is not None and np.mean(np.abs(g - prev)) > thr:
            cuts.append(fi)
        prev = g
        if fi % 3 == 0:
            _, fs = det.detect(im)
            if fs is not None:
                faces[fi] = [(float(f[0] + f[2] / 2) * sx, float(f[1] + f[3] / 2) * sx, float(f[2]) * sx) for f in fs]
        fi += 1
    p.wait()
    shots = []
    for k, c0 in enumerate(cuts):
        c1 = cuts[k + 1] if k + 1 < len(cuts) else fi
        if c1 <= c0:
            continue
        fr = [(f_, v) for f_, v in faces.items() if c0 <= f_ < c1]
        best = [max(v, key=lambda z: z[2]) for _, v in fr]
        if best:
            cx, cy, fw = (float(np.median([z[i] for z in best])) for i in range(3))
        else:
            cx, cy, fw = W / 2, H * 0.4, 0.0
        pair = None
        multi = [sorted(v, key=lambda z: z[0]) for _, v in fr if len(v) >= 2]
        if fr and len(multi) >= 0.5 * len(fr):
            L = [m[0] for m in multi]
            R = [m[-1] for m in multi]
            l = [float(np.median([z[i] for z in L])) for i in range(3)]
            r = [float(np.median([z[i] for z in R])) for i in range(3)]
            if r[0] - l[0] > 0.15 * W and min(l[2], r[2]) > 0.45 * max(l[2], r[2]) and min(l[2], r[2]) > 0.03 * W:
                pair = [l, r]
        shots.append(dict(f0=c0, f1=c1, cx=cx, cy=cy, fw=fw, pair=pair, has_face=bool(best)))
    return info, shots, fi


def fit(cw, ch, W, H):
    """Shrink a crop box (same aspect) until it fits the frame: narrow sources or zoom < 1."""
    k = min(1.0, W / cw, H / ch)
    return cw * k, ch * k


def crop_follow(src, s, W, H, ow, oh, zoom):
    ch = H / zoom
    cw, ch = fit(ch * ow / oh, ch, W, H)
    cx = min(max(s["cx"], cw / 2), W - cw / 2)
    cy = H / 2 if zoom <= 1.001 else min(max(s["cy"] + ch * 0.1, ch / 2), H - ch / 2)
    x0, y0 = int(cx - cw / 2), int(cy - ch / 2)
    return cv2.resize(src[y0:y0 + int(ch), x0:x0 + int(cw)], (ow, oh), interpolation=cv2.INTER_CUBIC)


def crop_split(src, s, W, H, ow, oh, zoom):
    halves = []
    for k, (fx, fy, fw) in enumerate(s["pair"]):
        hh = min(H, max(0.35 * H, fw * 3.8)) / zoom
        hw, hh = fit(hh * ow / (oh / 2), hh, W, H)
        cx = min(max(fx, hw / 2), W - hw / 2)
        cy = min(max(fy + hh * (-0.10 if k == 0 else 0.12), hh / 2), H - hh / 2)
        x0, y0 = int(cx - hw / 2), int(cy - hh / 2)
        halves.append(cv2.resize(src[y0:y0 + int(hh), x0:x0 + int(hw)], (ow, oh // 2), interpolation=cv2.INTER_CUBIC))
    f = np.vstack(halves)
    f[oh // 2 - 2:oh // 2 + 2] = 0
    return f


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--out", required=True)
    ap.add_argument("--start", type=float)
    ap.add_argument("--end", type=float)
    ap.add_argument("--mode", default="auto", choices=["auto", "follow", "split"])
    ap.add_argument("--zoom", type=float, default=1.0)
    ap.add_argument("--size", default="1080x1920")
    ap.add_argument("--cut-threshold", type=float, default=18)
    ap.add_argument("--no-audio", action="store_true")
    a = ap.parse_args()
    ow, oh = (int(x) for x in a.size.lower().split("x"))
    tmp = Path(tempfile.mkdtemp())
    src = Path(a.video)
    first = ek.probe(src)
    # constant frame rate for every decode: variable-rate phone/screen recordings would drift against the audio
    rate = round(min(first["avg_fps"] or 30.0, 60.0), 3)
    if a.start is not None or a.end is not None:        # precise cut to an intermediate, keeps A/V in sync
        cut = tmp / "cut.mkv"
        args = []
        if a.start is not None:
            args += ["-ss", f"{a.start:.3f}"]
        args += ["-i", str(src)]
        if a.end is not None:
            args += ["-t", f"{a.end - (a.start or 0):.3f}"]
        ek.ff([*args, "-vf", f"fps={rate}", "-c:v", "libx264", "-crf", "12", "-preset", "veryfast", "-c:a", "pcm_s16le", str(cut)])
        src = cut
    info, shots, nfr = analyse(src, a.cut_threshold, rate)
    W, H = info["width"], info["height"]
    modes = {"split": sum(1 for s in shots if s["pair"]), "follow": sum(1 for s in shots if not s["pair"])}
    print(f"{nfr} frames, {len(shots)} shots, face-less shots {sum(1 for s in shots if not s['has_face'])}, layout {modes}")
    import subprocess
    p = subprocess.Popen([ek.FFMPEG, "-loglevel", "error", "-i", str(src), "-vf", f"fps={rate}", "-f", "rawvideo",
                          "-pix_fmt", "bgr24", "-"],
                         stdout=subprocess.PIPE)
    vid = tmp / "v.mp4"
    enc = subprocess.Popen([ek.FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24",
                            "-s", f"{ow}x{oh}", "-r", f"{rate}", "-i", "-", "-c:v", "libx264", "-crf", "19",
                            "-preset", "medium", "-pix_fmt", "yuv420p", str(vid)], stdin=subprocess.PIPE)
    fsz = W * H * 3
    fi, si = 0, 0
    while True:
        buf = p.stdout.read(fsz)
        if len(buf) < fsz:
            break
        while si + 1 < len(shots) and fi >= shots[si + 1]["f0"]:
            si += 1
        s = shots[si]
        f = np.frombuffer(buf, np.uint8).reshape(H, W, 3)
        if s["pair"] and a.mode in ("auto", "split"):
            out = crop_split(f, s, W, H, ow, oh, a.zoom)
        else:
            out = crop_follow(f, s, W, H, ow, oh, a.zoom)
        enc.stdin.write(out.tobytes())
        fi += 1
    p.wait()
    enc.stdin.close()
    enc.wait()
    dest = Path(a.out)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if info["has_audio"] and not a.no_audio:
        ek.ff(["-i", str(vid), "-i", str(src), "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
               "-shortest", "-movflags", "+faststart", str(dest)])
    else:
        ek.ff(["-i", str(vid), "-c", "copy", "-movflags", "+faststart", str(dest)])
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
    print("DONE", dest)


if __name__ == "__main__":
    main()
