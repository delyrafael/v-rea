#!/usr/bin/env python
"""editor-kit pipeline: long video -> finished vertical short, running the ek-* skills in order.

  python pipeline.py VIDEO --start S --end E --out-dir DIR [--name slug] [--lang id] [--jumpcut] [--no-reframe]
                     [--no-captions] [--music bed.mp3] [--vocab "Nama,Istilah"] [--fixes fixes.json]
  python pipeline.py VIDEO --find [--transcript t.json] [--top 10] [--avoid REGEX] --out-dir DIR   # only list picks

Steps: reframe (cut + 9:16) -> jumpcut (optional) -> captions burn -> audio-clean (-14 LUFS) -> qc -> clips stub JSON.
Every step is the sibling skill's own script, run as a subprocess; a failed step stops the run and says which one.
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import ek

SK = ek.KIT.parent


def script(skill, name):
    return str(SK / skill / "scripts" / name)


def step(label, cmd, ok=(0,)):
    t = time.time()
    print(f"\n### {label}", flush=True)
    r = subprocess.run([ek.PY, *[str(c) for c in cmd]], capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env={**__import__("os").environ, "KMP_DUPLICATE_LIB_OK": "TRUE", "PYTHONIOENCODING": "utf-8"})
    tail = (r.stdout or "").strip().splitlines()[-4:]
    print("\n".join("   " + x for x in tail), f"\n   ({time.time() - t:.0f}s)")
    if r.returncode not in ok:
        print((r.stderr or "")[-1200:])
        sys.exit(f"step failed: {label} (exit {r.returncode})")
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--start", type=float)
    ap.add_argument("--end", type=float)
    ap.add_argument("--name")
    ap.add_argument("--lang", default="id")
    ap.add_argument("--find", action="store_true")
    ap.add_argument("--transcript")
    ap.add_argument("--top", default="10")
    ap.add_argument("--avoid", default="")
    ap.add_argument("--jumpcut", action="store_true")
    ap.add_argument("--no-reframe", action="store_true")
    ap.add_argument("--no-captions", action="store_true")
    ap.add_argument("--music")
    ap.add_argument("--vocab", default="")
    ap.add_argument("--fixes")
    a = ap.parse_args()
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    src = Path(a.video)

    if a.find:
        cmd = [script("ek-clipper", "clipper.py"), src, "--top", a.top, "--out", out / "picks.json", "--review", out / "picks.md",
               "--lang", a.lang]
        if a.transcript:
            cmd += ["--transcript", a.transcript]
        if a.avoid:
            cmd += ["--avoid", a.avoid]
        step("find clip candidates", cmd)
        print(f"\nOpen {out / 'picks.md'}, choose, then rerun with --start/--end.")
        return
    if a.start is None or a.end is None:
        sys.exit("give --start and --end (or use --find first)")
    name = a.name or f"{src.stem}_{int(a.start)}-{int(a.end)}"
    work = out / f"_{name}"
    work.mkdir(exist_ok=True)
    cur = work / "01_reframed.mp4"
    if a.no_reframe:
        step("cut", [script("ek-reframe", "reframe.py"), src, "--out", cur, "--start", a.start, "--end", a.end, "--mode", "follow",
                     "--size", f"{ek.probe(src)['width']}x{ek.probe(src)['height']}"])
    else:
        step("reframe 9:16", [script("ek-reframe", "reframe.py"), src, "--out", cur, "--start", a.start, "--end", a.end])
    if a.jumpcut:
        nxt = work / "02_jumpcut.mp4"
        step("jump-cut silences", [script("ek-jumpcut", "jumpcut.py"), cur, "--out", nxt])
        cur = nxt
    if not a.no_captions:
        cmd = [script("ek-captions", "captions.py"), cur, "--lang", a.lang, "--burn", "--out-dir", work / "cap"]
        if a.vocab:
            cmd += ["--vocab", a.vocab]
        if a.fixes:
            cmd += ["--fixes", a.fixes]
        step("captions burn-in", cmd)
        cap = work / "cap" / f"{cur.stem}_captioned.mp4"      # exact name: older runs may have left other files
        if not cap.exists():
            sys.exit("captions step produced no video")
        cur = cap
    final = out / f"{name}.mp4"
    cmd = [script("ek-audio-clean", "audioclean.py"), cur, "--out", final]
    if a.music:
        cmd += ["--music", a.music]
    step("audio clean + loudness", cmd)
    r = step("QC", [script("ek-qc", "qc.py"), final, "--json", out / f"{name}.qc.json"], ok=(0, 1))
    stub = out / f"{name}.clips.json"
    stub.write_text(json.dumps({"source": src.stem, "source_url": "", "base_tags": [],
                                "clips": [{"id": name, "file": final.name, "hook": "", "context": "", "cta": "",
                                           "people": [], "topic_tags": []}]}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nFINAL: {final}\nQC report: {out / (name + '.qc.json')}\nCaption stub (fill hook/context/cta, then ek-social-copy build): {stub}")
    sys.exit(0 if r.returncode == 0 else 1)


if __name__ == "__main__":
    main()
