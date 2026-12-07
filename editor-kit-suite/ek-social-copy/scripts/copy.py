#!/usr/bin/env python
"""ek-social-copy: build per-platform captions from a clips JSON and lint them against platform rules.

  python copy.py build clips.json [--out captions.txt] [--platforms tiktok,reels,shorts]
  python copy.py lint captions.txt            # checks an existing captions file

clips.json:
{ "source": "Radio Bahlul - C8 Podcast (YouTube)", "source_url": "https://youtu.be/...",
  "base_tags": ["#komedi", "#podcastindonesia"],
  "clips": [ { "id": "01_x", "file": "01_x.mp4", "hook": "first line (the punchline)", "context": "1-2 lines",
               "cta": "question for comments", "people": ["#rizkyfebian"], "topic_tags": ["#golf"] } ] }

The creative lines (hook/context/cta) are written by the model or the editor; this script only formats, trims to
platform limits, de-duplicates hashtags, and flags problems.
"""
import argparse
import json
import re
import sys
from pathlib import Path

RULES = {
    "tiktok": dict(max_chars=2200, tags=(3, 8), first_line=125, note="first 125 chars show before 'more'"),
    "reels": dict(max_chars=2200, tags=(3, 5), first_line=125, note="IG: 3-5 relevant tags perform best"),
    "shorts": dict(max_chars=100, tags=(1, 3), first_line=100, note="title <=100 chars, include #shorts"),
    "youtube": dict(max_chars=5000, tags=(3, 5), first_line=100, note="description; first 100 chars are the search snippet"),
}
HASH = re.compile(r"#\w+")


def dedupe(tags):
    seen, out = set(), []
    for t in tags:
        k = t.lower()
        if k not in seen:
            seen.add(k)
            out.append(t)
    return out


def tags_for(c, base, platform, rule):
    t = dedupe([*c.get("people", []), *c.get("topic_tags", []), *base])
    if platform == "tiktok" and "#fyp" not in [x.lower() for x in t]:
        t.append("#fyp")
    if platform == "shorts":
        t = ["#shorts"] + [x for x in t if x.lower() != "#shorts"]
    return t[:rule["tags"][1]]


def build_one(c, platform, src, url):
    rule = RULES[platform]
    tags = tags_for(c, data_base, platform, rule)
    credit = f"Sumber: {src}" + (f" {url}" if url and platform != "shorts" else "")
    if platform == "shorts":
        title = c["hook"].strip()
        room = rule["max_chars"] - len(" ".join(tags)) - 1
        if len(title) > room:
            title = title[:max(10, room - 1)].rstrip() + "…"
        return f"{title} {' '.join(tags)}".strip()
    parts = [c["hook"].strip()]
    if c.get("context"):
        parts.append(c["context"].strip())
    if c.get("cta"):
        parts.append(c["cta"].strip())
    parts.append(credit)
    parts.append(" ".join(tags))
    return "\n\n".join(parts)


def lint_text(text, platform, need_credit=True):
    rule = RULES[platform]
    issues = []
    tags = HASH.findall(text)
    visible = HASH.sub("", text).strip()
    if len(text) > rule["max_chars"]:
        issues.append(f"{len(text)} chars > {rule['max_chars']}")
    lo, hi = rule["tags"]
    if len(tags) < lo:
        issues.append(f"{len(tags)} hashtags < {lo}")
    if len(tags) > hi + 2:
        issues.append(f"{len(tags)} hashtags > {hi + 2} (spammy)")
    if len({t.lower() for t in tags}) != len(tags):
        issues.append("duplicate hashtags")
    first = text.strip().split("\n")[0]
    if len(first) < 15 and platform != "shorts":
        issues.append("hook line too short")
    if need_credit and platform != "shorts" and not re.search(r"sumber|credit|source|full episode|video asli", text, re.I):
        issues.append("no credit to the original creator")
    if platform == "shorts" and "#shorts" not in text.lower():
        issues.append("missing #shorts")
    if re.search(r"(beli|follow|klik)\s+(sekarang|di bio)|gratis!!+|100%\s*(works|ampuh)", text, re.I):
        issues.append("promo-spam phrasing (can limit reach)")
    return issues


def cmd_build(a):
    global data_base
    d = json.load(open(a.json, encoding="utf-8"))
    data_base = d.get("base_tags", [])
    plats = [p.strip() for p in a.platforms.split(",")]
    L = [f"CAPTION POSTINGAN - {d.get('source', '')}", f"Sumber: {d.get('source', '')} {d.get('source_url', '')}".strip(), ""]
    bad = 0
    for c in d["clips"]:
        L += ["=" * 60, c.get("file", c["id"]), "=" * 60]
        for p in plats:
            txt = build_one(c, p, d.get("source", ""), d.get("source_url", ""))
            iss = lint_text(txt, p)
            bad += len(iss)
            L += [f"[{p.upper()}]", txt, ("  ! " + "; ".join(iss)) if iss else "  ok", ""]
    Path(a.out).write_text("\n".join(L), encoding="utf-8")
    print(f"wrote {a.out} | clips {len(d['clips'])} | platforms {plats} | issues {bad}")
    return 0 if bad == 0 else 1


def cmd_lint(a):
    text = Path(a.file).read_text(encoding="utf-8")
    blocks = re.split(r"\n={20,}\n(.+?)\n={20,}\n", text)
    total = 0
    items = list(zip(blocks[1::2], blocks[2::2]))
    if not items:
        items = [(Path(a.file).name, text)]
    for name, body in items:
        plat_parts = re.split(r"^\[(TIKTOK|REELS|SHORTS|YOUTUBE)\]\s*$", body, flags=re.M)
        if len(plat_parts) > 1:
            pairs = [(plat_parts[i].lower(), plat_parts[i + 1].strip()) for i in range(1, len(plat_parts), 2)]
        else:
            pairs = [("tiktok", body.strip())]
        for plat, t in pairs:
            t = re.sub(r"\n\s*(ok|! .*)$", "", t.strip())
            iss = lint_text(t, plat)
            total += len(iss)
            print(f"{name.strip()[:34]:34s} {plat:8s} {'OK' if not iss else '; '.join(iss)}")
    print(f"TOTAL ISSUES: {total}")
    return 0 if total == 0 else 1


data_base = []


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    b = sp.add_parser("build")
    b.add_argument("json")
    b.add_argument("--out", default="captions.txt")
    b.add_argument("--platforms", default="tiktok")
    l = sp.add_parser("lint")
    l.add_argument("file")
    a = ap.parse_args()
    sys.exit(cmd_build(a) if a.cmd == "build" else cmd_lint(a))


if __name__ == "__main__":
    main()
