#!/usr/bin/env python
"""ek-analytics: turn a CSV/JSON export of short-video stats into a diagnosis of what to change.

  python analytics.py STATS.csv [--out report.md] [--json report.json]
  python analytics.py STATS.csv --retention retention.csv      # optional: second,percent_watching

Columns are matched fuzzily (English + Indonesian): title, views, likes, comments, shares, saves, avg_watch (s),
duration (s), watched_full_pct, followers_gained. Missing columns are skipped, never invented.
"""
import argparse
import csv
import json
import re
import statistics as st
from pathlib import Path

ALIASES = {
    "title": ["title", "judul", "video", "name", "nama", "caption", "id"],
    "views": ["views", "view", "plays", "tayangan", "ditonton", "video views", "penayangan"],
    "likes": ["likes", "like", "suka", "disukai"],
    "comments": ["comments", "comment", "komentar"],
    "shares": ["shares", "share", "dibagikan", "bagikan"],
    "saves": ["saves", "save", "favorites", "disimpan", "simpan"],
    "avg_watch": ["average watch time", "avg watch time", "avg_watch", "avg watch", "rata-rata waktu tonton",
                  "rata rata waktu tonton", "avg view duration", "average view duration", "watch time avg"],
    "duration": ["duration", "durasi", "length", "video length", "panjang video"],
    "watched_full_pct": ["watched full video", "completion", "completion rate", "watched_full_pct", "ditonton sampai habis",
                         "full watch", "finish rate", "persentase ditonton penuh"],
    "followers": ["new followers", "followers gained", "followers", "pengikut baru", "followers_gained"],
}


def norm(s):
    return re.sub(r"[^a-z0-9 ]", " ", s.lower().replace("_", " ")).strip()


def map_cols(header):
    out = {}
    nh = {h: norm(h) for h in header}
    for key, al in ALIASES.items():
        for h, n in nh.items():
            if h in out.values():
                continue
            if any(n == norm(a) for a in al):
                out[key] = h
                break
        else:
            for h, n in nh.items():
                if h in out.values():
                    continue
                if any(norm(a) in n for a in al if len(a) > 4):
                    out[key] = h
                    break
    return out


COUNTS = ("views", "likes", "comments", "shares", "saves", "followers")


def decimal_form(s, count):
    """'12,5' -> '12.5', '1.234' (a count) -> '1234', '1.234,5' -> '1234.5', '1,234.5' -> '1234.5'."""
    m = re.fullmatch(r"(-?[\d.,]+)\s*([a-z]*)", s)
    if not m:
        return s
    n, suf = m.groups()
    seps = [c for c in n if c in ".,"]
    if not seps:
        return n + suf
    last = seps[-1]
    head, _, tail = n.rpartition(last)
    if len(set(seps)) == 2:
        thousands = False
    else:
        thousands = len(seps) > 1 or (count and not suf and len(tail) == 3 and head.lstrip("-") != "0")
    if thousands:
        return n.replace(last, "") + suf
    return head.replace(".", "").replace(",", "") + "." + tail + suf


def num(v, count=False):
    if v is None:
        return None
    if isinstance(v, (int, float)):                       # JSON numbers are already unambiguous
        return float(v)
    s = decimal_form(str(v).strip().lower().replace("%", "").strip(), count)
    if not s or s in ("-", "n/a", "na"):
        return None
    m = re.fullmatch(r"(\d+):(\d+)(?::(\d+))?", s)           # mm:ss or hh:mm:ss
    if m:
        p = [int(x) for x in m.groups() if x is not None]
        return float(p[0] * 60 + p[1]) if len(p) == 2 else float(p[0] * 3600 + p[1] * 60 + p[2])
    mult = 1
    if s.endswith("k"):
        mult, s = 1e3, s[:-1]
    elif s.endswith("m"):
        mult, s = 1e6, s[:-1]
    elif s.endswith("s"):
        s = s[:-1]
    try:
        return float(s) * mult
    except ValueError:
        return None


def load(path):
    p = Path(path)
    if p.suffix.lower() == ".json":
        rows = json.loads(p.read_text(encoding="utf-8"))
        rows = rows if isinstance(rows, list) else rows.get("videos", [])
        header = list({k for r in rows for k in r})
    else:
        txt = p.read_text(encoding="utf-8-sig")
        dialect = csv.Sniffer().sniff(txt[:2000], delimiters=",;\t")
        rows = list(csv.DictReader(txt.splitlines(), dialect=dialect))
        header = list(rows[0].keys()) if rows else []
    cm = map_cols(header)
    vids = []
    for r in rows:
        v = {k: (r.get(h) if k == "title" else num(r.get(h), k in COUNTS)) for k, h in cm.items()}
        if v.get("views") is None:
            continue
        vids.append(v)
    return vids, cm


def derive(v):
    views = v.get("views") or 0
    if views <= 0:
        return v
    for k in ("likes", "comments", "shares", "saves"):
        if v.get(k) is not None:
            v[k + "_rate"] = v[k] / views * 100
    eng = [v.get(k) for k in ("likes", "comments", "shares", "saves") if v.get(k) is not None]
    if eng:
        v["engagement_pct"] = sum(eng) / views * 100
    if v.get("avg_watch") and v.get("duration"):
        v["watch_ratio"] = min(1.5, v["avg_watch"] / v["duration"])
    return v


def diagnose(v, med):
    d = []
    wr, comp = v.get("watch_ratio"), v.get("watched_full_pct")
    if wr is not None and wr < 0.45:
        d.append(f"retention weak (avg watch {wr:.0%} of length): fix the first 3 s and cut the middle")
    if comp is not None and comp < 8:
        d.append(f"only {comp:.1f}% watch to the end: shorten or add a payoff earlier")
    if wr is not None and wr > 0.9 and (v["views"] < med.get("views", 0) * 0.7):
        d.append("people who see it watch it, but few are shown it: improve cover/first frame/hashtags, post at a better time")
    if v.get("shares_rate") is not None and med.get("shares_rate") and v["shares_rate"] > 1.5 * med["shares_rate"]:
        d.append("high share rate: this topic travels, make more like it")
    if v.get("comments_rate") is not None and med.get("comments_rate") and v["comments_rate"] < 0.5 * med["comments_rate"]:
        d.append("low comments: end with an explicit question")
    if v.get("saves_rate") is not None and med.get("saves_rate") and v["saves_rate"] > 1.5 * med["saves_rate"]:
        d.append("high saves: useful/rewatch content, double down")
    if v.get("duration") and v["duration"] > 60 and (wr or 1) < 0.6:
        d.append(f"{v['duration']:.0f}s long with falling retention: try a <45 s cut")
    return d


def retention_report(path):
    pts = []
    for r in csv.reader(Path(path).read_text(encoding="utf-8-sig").splitlines()):
        a = [num(x) for x in r[:2]]
        if None not in a:
            pts.append(tuple(a))
    pts.sort()
    drops = sorted(((pts[i][1] - pts[i + 1][1], pts[i][0], pts[i + 1][0]) for i in range(len(pts) - 1)), reverse=True)[:3]
    return pts, [f"biggest drop {d:.1f} pts between {a:.0f}s and {b:.0f}s: re-edit that stretch" for d, a, b in drops if d > 3]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stats")
    ap.add_argument("--out", default="analytics_report.md")
    ap.add_argument("--json")
    ap.add_argument("--retention")
    a = ap.parse_args()
    vids, cm = load(a.stats)
    if not vids:
        raise SystemExit("no rows with a views column found; mapped columns: " + str(cm))
    vids = [derive(v) for v in vids]
    keys = ["views", "engagement_pct", "watch_ratio", "shares_rate", "comments_rate", "saves_rate"]
    med = {k: st.median([v[k] for v in vids if v.get(k) is not None]) for k in keys if any(v.get(k) is not None for v in vids)}
    for v in vids:
        v["diagnosis"] = diagnose(v, med)
    ranked = sorted(vids, key=lambda v: -v["views"])
    L = ["# Analytics report", "", f"{len(vids)} videos | columns used: {', '.join(sorted(cm))}", "",
         "Median: " + ", ".join(f"{k} {m:.2f}" for k, m in med.items()), "",
         "| # | title | views | eng % | watch ratio | notes |", "|---|---|---|---|---|---|"]
    for i, v in enumerate(ranked, 1):
        L.append(f"| {i} | {str(v.get('title', ''))[:34]} | {v['views']:.0f} | {v.get('engagement_pct', float('nan')):.1f} | "
                 f"{v['watch_ratio']:.0%} | {'; '.join(v['diagnosis']) or 'ok'} |" if "watch_ratio" in v else
                 f"| {i} | {str(v.get('title', ''))[:34]} | {v['views']:.0f} | {v.get('engagement_pct', float('nan')):.1f} | n/a | "
                 f"{'; '.join(v['diagnosis']) or 'ok'} |")
    if len(ranked) >= 4:
        top, bot = ranked[:max(1, len(ranked) // 4)], ranked[-max(1, len(ranked) // 4):]
        L += ["", f"Top quartile avg length {statistics_mean([x['duration'] for x in top if x.get('duration')]):.0f}s vs bottom "
                  f"{statistics_mean([x['duration'] for x in bot if x.get('duration')]):.0f}s"
              if all(x.get("duration") for x in top + bot) else ""]
    if a.retention:
        pts, notes = retention_report(a.retention)
        L += ["", "## Retention curve", *("- " + n for n in notes)] if notes else ["", "Retention curve: no sharp drops."]
    Path(a.out).write_text("\n".join(L), encoding="utf-8")
    if a.json:
        Path(a.json).write_text(json.dumps(vids, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\n".join(L))


def statistics_mean(x):
    return sum(x) / len(x) if x else float("nan")


if __name__ == "__main__":
    main()
