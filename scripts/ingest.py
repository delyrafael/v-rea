"""V-SREA ingestion: turn a reference video (file or URL) into measurable evidence.

Outputs in --out:
  source.<ext>            downloaded video (URL input only)
  sheets/sheet_NN_*.jpg   overview contact sheets, 1 frame per --interval s, red border = cut
  bursts/burst_NN_*.jpg   adaptive dense sampling (12 fps) around transitions, text-in, camera moves
  cuts/cut_NNN_<t>s.jpg   first frame of every shot (720 px, for typography)
  audio.wav               mono 22.05 kHz mix
  stem_vocals.wav / stem_music.wav   Demucs separation (unless --no-stems)
  analysis.json           everything measured
  summary.md              LLM/human digest of analysis.json (read this first)

Usage:
  python ingest.py <video-or-url> --out <dir> [--interval 0.5] [--scene 0.30]
         [--no-ocr] [--ocr-fps 2] [--no-stems] [--max-bursts 30] [--burst-fps 12]
         [--transcribe] [--model small] [--lang id]
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vsrea_audio  # noqa: E402
import vsrea_ocr  # noqa: E402
import vsrea_video  # noqa: E402


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", **kw)


def fmt_t(t):
    m, s = divmod(t, 60)
    return f"{int(m):02d}:{s:05.2f}"


def download(url, out):
    tmpl = str(out / "source.%(ext)s")
    r = run([sys.executable, "-m", "yt_dlp", "-f", "b[height<=1080][acodec!=none][vcodec!=none]/bv*[height<=1080]+ba/b[height<=1080]/b",
             "--merge-output-format", "mp4", "--no-playlist", "-o", tmpl, url])
    files = [p for p in out.glob("source.*") if p.suffix not in (".part", ".ytdl")]
    if r.returncode != 0 or not files:
        sys.exit(f"yt-dlp failed:\n{r.stderr[-2000:]}")
    return files[0]


def probe(video):
    r = run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(video)])
    if r.returncode != 0:
        sys.exit(f"ffprobe failed: {r.stderr}")
    d = json.loads(r.stdout)
    v = next((s for s in d["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in d["streams"] if s["codec_type"] == "audio"), None)
    if v is None:
        sys.exit("No video stream found.")
    num, den = (v.get("avg_frame_rate") or "0/1").split("/")
    fps = float(num) / float(den) if float(den) else 0.0
    w, h = int(v["width"]), int(v["height"])
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        rot = int(sd.get("rotation", 0) or 0)
    if abs(rot) in (90, 270):
        w, h = h, w
    return {
        "duration": float(d["format"].get("duration") or v.get("duration") or 0),
        "fps": round(fps, 3),
        "width": w,
        "height": h,
        "aspect": _aspect(w, h),
        "video_codec": v.get("codec_name"),
        "has_audio": a is not None,
        "audio_codec": a.get("codec_name") if a else None,
        "sample_rate": int(a["sample_rate"]) if a and a.get("sample_rate") else None,
    }


def _aspect(w, h):
    for name, r in (("9:16", 9 / 16), ("16:9", 16 / 9), ("1:1", 1.0), ("4:5", 4 / 5), ("4:3", 4 / 3), ("21:9", 21 / 9)):
        if abs(w / h - r) < 0.03:
            return name
    return f"{w}:{h}"


def extract_frames(video, out, interval):
    d = out / "_frames"
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(video), "-vf",
         f"fps=1/{interval},scale=360:-2", "-q:v", "3", str(d / "f_%05d.jpg")])
    frames = sorted(d.glob("f_*.jpg"))
    return [(i * interval, p) for i, p in enumerate(frames)]


def extract_cut_frames(video, out, shots):
    d = out / "cuts"
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    paths = []
    for i, s in enumerate(shots):
        t = s["start"] + 0.08 if i else 0.0
        p = d / f"cut_{i:03d}_{t:07.2f}s.jpg"
        run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(video),
             "-frames:v", "1", "-vf", "scale=720:-2", "-q:v", "2", str(p)])
        if p.exists():
            paths.append(str(p))
    return paths


def _font(size):
    for f in ("arialbd.ttf", "arial.ttf", "DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(f, size)
        except OSError:
            continue
    return ImageFont.load_default()


def contact_sheets(frames, cuts, interval, out, cols, rows):
    d = out / "sheets"
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    if not frames:
        return []
    tw, th = Image.open(frames[0][1]).size
    font = _font(max(14, tw // 14))
    per = cols * rows
    sheets = []
    for sidx in range(0, len(frames), per):
        chunk = frames[sidx:sidx + per]
        sheet = Image.new("RGB", (cols * (tw + 6) + 6, rows * (th + 6) + 6), (20, 20, 20))
        for k, (t, p) in enumerate(chunk):
            img = Image.open(p).convert("RGB")
            x, y = 6 + (k % cols) * (tw + 6), 6 + (k // cols) * (th + 6)
            # fps filter samples the nearest frame, so allow ~half a frame of slack after t
            has_cut = any(t - interval + 0.05 < c <= t + 0.05 for c in cuts)
            if has_cut:
                ImageDraw.Draw(sheet).rectangle([x - 4, y - 4, x + tw + 3, y + th + 3], outline=(255, 40, 40), width=4)
            sheet.paste(img, (x, y))
            dr = ImageDraw.Draw(sheet)
            label = fmt_t(t) + ("  CUT" if has_cut else "")
            bbox = dr.textbbox((x + 4, y + 4), label, font=font)
            dr.rectangle([bbox[0] - 3, bbox[1] - 3, bbox[2] + 3, bbox[3] + 3], fill=(0, 0, 0))
            dr.text((x + 4, y + 4), label, fill=(255, 230, 0) if has_cut else (255, 255, 255), font=font)
        p = d / f"sheet_{len(sheets) + 1:02d}_{fmt_t(chunk[0][0]).replace(':', 'm')}.jpg"
        sheet.save(p, quality=85)
        sheets.append({"path": str(p), "from": round(chunk[0][0], 2), "to": round(chunk[-1][0], 2)})
    return sheets


def color_stats(paths):
    arr = np.concatenate([np.asarray(Image.open(p).convert("RGB").resize((160, 90))).reshape(-1, 3)
                          for p in paths]).astype(np.float32)
    r, g, b = arr[:, 0], arr[:, 1], arr[:, 2]
    luma = 0.2126 * r + 0.7152 * g + 0.0722 * b
    mx, mn = arr.max(1), arr.min(1)
    sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1), 0)
    q = Image.fromarray(arr.reshape(-1, 160, 3).astype(np.uint8)).quantize(colors=6, method=Image.Quantize.MEDIANCUT)
    pal = q.getpalette()[:18]
    counts = sorted(q.getcolors(), reverse=True)
    palette = [{"hex": "#%02x%02x%02x" % tuple(pal[i * 3:i * 3 + 3]), "share": round(c / len(arr), 3)}
               for c, i in counts]
    return {
        "mean_luma": round(float(luma.mean()), 1),
        "contrast_luma_std": round(float(luma.std()), 1),
        "shadows_p5": round(float(np.percentile(luma, 5)), 1),
        "highlights_p95": round(float(np.percentile(luma, 95)), 1),
        "mean_saturation": round(float(sat.mean()), 3),
        "warmth_r_minus_b": round(float((r - b).mean()), 1),
        "green_magenta_tint": round(float((g - (r + b) / 2).mean()), 1),
        "palette": palette,
    }


def transcribe(wav, model, lang):
    os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
    try:
        import whisper
    except ImportError:
        return {"error": "openai-whisper not installed"}
    m = whisper.load_model(model)
    r = m.transcribe(str(wav), language=lang, word_timestamps=True, fp16=False)
    segs = []
    for s in r["segments"]:
        words = s.get("words") or []
        segs.append({"start": round(s["start"], 2), "end": round(s["end"], 2), "text": s["text"].strip(),
                     "wps": round(len(words) / max(s["end"] - s["start"], 0.01), 2)})
    return {"language": r.get("language"), "segments": segs}


def _tbl(headers, rows):
    out = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    out += ["| " + " | ".join(str(c).replace("|", "/") for c in r) + " |" for r in rows]
    return out


def _move_amount(mv):
    if "to_pct" in mv:
        return f"{mv['from_pct']}% -> {mv['to_pct']}%"
    if "amount_pct_frame" in mv:
        return f"{mv['amount_pct_frame']}% of frame"
    if "degrees" in mv:
        return f"{mv['degrees']} deg"
    return f"{mv.get('intensity_pct_frame')}% jitter"


def write_summary(out, a):
    m = a["meta"]
    L = [f"# V-SREA evidence: {Path(a['source']).name}", "",
         f"- Duration {m['duration']:.2f}s | {m['width']}x{m['height']} ({m['aspect']}) | {m['fps']} fps | "
         f"audio: {'yes' if m['has_audio'] else 'NO'} | dense analysis at {a['analysis_fps']:.1f} fps",
         f"- Shots: {len(a['shots'])} | ASL {a['asl']:.2f}s | median {a['median_shot']:.2f}s | shortest "
         f"{min(s['dur'] for s in a['shots']):.2f}s | cuts in hook 0-3s: {a['hook_cuts']} | "
         f"cuts/min {a['cuts_per_min']:.1f}",
         f"- Transition mix: {a['transition_mix']}", ""]

    L += ["## Transitions (classified)", ""]
    L += _tbl(["t", "type", "frames", "scene change", "evidence"],
              [(fmt_t(e["t"]) + ("" if e["t_end"] == e["t"] else "-" + fmt_t(e["t_end"])), e["type"], e["frames"],
                "yes" if e["boundary"] else "no", e.get("evidence", "")) for e in a["transitions"]])

    L += ["", "## Shots", ""]
    info = {s["shot"]: s for s in a["shot_motion"]}
    L += _tbl(["#", "start", "end", "dur", "net zoom", "frame"],
              [(i, fmt_t(s["start"]), fmt_t(s["end"]), f"{s['dur']:.2f}s",
                f"{info.get(i, {}).get('zoom_total_pct', '-')}%",
                Path(a["cut_frames"][i]).name if i < len(a["cut_frames"]) else "")
               for i, s in enumerate(a["shots"])])

    L += ["", "## Digital camera motion (within shots)", ""]
    if a["camera_moves"]:
        L += _tbl(["shot", "t", "move", "amount", "frames", "easing"],
                  [(mv["shot"], f"{fmt_t(mv['t'])}-{fmt_t(mv['t_end'])}", mv["type"], _move_amount(mv),
                    mv["frames"], mv["easing"]) for mv in a["camera_moves"]])
    else:
        L.append("- none measured (static framing or tracking unreliable: check bursts)")
    for s in a["speed_events"]:
        L.append(f"- speed: {fmt_t(s['t'])} shot {s['shot']}: {s['note']}")
    for f in a["freezes"]:
        L.append(f"- freeze: {fmt_t(f['t'])}-{fmt_t(f['t_end'])} shot {f['shot']}: {f['note']}")

    o = a.get("ocr")
    if o is not None:
        L += ["", "## On-screen text (OCR)", ""]
        if o.get("stats"):
            st = o["stats"]
            L.append(f"- {st['events']} text events (sampled every {st['sample_step_s']}s, start time +-that) | "
                     f"text on screen {st['text_coverage_pct']}% of runtime | median {st['median_on_screen_s']}s "
                     f"on screen | {st['mean_words']} words/event | UPPERCASE {st['uppercase_ratio']:.0%} | "
                     f"zones {st['zones']} | median box height {st['median_box_height_pct']}% of frame | "
                     f"fills {st['top_fill_colors']}")
            L += [""] + _tbl(["start", "end", "in-anim", "text", "zone", "box h%", "box x0,y0,x1,y1 %", "fill / edge"],
                             [(fmt_t(e["start"]) + ("" if e.get("in_frame_exact") else " ~"), fmt_t(e["end"]),
                               f"{e['in_anim_frames']} f" if e.get("in_anim_frames") else "?",
                               e["text"][:60], e["zone"], e["box_height_pct"],
                               ",".join(str(v) for v in e["box_pct"]),
                               f"{e['colors']['fill']} / {e['colors']['bg']}" if e["colors"] else "-")
                              for e in o["events"][:150]])
        else:
            L.append("- no text detected")
    elif a.get("ocr_error"):
        L += ["", f"## On-screen text: OCR failed ({a['ocr_error']})"]

    c = a["color"]
    L += ["", "## Color (all sampled frames)", "",
          f"- mean luma {c['mean_luma']} / contrast std {c['contrast_luma_std']} / p5 {c['shadows_p5']} / "
          f"p95 {c['highlights_p95']} (0-255)",
          f"- mean saturation {c['mean_saturation']} | warmth R-B {c['warmth_r_minus_b']} (+ warm, - cool) | "
          f"tint G-RB {c['green_magenta_tint']} (+ green, - magenta)",
          "- palette: " + ", ".join(f"{p['hex']} ({p['share']:.0%})" for p in c["palette"])]

    au = a.get("audio")
    if au:
        L += ["", "## Audio (measured; Claude cannot listen: SFX identity is a heuristic [Inferensi])", "",
              f"- loudness {au.get('integrated_lufs')} LUFS | music tempo {au.get('tempo_bpm')} BPM | "
              f"cuts on beat (+-80ms) {au.get('cuts_on_beat')}"]
        if au.get("stems"):
            L.append(f"- stems: {au['stems']} | VO coverage {au.get('vo_coverage_pct')}% | music present "
                     f"{au.get('music_present_pct')}% | music ducking under VO {au.get('music_ducking_db', 'n/a')} dB")
            L.append(f"- VO segments: {au.get('vo_segments')}")
        elif au.get("stems_error"):
            L.append(f"- stem separation failed: {au['stems_error']} (mix-only analysis)")
        L.append(f"- music events: {au.get('music_events')}")
        L.append(f"- silences: {au.get('silences')}")
        if au.get("jl_cuts"):
            L.append("- J/L-cuts: " + "; ".join(f"{fmt_t(j['cut'])} {j['type']}" for j in au["jl_cuts"]))
        if au.get("sfx_candidates"):
            L += ["", "### SFX candidates (music/FX stem)", ""]
            L += _tbl(["t", "type guess", "dur", "centroid Hz", "on beat", "linked visual"],
                      [(fmt_t(s["t"]), s["type"], s["dur_s"], s["centroid_hz"], "yes" if s["on_beat"] else "",
                        s["linked_visual"] or "") for s in au["sfx_candidates"]])
        L.append(f"- music RMS dB per 0.5s: {au.get('rms_db_per_0_5s')}")

    tr = a.get("transcript")
    if tr and tr.get("segments"):
        L += ["", f"## Transcript ({tr.get('language')})", ""]
        L += [f"- [{fmt_t(s['start'])}-{fmt_t(s['end'])}] ({s['wps']} w/s) {s['text']}" for s in tr["segments"]]

    L += ["", "## Burst sheets (dense frames around events: read these for animation/transition detail)", ""]
    L += [f"- {b['path']}  ({fmt_t(b['from'])}-{fmt_t(b['to'])}: {' + '.join(b['labels'])})" for b in a["bursts"]]
    L += ["", "## Overview contact sheets", ""]
    L += [f"- {s['path']}  ({fmt_t(s['from'])} - {fmt_t(s['to'])})" for s in a["sheets"]]
    (out / "summary.md").write_text("\n".join(L), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("--out", required=True)
    ap.add_argument("--interval", type=float, default=0.5)
    ap.add_argument("--scene", type=float, default=0.30)
    ap.add_argument("--cols", type=int, default=4)
    ap.add_argument("--rows", type=int, default=3)
    ap.add_argument("--no-ocr", action="store_true")
    ap.add_argument("--ocr-fps", type=float, default=2.0)
    ap.add_argument("--no-stems", action="store_true")
    ap.add_argument("--max-bursts", type=int, default=30)
    ap.add_argument("--burst-fps", type=int, default=12)
    ap.add_argument("--transcribe", action="store_true")
    ap.add_argument("--model", default="small")
    ap.add_argument("--lang", default=None)
    args = ap.parse_args()
    os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")

    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    video = download(args.input, out) if re.match(r"https?://", args.input) else Path(args.input).resolve()
    if not video.exists():
        sys.exit(f"Not found: {video}")

    meta = probe(video)
    dur = meta["duration"]
    interval = args.interval if dur <= 120 else max(args.interval, round(dur / 240, 2))
    print(f"[1/7] probe: {dur:.1f}s {meta['width']}x{meta['height']} audio={meta['has_audio']}", flush=True)

    S = vsrea_video.dense_pass(video, max_fps=30 if dur <= 180 else 15)
    transitions = vsrea_video.detect_transitions(S, args.scene)
    cuts, shots = vsrea_video.shots_from(transitions, dur)
    moves, speed, freezes, shot_motion = vsrea_video.camera_motion(S, shots, transitions)
    durs = [s["dur"] for s in shots]
    mix = {}
    for e in transitions:
        mix[e["type"]] = mix.get(e["type"], 0) + 1
    print(f"[2/7] dense pass @ {S['fps']:.1f} fps: {len(shots)} shots, {len(transitions)} transitions, "
          f"{len(moves)} camera moves", flush=True)

    ocr, ocr_err = None, None
    if not args.no_ocr:
        try:
            ocr = vsrea_ocr.ocr_track(video, dur, fps_sample=args.ocr_fps)
            print(f"[3/7] OCR: {len(ocr['events'])} text events", flush=True)
        except Exception as e:
            ocr_err = f"{type(e).__name__}: {e}"
            print(f"[3/7] OCR failed: {ocr_err}", flush=True)

    vis = [{"t": e["t"], "label": e["type"]} for e in transitions]
    vis += [{"t": e["start"], "label": "text-in: " + e["text"][:20]} for e in (ocr or {}).get("events", [])]
    vis += [{"t": mv["t"], "label": mv["type"]} for mv in moves]
    audio = None
    if meta["has_audio"]:
        audio = vsrea_audio.analyze(video, out, dur, cuts, vis, use_stems=not args.no_stems)
        print(f"[4/7] audio: stems={'yes' if audio.get('stems') else 'no'}, "
              f"{len(audio.get('sfx_candidates', []))} SFX candidates", flush=True)
    else:
        print("[4/7] no audio stream: audio pillar must be [Asumsi Rekomendasi]", flush=True)

    frames = extract_frames(video, out, interval)
    sheets = contact_sheets(frames, cuts, interval, out, args.cols, args.rows)
    cut_frames = extract_cut_frames(video, out, shots)
    color = color_stats([p for _, p in frames[:: max(1, len(frames) // 40)]])
    shutil.rmtree(out / "_frames", ignore_errors=True)
    print(f"[5/7] {len(sheets)} overview sheets, {len(cut_frames)} shot frames", flush=True)

    bev = [{"t": e["t"], "t_end": e["t_end"], "label": e["type"], "priority": 3} for e in transitions]
    bev += [{"t": e["start"], "label": "text-in", "priority": 2,
             "pre": 0.3 if e.get("in_frame_exact") else 0.7, "post": 0.4}
            for e in (ocr or {}).get("events", [])]
    bev += [{"t": mv["t"], "t_end": mv["t_end"], "label": mv["type"], "priority": 2, "pre": 0.15, "post": 0.15}
            for mv in moves if mv["type"] != "camera shake"]
    bev += [{"t": s["t"], "label": "speed change", "priority": 1} for s in speed]
    bursts = vsrea_video.make_bursts(video, bev, out, dur, args.burst_fps, args.max_bursts)
    print(f"[6/7] {len(bursts)} burst sheets", flush=True)

    analysis = {
        "source": str(video), "meta": meta, "interval": interval, "scene_threshold": args.scene,
        "analysis_fps": S["fps"], "shots": shots, "asl": float(np.mean(durs)), "median_shot": float(np.median(durs)),
        "hook_cuts": sum(1 for c in cuts if c <= 3.0), "cuts_per_min": len(cuts) / max(dur, 1) * 60,
        "transitions": transitions, "transition_mix": mix, "camera_moves": moves, "speed_events": speed,
        "freezes": freezes, "shot_motion": shot_motion, "ocr": ocr, "ocr_error": ocr_err,
        "cut_frames": cut_frames, "sheets": sheets, "bursts": bursts, "color": color, "audio": audio,
    }
    if audio and args.transcribe:
        src = (audio.get("stems") or {}).get("vocals") or audio["wav"]
        analysis["transcript"] = transcribe(src, args.model, args.lang)
        print("[6b] transcript done", flush=True)

    (out / "analysis.json").write_text(json.dumps(analysis, indent=2, ensure_ascii=False, default=str),
                                       encoding="utf-8")
    write_summary(out, analysis)
    print(f"[7/7] done -> {out / 'summary.md'}", flush=True)


if __name__ == "__main__":
    main()
