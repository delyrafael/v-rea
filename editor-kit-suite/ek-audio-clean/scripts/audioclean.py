#!/usr/bin/env python
"""ek-audio-clean: denoise + EQ + compress + two-pass loudness normalisation (+ optional music bed with ducking).

  python audioclean.py INPUT [--out OUT] [--denoise off|light|strong] [--target -14] [--tp -1.5]
                       [--music bed.mp3 --music-gain -18 --duck 10] [--highpass 80] [--no-compress]

Video streams are copied untouched. Output loudness is verified with ebur128 and printed.
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "editor-kit"))
import ek  # noqa: E402


def chain(a):
    f = []
    if a.highpass:
        f.append(f"highpass=f={a.highpass}")
    if a.denoise == "light":
        f.append("afftdn=nr=10:nf=-45:tn=1")
    elif a.denoise == "strong":
        f.append("afftdn=nr=22:nf=-40:tn=1")
        f.append("lowpass=f=14000")
    if not a.no_compress:
        f.append("acompressor=threshold=-21dB:ratio=3:attack=15:release=180:makeup=2")
    return f


def measure(path, flt, target, tp, lra=11):
    """First loudnorm pass -> JSON stats."""
    af = ",".join([*flt, f"loudnorm=I={target}:TP={tp}:LRA={lra}:print_format=json"])
    r = ek.run([ek.FFMPEG, "-hide_banner", "-nostats", "-i", str(path), "-vn", "-af", af, "-f", "null", "-"])
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", r.stderr, re.S)
    if not m:
        raise RuntimeError("loudnorm measurement failed:\n" + r.stderr[-600:])
    return json.loads(m.group(0))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("--out")
    ap.add_argument("--denoise", default="light", choices=["off", "light", "strong"])
    ap.add_argument("--target", type=float, default=-14.0)
    ap.add_argument("--tp", type=float, default=-1.5)
    ap.add_argument("--highpass", type=int, default=80)
    ap.add_argument("--no-compress", action="store_true")
    ap.add_argument("--music")
    ap.add_argument("--music-gain", type=float, default=-18.0, help="dB of the music bed before ducking")
    ap.add_argument("--duck", type=float, default=10.0, help="how hard the music ducks under speech (compression ratio)")
    a = ap.parse_args()
    src = Path(a.input)
    info = ek.probe(src)
    if not info["has_audio"]:
        sys.exit("input has no audio stream")
    out = Path(a.out) if a.out else src.with_name(src.stem + "_clean" + (src.suffix if info["has_video"] else ".wav"))
    before = ek.loudness(src)
    flt = chain(a)
    import tempfile
    tmp = Path(tempfile.mkdtemp())
    asrc, aflt = src, flt                       # audio source for the final loudness pass
    if a.music:                                 # stage 1: voice chain + ducked music bed -> temp wav (no loudnorm yet)
        voice = ",".join(flt) if flt else "anull"
        fc = (f"[0:a]{voice},asplit=2[v][sc];"
              f"[1:a]volume={a.music_gain}dB[m];"
              f"[m][sc]sidechaincompress=threshold=0.02:ratio={a.duck}:attack=20:release=350[duck];"
              f"[v][duck]amix=inputs=2:duration=first:normalize=0[aout]")
        asrc = tmp / "mix.wav"
        ek.ff(["-i", str(src), "-stream_loop", "-1", "-i", a.music, "-filter_complex", fc, "-map", "[aout]",
               "-ar", "48000", "-t", f"{info['duration']:.3f}", str(asrc)])
        aflt = []
    st = measure(asrc, aflt, a.target, a.tp)    # stage 2: two-pass linear loudnorm on what will actually be heard
    ln = (f"loudnorm=I={a.target}:TP={a.tp}:LRA=11:measured_I={st['input_i']}:measured_TP={st['input_tp']}:"
          f"measured_LRA={st['input_lra']}:measured_thresh={st['input_thresh']}:offset={st['target_offset']}:linear=true")
    cmd = ["-i", str(asrc)]
    if info["has_video"]:
        cmd += ["-i", str(src)]
    cmd += ["-af", ",".join([*aflt, ln]), "-map", "0:a"]
    if info["has_video"]:
        cmd += ["-map", "1:v", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart"]
    cmd += ["-ar", "48000"]                     # loudnorm upsamples internally; without this the output is 96 kHz
    out.parent.mkdir(parents=True, exist_ok=True)
    ek.ff([*cmd, str(out)])
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
    after = ek.loudness(out)
    print(f"before: {before}")
    print(f"after : {after}")
    ok = after and after["lufs"] is not None and abs(after["lufs"] - a.target) <= 1.0 and (after["true_peak"] or -99) <= a.tp + 0.6
    print("OUT:", out, "| target met" if ok else "| WARNING target not met")
    if not ok:
        sys.exit(3)


if __name__ == "__main__":
    main()
