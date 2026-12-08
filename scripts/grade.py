#!/usr/bin/env python
"""V-SREA color grader: grade a specific video with a preset, a reference look, or explicit parameters.

Builds a 33^3 .cube LUT (importable in CapCut / Premiere / DaVinci / Final Cut) and, unless --lut-only,
renders the graded video with ffmpeg (lut3d + optional vignette/grain).

  python grade.py INPUT --preset warm-punchy
  python grade.py INPUT --ref REFERENCE.mp4|.jpg [--strength 0.8]
  python grade.py INPUT --params '{"temp":0.08,"contrast":0.2,"sat":-0.15,"fade":0.05}'
  python grade.py --list
  python grade.py INPUT --preset cool-dark --preview      # before/after JPG only, no render

Options: --out FILE  --start S --end E (grade only that range)  --vignette 0..1  --grain 0..40
         --lut-only  --strength 0..1 (blend between original and graded look; default 1)
         --preview-times 1,5,9 (seconds, default 3 spread frames)

Parameters (all optional, 0 = neutral): exposure (stops), contrast, sat, vibrance, temp (+ warm / - cool),
tint (+ magenta / - green), fade (lift blacks 0..0.15), highlights, shadows (+ brighter / - darker),
lift/gamma/gain as [r,g,b] multipliers, split_shadow / split_high as [r,g,b] additive tints (0..0.1),
gray (0..1 toward monochrome).
"""
import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

def _bin(name):
    """Prefer a full ffmpeg build (libx264 + all filters) over whatever a conda env ships."""
    for c in (rf"C:\ffmpeg\bin\{name}.exe", f"/usr/bin/{name}", f"/usr/local/bin/{name}"):
        if os.path.exists(c):
            return c
    return shutil.which(name) or name


FFMPEG, FFPROBE = _bin("ffmpeg"), _bin("ffprobe")

# ---------------------------------------------------------------- presets (values measured/tuned on the styles in this skill)
PRESETS = {
    "cool-dark": dict(desc="Style #3: desaturated cool dark, vignette (talking-head / podcast clips)",
                      p=dict(contrast=0.10, sat=-0.22, temp=-0.05, exposure=-0.25, gamma=[1.0, 1.0, 1.0], fade=0.0),
                      vignette=0.45, grain=6),
    "warm-punchy": dict(desc="Comedy / podcast: warm skin, boosted saturation, light S-curve",
                        p=dict(contrast=0.14, sat=0.15, vibrance=0.1, temp=0.05, exposure=0.05),
                        vignette=0.2, grain=0),
    "teal-orange": dict(desc="Cinematic split-tone: teal shadows, orange highlights",
                        p=dict(contrast=0.16, sat=0.08, split_shadow=[-0.02, 0.025, 0.04],
                               split_high=[0.045, 0.015, -0.04]),
                        vignette=0.25, grain=4),
    "clean-bright": dict(desc="Clean bright (business/tutorial): lifted exposure, neutral white, soft contrast",
                         p=dict(exposure=0.18, contrast=0.04, sat=0.06, shadows=0.08),
                         vignette=0, grain=0),
    "moody-cinematic": dict(desc="Dark, low-sat, crushed shadows, cool tint, film grain",
                            p=dict(exposure=-0.3, contrast=0.22, sat=-0.28, temp=-0.04, tint=0.01, fade=0.03),
                            vignette=0.4, grain=10),
    "vintage-fade": dict(desc="Lifted blacks, warm cast, reduced contrast and saturation",
                         p=dict(fade=0.09, contrast=-0.05, sat=-0.18, temp=0.07, tint=0.015,
                                split_shadow=[0.0, 0.015, 0.03]),
                         vignette=0.3, grain=12),
    "bleach-bypass": dict(desc="High contrast, strongly desaturated, gritty",
                          p=dict(contrast=0.32, sat=-0.45, exposure=-0.05), vignette=0.3, grain=8),
    "bw-contrast": dict(desc="Black and white, punchy contrast",
                        p=dict(gray=1.0, contrast=0.25, exposure=-0.05), vignette=0.35, grain=10),
    "neon-night": dict(desc="Magenta/cyan night look, saturated, dark",
                       p=dict(exposure=-0.2, contrast=0.18, sat=0.2, split_shadow=[0.03, -0.01, 0.06],
                              split_high=[0.05, -0.02, 0.03]),
                       vignette=0.35, grain=5),
}


# ---------------------------------------------------------------- math
def _smooth(x, a, b):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def apply_params(rgb, p):
    """rgb: (N,3) float in 0..1. Returns graded (N,3)."""
    x = rgb.astype(np.float32).copy()
    x = x * (2.0 ** p.get("exposure", 0.0))
    lift = np.array(p.get("lift", [1, 1, 1]), np.float32)
    gain = np.array(p.get("gain", [1, 1, 1]), np.float32)
    gam = np.array(p.get("gamma", [1, 1, 1]), np.float32)
    x = np.clip(x * gain, 0, None)
    x = x ** (1.0 / gam)
    x = x + (lift - 1) * (1 - x) * 0.5
    t, ti = p.get("temp", 0.0), p.get("tint", 0.0)
    x = x * np.array([1 + t, 1 - ti * 0.6, 1 - t], np.float32)
    luma = (x * [0.2126, 0.7152, 0.0722]).sum(1, keepdims=True)
    sh, hi = p.get("shadows", 0.0), p.get("highlights", 0.0)
    if sh or hi:
        x = x + sh * (1 - _smooth(luma, 0.0, 0.5)) * 0.5 + hi * _smooth(luma, 0.5, 1.0) * 0.5
    c = p.get("contrast", 0.0)
    if c:
        k = float(np.clip(c * 1.5, -0.9, 0.9))           # S-curve: steeper mids, flatter ends, endpoints fixed
        xc = np.clip(x, 0, 1)
        x = xc - k * np.sin(2 * np.pi * xc) / (2 * np.pi)
    luma = (x * [0.2126, 0.7152, 0.0722]).sum(1, keepdims=True)
    for key, w in (("split_shadow", 1 - _smooth(luma, 0.0, 0.6)), ("split_high", _smooth(luma, 0.4, 1.0))):
        if key in p:
            x = x + np.array(p[key], np.float32) * w
    sat = 1 + p.get("sat", 0.0)
    vib = p.get("vibrance", 0.0)
    if vib:
        mx, mn = x.max(1, keepdims=True), x.min(1, keepdims=True)
        cur = (mx - mn) / np.maximum(mx, 1e-4)
        sat = sat * (1 + vib * (1 - cur))
    luma = (x * [0.2126, 0.7152, 0.0722]).sum(1, keepdims=True)
    x = luma + (x - luma) * sat
    g = p.get("gray", 0.0)
    if g:
        luma = (x * [0.2126, 0.7152, 0.0722]).sum(1, keepdims=True)
        x = x * (1 - g) + luma * g
    f = p.get("fade", 0.0)
    if f:
        x = f + x * (1 - f)
    return np.clip(x, 0, 1)


QN = np.array([1, 5, 15, 30, 50, 70, 85, 95, 99], np.float32)


def sample_frames(path, n=24, size=(320, 180), start=None, end=None):
    """Return (M,3) float32 pixels 0..255 sampled from an image or video."""
    p = str(path)
    if p.lower().endswith((".jpg", ".jpeg", ".png", ".webp", ".bmp")):
        return np.asarray(Image.open(p).convert("RGB").resize(size)).reshape(-1, 3).astype(np.float32)
    dur = probe_duration(p)
    a = start or 0.0
    b = min(end, dur) if end else dur
    step = max(0.5, (b - a) / n)
    fps = 1.0 / step
    cmd = [FFMPEG, "-v", "error", "-ss", f"{a:.2f}", "-t", f"{b - a:.2f}", "-i", p,
           "-vf", f"fps={fps:.5f},scale={size[0]}:{size[1]}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    buf = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(buf, np.uint8).reshape(-1, 3).astype(np.float32)


def probe_duration(path):
    r = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True)
    return float(r.stdout.strip() or 0)


def stats(px):
    r, g, b = px[:, 0], px[:, 1], px[:, 2]
    luma = 0.2126 * r + 0.7152 * g + 0.0722 * b
    mx, mn = px.max(1), px.min(1)
    sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1), 0)
    return {"luma": round(float(luma.mean()), 1), "contrast": round(float(luma.std()), 1),
            "p5": round(float(np.percentile(luma, 5)), 1), "p95": round(float(np.percentile(luma, 95)), 1),
            "sat": round(float(sat.mean()), 3), "warmth_R-B": round(float((r - b).mean()), 1),
            "tint_G-M": round(float((g - (r + b) / 2).mean()), 1)}


def match_curves(target_px, ref_px):
    """Per-channel piecewise-linear mapping target -> reference via matched percentiles, + saturation ratio."""
    curves = []
    for c in range(3):
        tq = np.percentile(target_px[:, c], QN)
        rq = np.percentile(ref_px[:, c], QN)
        tq = np.concatenate([[0], tq, [255]])
        rq = np.concatenate([[0], rq, [255]])
        tq = np.maximum.accumulate(tq + np.arange(len(tq)) * 1e-3)
        rq = np.maximum.accumulate(rq)
        curves.append((tq / 255.0, rq / 255.0))

    def sat_of(px):
        mx, mn = px.max(1), px.min(1)
        return float(np.where(mx > 0, (mx - mn) / np.maximum(mx, 1), 0).mean())

    return curves, sat_of(ref_px) / max(sat_of(target_px), 1e-4)


def build_lut(fn, n=33):
    ax = np.linspace(0, 1, n, dtype=np.float32)
    b, g, r = np.meshgrid(ax, ax, ax, indexing="ij")           # R varies fastest in .cube
    grid = np.stack([r.ravel(), g.ravel(), b.ravel()], 1)
    return fn(grid)


def write_cube(path, lut, n=33, title="VSREA grade"):
    with open(path, "w", newline="\n") as f:
        f.write(f'TITLE "{title}"\nLUT_3D_SIZE {n}\nDOMAIN_MIN 0 0 0\nDOMAIN_MAX 1 1 1\n')
        for v in lut:
            f.write(f"{v[0]:.6f} {v[1]:.6f} {v[2]:.6f}\n")


def apply_cube_np(px01, lut, n=33):
    """Trilinear apply of lut to (N,3) 0..1 (for previews / verification)."""
    L = lut.reshape(n, n, n, 3)        # [b][g][r]
    x = np.clip(px01, 0, 1) * (n - 1)
    i0 = np.floor(x).astype(int).clip(0, n - 2)
    f = x - i0
    out = 0
    for dr in (0, 1):
        for dg in (0, 1):
            for db in (0, 1):
                w = ((f[:, 0] if dr else 1 - f[:, 0]) * (f[:, 1] if dg else 1 - f[:, 1]) *
                     (f[:, 2] if db else 1 - f[:, 2]))[:, None]
                out = out + w * L[i0[:, 2] + db, i0[:, 1] + dg, i0[:, 0] + dr]
    return out


# ---------------------------------------------------------------- main
def grab(path, t, size=(540, 960)):
    cmd = [FFMPEG, "-v", "error", "-ss", f"{t:.2f}", "-i", str(path), "-frames:v", "1",
           "-vf", f"scale={size[0]}:{size[1]}:force_original_aspect_ratio=decrease", "-f", "image2pipe",
           "-vcodec", "png", "-"]
    import io
    return Image.open(io.BytesIO(subprocess.run(cmd, capture_output=True, check=True).stdout)).convert("RGB")


def vignette_np(img, amt):
    a = np.asarray(img).astype(np.float32)
    h, w = a.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    v = 1 - amt * 0.6 * np.clip(((xx - w / 2) / (w * 0.75)) ** 2 + ((yy - h * 0.45) / (h * 0.7)) ** 2, 0, 1)
    return Image.fromarray(np.clip(a * v[..., None], 0, 255).astype(np.uint8))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input", nargs="?")
    ap.add_argument("--preset")
    ap.add_argument("--ref")
    ap.add_argument("--params")
    ap.add_argument("--strength", type=float, default=1.0)
    ap.add_argument("--out")
    ap.add_argument("--start", type=float)
    ap.add_argument("--end", type=float)
    ap.add_argument("--vignette", type=float)
    ap.add_argument("--grain", type=float)
    ap.add_argument("--lut-only", action="store_true")
    ap.add_argument("--preview", action="store_true", help="only write before/after preview JPG")
    ap.add_argument("--preview-times")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()

    if a.list:
        for k, v in PRESETS.items():
            print(f"{k:16s} {v['desc']}")
        return
    if not a.input or not (a.preset or a.ref or a.params):
        ap.error("need INPUT and one of --preset / --ref / --params")
    src = Path(a.input)
    outdir = src.parent
    tag = a.preset or ("ref-" + Path(a.ref).stem if a.ref else "custom")
    out = Path(a.out) if a.out else outdir / f"{src.stem}_graded_{tag}.mp4"
    lut_path = out.with_suffix(".cube")
    vig, grain = 0.0, 0.0

    if a.ref:
        tgt = sample_frames(src, start=a.start, end=a.end)
        ref = sample_frames(a.ref)
        curves, sat_ratio = match_curves(tgt, ref)
        print("target:", stats(tgt))
        print("ref   :", stats(ref))

        def fn(x):
            y = np.stack([np.interp(x[:, c], curves[c][0], curves[c][1]) for c in range(3)], 1).astype(np.float32)
            luma = (y * [0.2126, 0.7152, 0.0722]).sum(1, keepdims=True)
            y = luma + (y - luma) * float(np.clip(sat_ratio, 0.5, 1.6))
            return np.clip(y, 0, 1)
        vig = 0.0
    else:
        if a.preset:
            if a.preset not in PRESETS:
                ap.error(f"unknown preset {a.preset}; try --list")
            pr = PRESETS[a.preset]
            params, vig, grain = dict(pr["p"]), pr.get("vignette", 0), pr.get("grain", 0)
        else:
            params = json.loads(a.params)
        if a.params and a.preset:
            params.update(json.loads(a.params))

        def fn(x):
            return apply_params(x, params)
    if a.vignette is not None:
        vig = a.vignette
    if a.grain is not None:
        grain = a.grain

    def fn_s(x):
        y = fn(x)
        return np.clip(x + (y - x) * a.strength, 0, 1)

    lut = build_lut(fn_s)
    write_cube(lut_path, lut, title=f"VSREA {tag}")
    print("LUT:", lut_path)

    # preview: before | after at 3 times
    dur = probe_duration(src)
    ts = [float(t) for t in a.preview_times.split(",")] if a.preview_times else \
        [(a.start or 0) + ((a.end or dur) - (a.start or 0)) * k for k in (0.12, 0.5, 0.88)]
    top, bot = [], []
    for t in ts:
        im = grab(src, t)
        arr = np.asarray(im).astype(np.float32) / 255
        g = apply_cube_np(arr.reshape(-1, 3), lut).reshape(arr.shape)
        g_im = Image.fromarray((np.clip(g, 0, 1) * 255).astype(np.uint8))
        if vig:
            g_im = vignette_np(g_im, vig)
        top.append(im)
        bot.append(g_im)
    w, h = top[0].size
    sheet = Image.new("RGB", (w * len(ts), h * 2))
    for i, (u, d) in enumerate(zip(top, bot)):
        sheet.paste(u, (i * w, 0))
        sheet.paste(d, (i * w, h))
    prev = out.with_name(out.stem + "_preview.jpg")
    sheet.save(prev, quality=88)
    print("PREVIEW (top = before, bottom = after):", prev)
    if a.preview or a.lut_only:
        return

    # render
    tmp = Path(tempfile.mkdtemp())
    shutil.copy(lut_path, tmp / "g.cube")
    vf = ["lut3d=file=g.cube:interp=tetrahedral"]
    if vig:
        # ffmpeg darkens corners by cos(angle)^4; pick the angle that matches vignette_np's preview (1 - 0.6*vig)
        angle = math.acos((1 - 0.6 * min(max(vig, 0.0), 1.0)) ** 0.25)
        vf.append(f"vignette=angle={angle:.3f}:mode=forward")
    if grain:
        vf.append(f"noise=alls={grain:.0f}:allf=t")
    vf.append("format=yuv420p")
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y"]
    if a.start is not None:
        cmd += ["-ss", f"{a.start:.3f}"]
    cmd += ["-i", str(src.resolve())]
    if a.end is not None:
        cmd += ["-t", f"{a.end - (a.start or 0):.3f}"]
    cmd += ["-vf", ",".join(vf), "-c:v", "libx264", "-crf", "19", "-maxrate", "18M", "-bufsize", "36M", "-preset", "medium", "-c:a", "copy",
            "-movflags", "+faststart", str(out.resolve())]
    subprocess.run(cmd, check=True, cwd=tmp)
    shutil.rmtree(tmp, ignore_errors=True)
    print("DONE", out)


if __name__ == "__main__":
    main()
