#!/usr/bin/env python
"""ek-hook-lab: grade the first 3 seconds of a short video and build a hook-first version.

  python hook.py analyze VIDEO [--transcript t.json] [--lang id] [--json out.json]
  python hook.py rebuild VIDEO --punch START END [--out OUT] [--flash] [--title "TEKS"]

analyze: time to first word, words in first 3 s, silence/black at the start, cuts in the first 3 s, loudness of the
opening vs the rest, and the best punchline candidate (a short, loud, late moment) to use as a teaser. Gives a 0-100
score with concrete fixes. rebuild: teaser (START..END of the same video) + optional 3-frame white flash + full video.
"""
import argparse
import json
import re
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "editor-kit"))
import ek  # noqa: E402


def first_frames_dark(path):
    r = ek.run([ek.FFMPEG, "-hide_banner", "-nostats", "-t", "1.5", "-i", str(path), "-vf", "blackdetect=d=0.15:pix_th=0.12",
                "-an", "-f", "null", "-"])
    for s, e in re.findall(r"black_start:([\d.]+)\s+black_end:([\d.]+)", r.stderr):
        if float(s) <= 0.1:                      # only darkness that starts the video counts
            return float(e)
    return 0.0


def cuts_in(path, t0, t1, thr=0.3):
    r = ek.run([ek.FFMPEG, "-hide_banner", "-nostats", "-ss", f"{t0}", "-t", f"{t1 - t0}", "-i", str(path), "-vf",
                f"select='gt(scene,{thr})',showinfo", "-an", "-f", "null", "-"])
    return len(re.findall(r"pts_time:([\d.]+)", r.stderr))


def punch_candidates(path, segs, dur):
    """Short (<=3.2 s) late segments ranked by loudness, '?'/'!' and laughter tokens."""
    audio = ek.load_audio(path, 16000)
    out = []
    for s in segs:
        d = s["e"] - s["s"]
        if d < 0.6 or d > 3.2 or s["s"] < dur * 0.15:
            continue
        x = audio[int(s["s"] * 16000):int(s["e"] * 16000)]
        if len(x) < 800:
            continue
        db = 20 * np.log10(np.sqrt((x ** 2).mean()) + 1e-6)
        sc = db + 3 * (s["text"].count("?") + s["text"].count("!")) + 4 * len(re.findall(r"(ha){2,}", s["text"], re.I))
        out.append((sc, s))
    out.sort(key=lambda z: -z[0])
    return [dict(start=s["s"], end=s["e"], text=s["text"], score=round(float(sc), 1)) for sc, s in out[:5]]


def analyze(a):
    v = Path(a.video)
    info = ek.probe(v)
    dur = info["duration"]
    segs = ek.load_transcript(a.transcript) if a.transcript else ek.transcribe(v, a.lang)
    segs = [s for s in segs if s["words"]]
    ws = ek.words_of(segs)
    first = ws[0]["s"] if ws else None
    w3 = sum(1 for w in ws if w["s"] < 3.0)
    ld0 = ek.loudness(v, 0, 3)
    ldr = ek.loudness(v, 3, max(1.0, dur - 3))
    ncut = cuts_in(v, 0, 3)
    dark = first_frames_dark(v)
    notes, score = [], 100
    if first is None:
        notes.append("no speech detected: the hook has to be on-screen text or a sound effect")
        score -= 25
    else:
        if first > 1.0:
            score -= min(25, int((first - 1.0) * 12))
            notes.append(f"first word at {first:.2f}s: cut the dead air so speech starts by 0.5 s")
        if w3 < 5:
            score -= 15
            notes.append(f"only {w3} words in the first 3 s: open on the punchline or a question")
    if dark > 0.3:
        score -= 15
        notes.append(f"black/dark opening for {dark:.1f}s: start on a face or a motion frame")
    if ncut == 0 and dur > 20:
        score -= 8
        notes.append("no scene change in the first 3 s (caption pops and zooms are not detected): consider a punch-in or caption pop at 0.0-0.3 s")
    if ld0 and ldr and ld0["lufs"] is not None and ldr["lufs"] is not None and ld0["lufs"] < ldr["lufs"] - 4:
        score -= 10
        notes.append(f"the opening is {ldr['lufs'] - ld0['lufs']:.1f} LU quieter than the rest: start louder")
    if dur > 60:
        score -= 8
        notes.append(f"{dur:.0f}s long: clips under ~45 s usually hold retention better")
    pc = punch_candidates(v, segs, dur) if segs else []
    if pc:
        notes.append(f"teaser candidates (use with `rebuild --punch`): " +
                     "; ".join(f"{p['start']:.1f}-{p['end']:.1f}s \"{p['text'][:40]}\"" for p in pc[:3]))
    res = dict(video=str(v), duration=round(dur, 1), first_word_s=first, words_first_3s=w3, cuts_first_3s=ncut,
               dark_opening_s=round(dark, 2), loudness_first3=ld0, loudness_rest=ldr, score=max(0, score), notes=notes,
               teasers=pc)
    print(f"HOOK SCORE {res['score']}/100 | first word {first if first is None else round(first, 2)}s | {w3} words/3s | "
          f"{ncut} cuts/3s | dark {dark:.1f}s")
    for n in notes:
        print(" -", n)
    if a.json:
        Path(a.json).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return res


def rebuild(a):
    v = Path(a.video)
    info = ek.probe(v)
    out = Path(a.out) if a.out else v.with_name(v.stem + "_hookfirst.mp4")
    t0, t1 = a.punch
    tmp = Path(tempfile.mkdtemp())
    W, H, fps = info["width"], info["height"], info["fps"] or 30
    fl = []
    parts = []
    base = ["-c:v", "libx264", "-crf", "17", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-r", f"{fps:.3f}",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
    vf = f"scale={W}:{H},setsar=1"
    if a.title:
        (tmp / "title.txt").write_text(a.title, encoding="utf-8")   # via file: quotes, %, : need no escaping
        font = r"C\:/Windows/Fonts/ariblk.ttf"
        vf += (f",drawtext=fontfile='{font}':textfile=title.txt:expansion=none:fontcolor=white:fontsize={int(H * 0.04)}:borderw=6:"
               f"bordercolor=black:x=(w-text_w)/2:y=h*{a.title_y}")
    ek.ff(["-ss", f"{t0:.3f}", "-i", str(v.resolve()), "-t", f"{t1 - t0:.3f}", "-vf", vf, *base, str(tmp / "p0.mp4")], cwd=tmp)
    parts.append("p0.mp4")
    if a.flash:
        ek.ff(["-f", "lavfi", "-i", f"color=c=white:s={W}x{H}:r={fps:.3f}:d=0.1", "-f", "lavfi", "-i",
               "anullsrc=r=48000:cl=stereo", "-t", "0.1", *base, str(tmp / "p1.mp4")])
        parts.append("p1.mp4")
    ek.ff(["-i", str(v), "-vf", vf.split(",drawtext")[0], *base, str(tmp / "p2.mp4")])
    parts.append("p2.mp4")
    (tmp / "list.txt").write_text("\n".join(f"file '{p}'" for p in parts), encoding="utf-8")
    out.parent.mkdir(parents=True, exist_ok=True)
    ek.ff(["-f", "concat", "-safe", "0", "-i", str(tmp / "list.txt"), "-c", "copy", "-movflags", "+faststart", str(out.resolve())], cwd=tmp)
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
    got = ek.probe(out)["duration"]
    exp = (t1 - t0) + (0.1 if a.flash else 0) + info["duration"]
    print(f"OUT: {out} ({got:.2f}s, expected {exp:.2f}s)")
    if abs(got - exp) > 0.5:
        sys.exit("duration mismatch")


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    a1 = sp.add_parser("analyze")
    a1.add_argument("video")
    a1.add_argument("--transcript")
    a1.add_argument("--lang", default="id")
    a1.add_argument("--json")
    a2 = sp.add_parser("rebuild")
    a2.add_argument("video")
    a2.add_argument("--punch", nargs=2, type=float, required=True)
    a2.add_argument("--out")
    a2.add_argument("--flash", action="store_true")
    a2.add_argument("--title")
    a2.add_argument("--title-y", type=float, default=0.18, help="title position as fraction of height")
    a = ap.parse_args()
    analyze(a) if a.cmd == "analyze" else rebuild(a)


if __name__ == "__main__":
    main()
