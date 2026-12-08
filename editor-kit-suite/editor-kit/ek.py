"""editor-kit core: shared helpers for every ek-* skill (ffmpeg, probing, transcription, loudness, captions grouping).

Import from any skill script:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "editor-kit")); import ek
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
KIT = Path(__file__).resolve().parent
SKILLS = KIT.parent


def _bin(name):
    for c in (rf"C:\ffmpeg\bin\{name}.exe", f"/usr/bin/{name}", f"/usr/local/bin/{name}", f"/opt/homebrew/bin/{name}"):
        if os.path.exists(c):
            return c
    return shutil.which(name) or name


FFMPEG, FFPROBE = _bin("ffmpeg"), _bin("ffprobe")
PY = sys.executable
FILLERS = {"eee", "eh", "ehm", "emm", "em", "hmm", "mmm", "aaa", "uh", "um", "anu", "aa", "ee", "hm"}


def run(cmd, check=True, **kw):
    kw.setdefault("capture_output", True)
    kw.setdefault("text", True)
    kw.setdefault("encoding", "utf-8")
    kw.setdefault("errors", "replace")
    r = subprocess.run([str(c) for c in cmd], **kw)
    if check and r.returncode != 0:
        raise RuntimeError(f"command failed ({r.returncode}): {' '.join(str(c) for c in cmd[:6])}...\n{(r.stderr or '')[-1500:]}")
    return r


def ff(args, check=True, **kw):
    return run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", *args], check=check, **kw)


def probe(path):
    r = run([FFPROBE, "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)])
    j = json.loads(r.stdout)
    v = next((s for s in j["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in j["streams"] if s["codec_type"] == "audio"), None)
    fps = 0.0
    if v and v.get("r_frame_rate", "0/1") != "0/0":
        n, d = v["r_frame_rate"].split("/")
        fps = float(n) / float(d) if float(d) else 0.0
    avg = 0.0
    if v:
        n, _, d = v.get("avg_frame_rate", "0/0").partition("/")
        avg = float(n) / float(d) if float(d or 0) else 0.0
    return dict(avg_fps=avg or fps, duration=float(j["format"].get("duration") or 0), size=int(j["format"].get("size") or 0),
                width=int(v["width"]) if v else 0, height=int(v["height"]) if v else 0, fps=fps,
                vcodec=v["codec_name"] if v else None, acodec=a["codec_name"] if a else None,
                has_audio=a is not None, has_video=v is not None, sr=int(a["sample_rate"]) if a else 0,
                pix_fmt=v.get("pix_fmt") if v else None)


def fmt_ts(t, sep=","):
    s, ms = divmod(int(round(max(0.0, float(t)) * 1000)), 1000)      # round once so 999.6 ms carries over
    m, s = divmod(s, 60)
    h, m = divmod(m, 60)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def load_audio(path, sr=16000, start=None, end=None):
    """float32 mono numpy array via ffmpeg pipe (no soundfile / PyAV dependency)."""
    cmd = [FFMPEG, "-v", "error"]
    if start:
        cmd += ["-ss", f"{start:.3f}"]
    if end is not None:
        cmd += ["-t", f"{end - (start or 0):.3f}"]
    cmd += ["-i", str(path), "-vn", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"]
    p = subprocess.run(cmd, capture_output=True)
    if p.returncode != 0:
        raise RuntimeError(p.stderr.decode("utf-8", "replace")[-800:])
    return np.frombuffer(p.stdout, np.float32).copy()


def transcribe(path, lang="id", model="small", vocab=None, cache=True, start=None, end=None, quiet=False):
    """Return [{s,e,text,words:[{w,s,e}]}] with ABSOLUTE times (offset by `start`). Cached next to the media."""
    path = Path(path)
    tag = f"{model}.{lang}"
    if start or end is not None:
        tag += f".{start or 0:.1f}-" + ("end" if end is None else f"{end:.1f}")
    st = path.stat()                                   # a re-rendered file or new vocab must not reuse old words
    tag += "." + hashlib.sha1(f"{st.st_size}|{st.st_mtime_ns}|{','.join(vocab or [])}".encode()).hexdigest()[:10]
    cp = path.with_suffix(path.suffix + f".{tag}.transcript.json")
    if cache and cp.exists():
        return json.loads(cp.read_text(encoding="utf-8"))
    from faster_whisper import WhisperModel
    m = WhisperModel(model, device="cpu", compute_type="int8", cpu_threads=max(2, (os.cpu_count() or 4) - 2))
    audio = load_audio(path, 16000, start, end)
    prompt = (", ".join(vocab) + ".") if vocab else None
    segs, info = m.transcribe(audio, language=lang, word_timestamps=True, vad_filter=True, beam_size=1,
                              condition_on_previous_text=False, initial_prompt=prompt)
    off = start or 0.0
    out = []
    for s in segs:
        words = [{"w": w.word.strip(), "s": round(w.start + off, 2), "e": round(w.end + off, 2)} for w in (s.words or [])]
        out.append({"s": round(s.start + off, 2), "e": round(s.end + off, 2), "text": s.text.strip(), "words": words})
        if not quiet and len(out) % 40 == 0:
            print(f"  transcribe {s.end + off:.0f}s / {info.duration + off:.0f}s", file=sys.stderr, flush=True)
    if cache:
        cp.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


def load_transcript(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def words_of(segs, start=None, end=None):
    ws = []
    for s in segs:
        for w in s["words"]:
            if start is not None and (w["e"] < start or w["s"] > end):
                continue
            ws.append(dict(w))
    return ws


def apply_fixes(words, fixes=None, pairs=None):
    """fixes: {lowercase word w/o punctuation: replacement ('' drops)}; pairs: {"a b": "AB"}."""
    fixes = {k.lower(): v for k, v in (fixes or {}).items()}
    out = []
    for w in words:
        key = re.sub(r"^[^\w]+|[^\w]+$", "", w["w"].lower())
        if key in fixes:
            if fixes[key] == "":
                continue
            w = {**w, "w": fixes[key]}
        out.append(w)
    if pairs:
        pp = {tuple(k.lower().split()): v for k, v in pairs.items()}
        res = []
        for w in out:
            k = (re.sub(r"[^\w]", "", res[-1]["w"].lower()), re.sub(r"[^\w]", "", w["w"].lower())) if res else None
            if k in pp:
                res[-1] = {**res[-1], "w": pp[k], "e": w["e"]}
            else:
                res.append(w)
        out = res
    return out


def clean_word(w):
    w = re.sub(r"[.,]+$", "", w.strip()).lstrip(".")
    return w


def merge_fragments(words):
    """Join whisper fragments like '-gara' / '-nya' / '.com' to the previous word."""
    m = []
    for w in words:
        if m and (w["w"].startswith("-") or w["w"].startswith(".c")) and w["s"] - m[-1]["e"] < 0.6:
            m[-1] = {**m[-1], "w": m[-1]["w"] + w["w"], "e": w["e"]}
        else:
            m.append(dict(w))
    return m


def group_words(words, max_words=3, max_chars=18, gap=0.4):
    groups, cur = [], []
    for w in words:
        if cur and (len(cur) >= max_words or sum(len(x["w"]) + 1 for x in cur) + len(w["w"]) > max_chars
                    or w["s"] - cur[-1]["e"] > gap):
            groups.append(cur)
            cur = []
        cur.append(w)
    if cur:
        groups.append(cur)
    return groups


def loudness(path, start=None, dur=None):
    """Integrated LUFS / LRA / true peak via ebur128. Returns dict or None when there is no audio."""
    cmd = [FFMPEG, "-hide_banner", "-nostats"]
    if start:
        cmd += ["-ss", f"{start:.3f}"]
    if dur:
        cmd += ["-t", f"{dur:.3f}"]
    cmd += ["-i", str(path), "-vn", "-af", "ebur128=peak=true", "-f", "null", "-"]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    t = r.stderr
    i = t.rfind("Summary:")
    if i < 0:
        return None
    t = t[i:]
    g = lambda pat: (float(re.search(pat, t).group(1)) if re.search(pat, t) else None)
    return dict(lufs=g(r"I:\s+(-?[\d.]+|-inf)\s+LUFS"), lra=g(r"LRA:\s+([\d.]+)\s+LU"), true_peak=g(r"Peak:\s+(-?[\d.]+)\s+dBFS"))


def win_path_filter(path):
    """Escape a path for use inside an ffmpeg filter argument (Windows drive colon)."""
    return str(path).replace("\\", "/").replace(":", "\\:")


def encode_args(crf=19, preset="medium"):
    return ["-c:v", "libx264", "-crf", str(crf), "-preset", preset, "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart"]
