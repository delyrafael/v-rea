#!/usr/bin/env python
"""ek-captions: transcript -> .srt + .ass (word-highlight karaoke) and optional burn-in.

  python captions.py VIDEO [--lang id] [--model small] [--vocab "Nama,Istilah"] [--fixes fixes.json]
                     [--transcript t.json] [--start S --end E] [--style karaoke|plain] [--max-words 3]
                     [--font "Arial Black"] [--size 84] [--y 0.66] [--burn] [--out-dir DIR]

Times in --transcript are ABSOLUTE source seconds; with --start/--end the output is relative to the cut.
fixes.json: {"words": {"whisperword": "FIX" or ""}, "pairs": {"mahal ini": "MAHALINI"}}
"""
import argparse
import json
import sys
import tempfile
import shutil
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "editor-kit"))
import ek  # noqa: E402

YELLOW_BGR = "&H0AD6FF&"   # #FFD60A in ASS BGR


def build_groups(words, a):
    words = ek.merge_fragments(words)
    for w in words:
        w["w"] = ek.clean_word(w["w"]).upper()
    words = [w for w in words if w["w"]]
    groups = ek.group_words(words, a.max_words, a.max_chars, 0.45)
    return groups


def ass_time(t):
    t = max(0.0, t)
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def write_srt(groups, path, rel):
    lines = []
    for i, g in enumerate(groups, 1):
        t0 = g[0]["s"] - rel
        t1 = g[-1]["e"] - rel + 0.15
        if i < len(groups):
            t1 = min(t1, groups[i][0]["s"] - rel)      # never overlap the next cue
        t1 = max(t1, t0 + 0.1)
        lines +=[str(i), f"{ek.fmt_ts(t0)} --> {ek.fmt_ts(t1)}", " ".join(w["w"] for w in g), ""]
    Path(path).write_text("\n".join(lines), encoding="utf-8")


def write_ass(groups, path, rel, W, H, a):
    mv = int(H * (1 - a.y))
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{a.font},{int(a.size * W / 1080)},&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,{max(4, int(9 * W / 1080))},{max(1, int(3 * W / 1080))},2,40,40,{mv},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = []
    for gi, g in enumerate(groups):
        gend = g[-1]["e"] - rel + 0.15
        if gi + 1 < len(groups):
            gend = min(gend, groups[gi + 1][0]["s"] - rel)
        for wi, w in enumerate(g):
            t0 = g[0]["s"] - rel if wi == 0 else w["s"] - rel
            t1 = (g[wi + 1]["s"] - rel) if wi + 1 < len(g) else gend
            if t1 <= t0:
                t1 = t0 + 0.05
            if a.style == "karaoke":
                parts = []
                for k, x in enumerate(g):
                    col = YELLOW_BGR if k == wi else "&HFFFFFF&"
                    parts.append(f"{{\\c{col}}}{x['w']}")
                txt = " ".join(parts)
                if wi == 0:
                    txt = "{\\fscx78\\fscy78\\t(0,110,\\fscx100\\fscy100)}" + txt
            else:
                txt = " ".join(x["w"] for x in g)
            ev.append(f"Dialogue: 0,{ass_time(t0)},{ass_time(t1)},Cap,,0,0,0,,{txt}")
    Path(path).write_text(head + "\n".join(ev) + "\n", encoding="utf-8-sig")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--lang", default="id")
    ap.add_argument("--model", default="small")
    ap.add_argument("--vocab", default="")
    ap.add_argument("--fixes")
    ap.add_argument("--transcript")
    ap.add_argument("--start", type=float)
    ap.add_argument("--end", type=float)
    ap.add_argument("--style", default="karaoke", choices=["karaoke", "plain"])
    ap.add_argument("--max-words", type=int, default=3)
    ap.add_argument("--max-chars", type=int, default=18)
    ap.add_argument("--font", default="Arial Black")
    ap.add_argument("--size", type=int, default=84)
    ap.add_argument("--y", type=float, default=0.66, help="caption baseline as fraction of height from the top")
    ap.add_argument("--burn", action="store_true")
    ap.add_argument("--out-dir")
    a = ap.parse_args()

    v = Path(a.video)
    info = ek.probe(v)
    out = Path(a.out_dir) if a.out_dir else v.parent
    out.mkdir(parents=True, exist_ok=True)
    stem = v.stem + (f"_{int(a.start)}-{int(a.end)}" if a.start is not None else "")
    start = a.start or 0.0
    end = a.end if a.end is not None else info["duration"] + start

    if a.transcript:
        segs = ek.load_transcript(a.transcript)
    else:
        vocab = [x.strip() for x in a.vocab.split(",") if x.strip()] or None
        segs = ek.transcribe(v, a.lang, a.model, vocab, start=a.start, end=a.end if a.start is not None else None)
    words = ek.words_of(segs, start, end)
    fx = json.load(open(a.fixes, encoding="utf-8")) if a.fixes else {}
    words = ek.apply_fixes(words, fx.get("words", {}), fx.get("pairs"))
    rel = start   # captions are written relative to the cut start (0 when no --start)
    groups = build_groups(words, a)
    if not groups:
        print("no speech found")
        sys.exit(2)
    # video geometry for ASS (burn target)
    W, H = (info["width"], info["height"]) if info["has_video"] else (1080, 1920)
    srt, ass = out / f"{stem}.srt", out / f"{stem}.ass"
    write_srt(groups, srt, rel)
    write_ass(groups, ass, rel, W, H, a)
    print(f"words {len(words)} | caption groups {len(groups)}")
    print("SRT:", srt)
    print("ASS:", ass)
    if a.burn:
        if not info["has_video"]:
            sys.exit("--burn needs a video input")
        tmp = Path(tempfile.mkdtemp())
        shutil.copy(ass, tmp / "c.ass")
        fonts = tmp / "fonts"
        fonts.mkdir()
        for f in ("ariblk.ttf", "arialbd.ttf", "impact.ttf"):
            p = Path(r"C:\Windows\Fonts") / f
            if p.exists():
                shutil.copy(p, fonts / f)
        dest = out / f"{stem}_captioned.mp4"
        cmd = []
        if a.start is not None:
            cmd += ["-ss", f"{start:.3f}"]
        cmd += ["-i", str(v.resolve())]
        if a.start is not None:
            cmd += ["-t", f"{end - start:.3f}"]
        cmd += ["-vf", "ass=c.ass:fontsdir=fonts", "-c:v", "libx264", "-crf", "19", "-preset", "medium",
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(dest.resolve())]
        ek.ff(cmd, cwd=tmp)
        shutil.rmtree(tmp, ignore_errors=True)
        print("BURNED:", dest)


if __name__ == "__main__":
    main()
