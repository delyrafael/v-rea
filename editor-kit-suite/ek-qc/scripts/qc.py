#!/usr/bin/env python
"""ek-qc: pre-upload checks for a short vertical video -> PASS / WARN / FAIL per check.

  python qc.py VIDEO [VIDEO...] [--profile tiktok|reels|shorts] [--captions captions.txt] [--json out.json]

Checks: container/codec (h264+aac, yuv420p), resolution 9:16 >=720x1280, fps, duration window, file size,
integrated loudness (-14 +-1.5 LUFS) and true peak (<= -1 dBTP), black frames, frozen frames, silent opening/ending,
long mid-clip silence, audio/video length mismatch. Exit code 0 = no FAIL, 1 = at least one FAIL.
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "editor-kit"))
import ek  # noqa: E402

PROFILES = {"tiktok": (5, 600, 287), "reels": (3, 180, 250), "shorts": (3, 180, 250)}   # min s, max s, max MB-ish (shorts 3min)


def vf_scan(path, vf):
    return ek.run([ek.FFMPEG, "-hide_banner", "-nostats", "-i", str(path), "-vf", vf, "-an", "-f", "null", "-"]).stderr


def check(path, prof):
    res = []
    add = lambda name, lvl, msg: res.append((name, lvl, msg))
    try:
        i = ek.probe(path)
    except Exception as e:
        return [("readable", "FAIL", "cannot read file: " + str(e).strip().splitlines()[-1][:120])]
    if not i["has_video"]:
        return [("video stream", "FAIL", "no video stream")]
    dur = i["duration"]
    lo, hi, mb = PROFILES[prof]
    add("codec", "PASS" if i["vcodec"] == "h264" and i["acodec"] == "aac" and i["pix_fmt"] == "yuv420p" else "WARN",
        f"{i['vcodec']}/{i['acodec']}/{i['pix_fmt']} (h264/aac/yuv420p is the safe upload format)")
    W, H = i["width"], i["height"]
    ok_ratio = abs(W / H - 9 / 16) < 0.01
    add("resolution", "PASS" if ok_ratio and W >= 720 else ("WARN" if ok_ratio else "FAIL"),
        f"{W}x{H} ({'9:16' if ok_ratio else 'not 9:16'})")
    add("fps", "PASS" if 24 <= (i["fps"] or 0) <= 61 else "WARN", f"{i['fps']:.2f} fps")
    add("duration", "PASS" if lo <= dur <= hi else "FAIL", f"{dur:.1f}s (allowed {lo}-{hi}s for {prof})")
    if dur > 60 and prof != "youtube":
        add("length advice", "WARN", f"{dur:.0f}s: under ~45 s tends to retain better")
    mbs = i["size"] / 1e6
    add("file size", "PASS" if mbs <= mb else "FAIL", f"{mbs:.1f} MB")
    if not i["has_audio"]:
        add("audio", "FAIL", "no audio stream")
        return res
    ld = ek.loudness(path)
    if ld and ld["lufs"] is not None:
        l, tp = ld["lufs"], ld["true_peak"]
        add("loudness", "PASS" if abs(l + 14) <= 1.5 else ("WARN" if abs(l + 14) <= 3 else "FAIL"), f"{l:.1f} LUFS (target -14)")
        add("true peak", "PASS" if tp is not None and tp <= -1.0 else "WARN", f"{tp} dBTP (<= -1)")
    sil = ek.run([ek.FFMPEG, "-hide_banner", "-nostats", "-i", str(path), "-vn", "-af", "silencedetect=noise=-45dB:d=0.7",
                  "-f", "null", "-"]).stderr
    st = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", sil)]
    en = [float(x) for x in re.findall(r"silence_end: (-?[\d.]+)", sil)]
    spans = [(s, en[k] if k < len(en) else dur) for k, s in enumerate(st)]
    if any(s < 0.3 for s, e in spans):
        add("silent opening", "WARN", "silence in the first second hurts the hook")
    if any(e > dur - 0.2 and s < dur - 1.5 for s, e in spans):
        add("silent ending", "WARN", f"silent for the last {dur - max(s for s, e in spans if e > dur - 0.2):.1f}s: trim it")
    mid = [(s, e) for s, e in spans if s > 0.3 and e < dur - 0.2 and e - s > 1.5]
    if mid:
        add("mid silence", "WARN", "silence >1.5 s at " + ", ".join(f"{s:.1f}s" for s, e in mid[:3]))
    blk = re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", vf_scan(path, "blackdetect=d=0.3:pix_th=0.1"))
    bl = [(float(a), float(b)) for a, b in blk]
    add("black frames", "PASS" if not bl else "FAIL", "none" if not bl else "black at " + ", ".join(f"{a:.1f}-{b:.1f}s" for a, b in bl[:3]))
    fz = re.findall(r"freeze_start: ([\d.]+)", vf_scan(path, "freezedetect=n=-60dB:d=2"))
    add("frozen video", "PASS" if not fz else "WARN", "none" if not fz else "frozen for 2s+ at " + ", ".join(fz[:3]) + "s")
    r = ek.run([ek.FFPROBE, "-v", "error", "-show_entries", "stream=codec_type,duration", "-of", "csv=p=0", str(path)]).stdout
    d = {}
    for ln in r.split():
        p = ln.split(",")
        if len(p) == 2 and p[1] not in ("N/A", ""):
            d[p[0]] = float(p[1])
    if "video" in d and "audio" in d and abs(d["video"] - d["audio"]) > 0.25:
        add("A/V length", "WARN", f"video {d['video']:.2f}s vs audio {d['audio']:.2f}s")
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("videos", nargs="+")
    ap.add_argument("--profile", default="tiktok", choices=list(PROFILES))
    ap.add_argument("--json")
    a = ap.parse_args()
    allr, worst = {}, 0
    for v in a.videos:
        rs = check(Path(v), a.profile)
        allr[v] = rs
        lv = [r[1] for r in rs]
        status = "FAIL" if "FAIL" in lv else ("WARN" if "WARN" in lv else "PASS")
        worst = max(worst, 1 if status == "FAIL" else 0)
        print(f"\n== {Path(v).name}: {status}")
        for n, l, m in rs:
            if l != "PASS":
                print(f"  {l:4s} {n}: {m}")
        print(f"  ({sum(1 for x in lv if x == 'PASS')}/{len(lv)} checks pass)")
    if a.json:
        Path(a.json).write_text(json.dumps({k: [dict(check=n, level=l, detail=m) for n, l, m in v] for k, v in allr.items()},
                                           ensure_ascii=False, indent=1), encoding="utf-8")
    sys.exit(worst)


if __name__ == "__main__":
    main()
