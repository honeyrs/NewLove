#!/usr/bin/env python3
"""Build an XMLTV guide that contains ONLY the channels in watertv.m3u.

Channel ids in the output are the playlist's own tvg-id values, so players match
the guide to the playlist exactly - no more "half the guide is empty because the
names differ".

Sources are public XMLTV dumps that carry Indian channels; they are keyed by
their own ids, so channels are matched by display-name (normalised + fuzzy).
"""
import gzip
import io
import json
import os
import re
import sys
import unicodedata
import urllib.request
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PLAYLIST = os.path.join(ROOT, os.environ.get("PLAYLIST_FILE", "watertv.m3u"))
OUT = os.path.join(ROOT, os.environ.get("EPG_OUT", "epg.xml.gz"))

SOURCES = [
    # fresh daily, ~950 Indian channels, 4 days of schedule
    "https://epgshare01.online/epgshare01/epg_ripper_IN1.xml.gz",
    # smaller fresh source, fills a few regional gaps
    "https://epgshare01.online/epgshare01/epg_ripper_IN2.xml.gz",
]

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"

SUFFIXES = ("hd", "sd", "fhd", "uhd", "4k", "india", "in")


def norm(name: str) -> str:
    s = unicodedata.normalize("NFKD", name or "").lower()
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    words = [w for w in s.split() if w not in SUFFIXES]
    return "".join(words) or s.replace(" ", "")


def tokens(name: str) -> set:
    s = re.sub(r"[^a-z0-9]+", " ", (name or "").lower())
    return {w for w in s.split() if w not in SUFFIXES and len(w) > 2}


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=90) as r:
        data = r.read()
    if url.endswith(".gz") or data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    return data


def read_playlist(path: str):
    """Return [(tvg_id, name, logo, group)] from the m3u."""
    entries, pending = [], None
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.rstrip("\n")
            if line.startswith("#EXTINF"):
                tvg = re.search(r'tvg-id="([^"]*)"', line)
                logo = re.search(r'tvg-logo="([^"]*)"', line)
                grp = re.search(r'group-title="([^"]*)"', line)
                label = line.split(",", 1)[1] if "," in line else ""
                label = re.sub(r"^\s*\d+\.\s*", "", label).strip()
                pending = (
                    (tvg.group(1) if tvg else "") or norm(label),
                    label,
                    logo.group(1) if logo else "",
                    grp.group(1) if grp else "",
                )
            elif line.startswith("http") and pending:
                entries.append(pending)
                pending = None
    return entries


CHANNEL_RE = re.compile(r'<channel id="([^"]+)"[^>]*>\s*<display-name[^>]*>([^<]*)</display-name>')
PROG_RE = re.compile(r"<programme\b[^>]*>.*?</programme>", re.S)


def parse_source(xml: str):
    """name-map + {source_channel_id: [programme blocks]}"""
    names = {}
    for cid, name in CHANNEL_RE.findall(xml):
        names.setdefault(norm(name), cid)
    progs = {}
    for block in PROG_RE.findall(xml):
        m = re.search(r'channel="([^"]+)"', block)
        if not m:
            continue
        progs.setdefault(m.group(1), []).append(block)
    return names, progs


def main():
    channels = read_playlist(PLAYLIST)
    if not channels:
        sys.exit("playlist is empty or unreadable: %s" % PLAYLIST)
    print("playlist channels: %d" % len(channels))

    name_map, all_progs = {}, {}
    for url in SOURCES:
        try:
            xml = fetch(url).decode("utf-8", "replace")
        except Exception as exc:  # a dead source must not break the build
            print("skip source %s (%s)" % (url, exc))
            continue
        names, progs = parse_source(xml)
        print("source %s -> %d channels, %d programme blocks" % (url.rsplit("/", 1)[-1], len(names), sum(len(v) for v in progs.values())))
        for k, v in names.items():
            name_map.setdefault(k, v)
        for cid, blocks in progs.items():
            all_progs.setdefault(cid, []).extend(blocks)

    # fuzzy fallback for names the normal form missed
    unresolved = [c for c in channels if norm(c[1]) not in name_map]
    if unresolved:
        pool = list(name_map.keys())
        for c in unresolved:
            want = tokens(c[1])
            if not want:
                continue
            best, score = None, 0.0
            for cand in pool:
                have = tokens(cand) if " " in cand else tokens(cand)
                if not have:
                    continue
                j = len(want & have) / len(want | have)
                if j > score:
                    best, score = cand, j
            if best and score >= 0.75:
                name_map[norm(c[1])] = name_map[best]

    now = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    out = io.StringIO()
    out.write('<?xml version="1.0" encoding="utf-8"?>\n')
    out.write('<tv generator-info-name="WaterTV merged EPG">\n')

    filled = 0
    for tvg_id, name, logo, group in channels:
        out.write('  <channel id="%s"><display-name>%s</display-name>' % (esc(tvg_id), esc(name)))
        if logo:
            out.write('<icon src="%s"/>' % esc(logo))
        out.write("</channel>\n")

    seen_ids = set()
    for tvg_id, name, logo, group in channels:
        if tvg_id in seen_ids:
            continue
        sid = name_map.get(norm(name))
        if not sid or sid not in all_progs:
            continue
        blocks = []
        for block in all_progs[sid]:
            m = re.search(r'channel="[^"]+"', block)
            if not m:
                continue
            stop = re.search(r'stop="([^"]*)"', block)
            if stop and stop.group(1)[:14] < now:
                continue  # drop programmes that already ended
            blocks.append(block[: m.start()] + 'channel="%s"' % tvg_id + block[m.end():])
        if not blocks:
            continue
        seen_ids.add(tvg_id)
        filled += 1
        out.write("\n".join(blocks))
        out.write("\n")

    out.write("</tv>\n")
    data = out.getvalue()

    try:
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
    except Exception:
        pass
    with gzip.open(OUT, "wb", compresslevel=9) as fh:
        fh.write(data.encode("utf-8"))

    print("channels with guide: %d / %d (%.0f%%)" % (filled, len(channels), filled * 100.0 / len(channels)))
    print("written: %s (%.0f KB xml, %.0f KB gz)" % (OUT, len(data) / 1024.0, os.path.getsize(OUT) / 1024.0))


def esc(s: str) -> str:
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


if __name__ == "__main__":
    main()
