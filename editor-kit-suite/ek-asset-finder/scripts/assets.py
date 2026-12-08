#!/usr/bin/env python
"""ek-asset-finder: find and download licensed B-roll / images / audio with a license sidecar.

  python assets.py search "query" --kind image|video|audio [--source openverse|pexels|pixabay|freesound] [--limit 8]
  python assets.py get URL --out DIR [--meta '{"title":..}']       # downloads + writes <file>.license.json

Keyless: openverse (images, audio; CC licenses). With env keys: PEXELS_API_KEY (image/video), PIXABAY_API_KEY
(image/video), FREESOUND_API_KEY (audio). Never scrapes Pinterest or other sites that forbid it.
Each result carries license + attribution text so the credit line can be pasted into the caption.
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

import requests

UA = {"User-Agent": "ek-asset-finder/1.0"}
T = 25


def openverse(q, kind, n):
    ep = {"image": "images", "audio": "audio"}.get(kind)
    if not ep:
        raise SystemExit("openverse supports --kind image|audio")
    r = requests.get(f"https://api.openverse.org/v1/{ep}/", params={"q": q, "page_size": n, "license_type": "commercial"},
                     headers=UA, timeout=T)
    r.raise_for_status()
    out = []
    for x in r.json().get("results", []):
        out.append(dict(source="openverse", id=x["id"], title=x.get("title"), url=x.get("url"), page=x.get("foreign_landing_url"),
                        license=f"{x.get('license')} {x.get('license_version') or ''}".strip(), creator=x.get("creator"),
                        attribution=x.get("attribution"), width=x.get("width"), height=x.get("height"),
                        duration_ms=x.get("duration")))
    return out


def pexels(q, kind, n):
    key = os.environ.get("PEXELS_API_KEY")
    if not key:
        raise SystemExit("set PEXELS_API_KEY (free at pexels.com/api)")
    base = "https://api.pexels.com/videos/search" if kind == "video" else "https://api.pexels.com/v1/search"
    r = requests.get(base, params={"query": q, "per_page": n}, headers={**UA, "Authorization": key}, timeout=T)
    r.raise_for_status()
    out = []
    if kind == "video":
        for v in r.json().get("videos", []):
            files = sorted(v["video_files"], key=lambda f: -(f.get("width") or 0))
            hd = next((f for f in files if (f.get("width") or 0) <= 1920), files[0])
            out.append(dict(source="pexels", id=v["id"], title=q, url=hd["link"], page=v["url"], license="Pexels License",
                            creator=v["user"]["name"], attribution=f"Video by {v['user']['name']} on Pexels",
                            width=hd.get("width"), height=hd.get("height"), duration_s=v.get("duration")))
    else:
        for p in r.json().get("photos", []):
            out.append(dict(source="pexels", id=p["id"], title=p.get("alt"), url=p["src"]["large2x"], page=p["url"],
                            license="Pexels License", creator=p["photographer"],
                            attribution=f"Photo by {p['photographer']} on Pexels", width=p["width"], height=p["height"]))
    return out


def pixabay(q, kind, n):
    key = os.environ.get("PIXABAY_API_KEY")
    if not key:
        raise SystemExit("set PIXABAY_API_KEY (free at pixabay.com/api/docs)")
    base = "https://pixabay.com/api/videos/" if kind == "video" else "https://pixabay.com/api/"
    r = requests.get(base, params={"key": key, "q": q, "per_page": max(3, n)}, headers=UA, timeout=T)
    r.raise_for_status()
    out = []
    for h in r.json().get("hits", [])[:n]:
        if kind == "video":
            v = h["videos"].get("large") or h["videos"]["medium"]
            url = v["url"]
        else:
            url = h.get("largeImageURL")
        out.append(dict(source="pixabay", id=h["id"], title=h.get("tags"), url=url, page=h.get("pageURL"),
                        license="Pixabay Content License", creator=h.get("user"),
                        attribution=f"{kind.title()} by {h.get('user')} on Pixabay"))
    return out


def freesound(q, kind, n):
    key = os.environ.get("FREESOUND_API_KEY")
    if not key:
        raise SystemExit("set FREESOUND_API_KEY (free at freesound.org/apiv2/apply)")
    r = requests.get("https://freesound.org/apiv2/search/text/", params={
        "query": q, "page_size": n, "fields": "id,name,username,license,previews,url,duration",
        "filter": 'license:("Creative Commons 0" OR "Attribution")'}, headers={**UA, "Authorization": f"Token {key}"}, timeout=T)
    r.raise_for_status()
    return [dict(source="freesound", id=x["id"], title=x["name"], url=x["previews"]["preview-hq-mp3"], page=x["url"],
                 license=x["license"], creator=x["username"], attribution=f"'{x['name']}' by {x['username']} (freesound.org)",
                 duration_s=x["duration"]) for x in r.json().get("results", [])]


SOURCES = {"openverse": openverse, "pexels": pexels, "pixabay": pixabay, "freesound": freesound}
DEFAULT = {"image": "openverse", "audio": "openverse", "video": "pexels"}
BLOCKED = ("pinterest.", "pinimg.com", "instagram.com", "tiktok.com", "gettyimages.", "shutterstock.com")


def redact(msg):
    return re.sub(r"([?&](?:key|token)=)[^&\s]+", r"\1***", msg)


def cmd_search(a):
    src = a.source or DEFAULT[a.kind]
    try:
        res = SOURCES[src](a.query, a.kind, a.limit)
    except requests.RequestException as e:          # the message holds the full URL; Pixabay's has the key
        raise SystemExit(redact(f"{src} search failed: {e}")) from None
    for i, x in enumerate(res, 1):
        print(f"{i:2d}. [{x['license']}] {str(x.get('title'))[:50]} | {x.get('creator')} | {x['url']}")
    if a.json:
        Path(a.json).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(res)} results from {src}")
    return 0 if res else 1


def cmd_get(a):
    host = urlparse(a.url).netloc.lower()
    if any(b in host for b in BLOCKED):
        raise SystemExit(f"refusing {host}: not a licensed asset source (copyright/ToS). Use search from openverse/pexels/pixabay.")
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    r = requests.get(a.url, headers=UA, timeout=60, stream=True)
    r.raise_for_status()
    ctype = r.headers.get("content-type", "")
    ext = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "video/mp4": ".mp4", "audio/mpeg": ".mp3",
           "audio/ogg": ".ogg", "audio/wav": ".wav"}.get(ctype.split(";")[0].strip(), Path(urlparse(a.url).path).suffix or ".bin")
    name = (Path(urlparse(a.url).path).stem or "asset")[:40] + ext
    dest = out / name
    n = 2
    while dest.exists() or Path(str(dest) + ".license.json").exists():    # never overwrite an earlier asset
        dest = out / f"{Path(name).stem}_{n}{ext}"
        n += 1
    size = 0
    with open(dest, "wb") as f:
        for ch in r.iter_content(65536):
            size += len(ch)
            if size > a.max_mb * 1e6:
                f.close()
                dest.unlink()
                raise SystemExit(f"larger than --max-mb {a.max_mb}")
            f.write(ch)
    meta = json.loads(a.meta) if a.meta else {}
    meta.update(file=dest.name, source_url=a.url, bytes=size, content_type=ctype)
    Path(str(dest) + ".license.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"saved {dest} ({size / 1e3:.0f} kB) + license sidecar")


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("search")
    s.add_argument("query")
    s.add_argument("--kind", default="image", choices=["image", "video", "audio"])
    s.add_argument("--source", choices=list(SOURCES))
    s.add_argument("--limit", type=int, default=8)
    s.add_argument("--json")
    g = sp.add_parser("get")
    g.add_argument("url")
    g.add_argument("--out", required=True)
    g.add_argument("--meta")
    g.add_argument("--max-mb", type=float, default=200)
    a = ap.parse_args()
    sys.exit(cmd_search(a) if a.cmd == "search" else cmd_get(a) or 0)


if __name__ == "__main__":
    main()
