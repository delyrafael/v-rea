#!/usr/bin/env python
"""ek-jumpcut: remove silences (and optionally filler words) from a talking video.

  python jumpcut.py VIDEO [--out OUT] [--thresh -35] [--min-silence 0.4] [--pad 0.08] [--keep-gap 0.12]
                    [--fillers [--transcript t.json | --lang id]] [--dry-run]

Speech spans = everything not silent (silencedetect), padded and merged; fillers (eee, emm, hmm...) from word
timestamps are cut out of the spans. Rendering trims each span with 12 ms audio fades so there are no clicks.
"""
import argparse
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "editor-kit"))
import ek  # noqa: E402


def silences(path, thresh, min_sil):
    r = ek.run([ek.FFMPEG, "-hide_banner", "-nostats", "-i", str(path), "-vn", "-af",
                f"silencedetect=noise={thresh}dB:d={min_sil}", "-f", "null", "-"])
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", r.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: (-?[\d.]+)", r.stderr)]
    out = []
    for i, s in enumerate(starts):
        e = ends[i] if i < len(ends) else None
        out.append((max(0.0, s), e))
    return out


def speech_spans(dur, sil, pad, keep_gap):
    spans, cur = [], 0.0
    for s, e in sil:
        if s - cur > 0.05:
            spans.append([cur, s])
        cur = e if e is not None else dur
    if cur < dur - 0.05:
        spans.append([cur, dur])
    spans = [[max(0.0, a - pad), min(dur, b + pad)] for a, b in spans]
    merged = []
    for a, b in spans:
        if merged and a - merged[-1][1] <= keep_gap:
            merged[-1][1] = b
        else:
            merged.append([a, b])
    return merged


def cut_fillers(spans, words):
    out = []
    bad = [(w["s"], w["e"]) for w in words if re.sub(r"[^\w]", "", w["w"].lower()) in ek.FILLERS]
    for a, b in spans:
        parts = [[a, b]]
        for fs, fe in bad:
            nxt = []
            for pa, pb in parts:
                if fe <= pa or fs >= pb:
                    nxt.append([pa, pb])
                    continue
                if fs - pa > 0.15:
                    nxt.append([pa, fs])
                if pb - fe > 0.15:
                    nxt.append([fe, pb])
            parts = nxt
        out += parts
    return out


def render(src, spans, out, info):
    tmp = Path(tempfile.mkdtemp())
    lines, vs, as_ = [], [], []
    has_v = info["has_video"]
    for i, (a, b) in enumerate(spans):
        d = b - a
        if has_v:
            lines.append(f"[0:v]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS[v{i}];")
            vs.append(f"[v{i}]")
        f = min(0.012, d / 4)
        lines.append(f"[0:a]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS,afade=t=in:d={f:.3f},"
                     f"afade=t=out:st={d - f:.3f}:d={f:.3f}[a{i}];")
        as_.append(f"[a{i}]")
    n = len(spans)
    if has_v:
        lines.append("".join(f"{v}{a}" for v, a in zip(vs, as_)) + f"concat=n={n}:v=1:a=1[vo][ao]")
    else:
        lines.append("".join(as_) + f"concat=n={n}:v=0:a=1[ao]")
    script = tmp / "fc.txt"
    script.write_text("\n".join(lines), encoding="utf-8")
    cmd = ["-i", str(src), "-filter_complex_script", str(script)]
    cmd += (["-map", "[vo]", "-map", "[ao]", *ek.encode_args(19, "fast")] if has_v else ["-map", "[ao]"])
    ek.ff([*cmd, str(out)])
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--out")
    ap.add_argument("--thresh", type=float, default=-35)
    ap.add_argument("--min-silence", type=float, default=0.4)
    ap.add_argument("--pad", type=float, default=0.08)
    ap.add_argument("--keep-gap", type=float, default=0.12)
    ap.add_argument("--fillers", action="store_true")
    ap.add_argument("--transcript")
    ap.add_argument("--lang", default="id")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    src = Path(a.video)
    info = ek.probe(src)
    if not info["has_audio"]:
        sys.exit("no audio stream")
    dur = info["duration"]
    sil = silences(src, a.thresh, a.min_silence)
    spans = speech_spans(dur, sil, a.pad, a.keep_gap)
    if a.fillers:
        segs = ek.load_transcript(a.transcript) if a.transcript else ek.transcribe(src, a.lang)
        spans = cut_fillers(spans, ek.words_of(segs))
    kept = sum(b - a_ for a_, b in spans)
    print(f"silences found {len(sil)} | spans kept {len(spans)} | {dur:.2f}s -> {kept:.2f}s (removed {100 * (1 - kept / dur):.1f}%)")
    if a.dry_run or not spans:
        for x in spans[:20]:
            print(f"  keep {x[0]:.2f}-{x[1]:.2f}")
        return
    out = Path(a.out) if a.out else src.with_name(src.stem + "_jumpcut" + src.suffix)
    out.parent.mkdir(parents=True, exist_ok=True)
    render(src, spans, out, info)
    got = ek.probe(out)["duration"]
    print(f"OUT: {out} ({got:.2f}s, expected {kept:.2f}s)")
    if abs(got - kept) > 0.3:
        sys.exit("duration mismatch")


if __name__ == "__main__":
    main()
