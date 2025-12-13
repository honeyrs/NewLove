#!/usr/bin/env python3
"""Build an XMLTV guide that contains ONLY the channels in watertv.m3u.

Output channel ids are the playlist's own tvg-id values, so players match the
guide to the playlist exactly instead of guessing by name.

Sources are public XMLTV dumps that carry Indian channels. They use their own
channel ids, so channels are matched by display-name (normalised, then fuzzy).
Sources are tried in order: the first one that has programmes for a channel wins.

Everything is parsed as a stream (bounded memory) because the big aggregator
source is ~200 MB gzipped / ~1.8 GB of XML.
"""
import gzip
import os
import re
import sys
import time
import unicodedata
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PLAYLIST = os.path.join(ROOT, os.environ.get("PLAYLIST_FILE", "watertv.m3u"))
OUT = os.path.join(ROOT, os.environ.get("EPG_OUT", "epg.xml.gz"))
CACHE = os.environ.get("EPG_CACHE", "")

SOURCES = [
    # Indian-specific, fresh, native-language titles. First choice.
    "https://epgshare01.online/epgshare01/epg_ripper_IN1.xml.gz",
    "https://epgshare01.online/epgshare01/epg_ripper_IN2.xml.gz",
    # Big aggregator (~200 MB gz) — fills pay channels the India-only files miss.
    "https://epgshare01.online/epgshare01/epg_ripper_ALL_SOURCES1.xml.gz",
]

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
SKIP = {"hd", "sd", "fhd", "uhd", "4k", "india", "in"}
FUTURE_DAYS = 4
CHUNK = 1 << 21

CH_RE = re.compile(rb'<channel id="([^"]+)"[\s\S]{0,400}?<display-name[^>]*>([^<]{1,80})</display-name>')
PROG_OPEN = b"<programme"
PROG_CLOSE = b"</programme>"
CH_ATTR = re.compile(rb'channel="([^"]+)"')


def norm(name):
    s = unicodedata.normalize("NFKD", name or "").lower()
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    words = [w for w in s.split() if w not in SKIP]
    return "".join(words) or s.replace(" ", "")


def tokens(name):
    s = re.sub(r"[^a-z0-9]+", " ", (name or "").lower())
    return {w for w in s.split() if w not in SKIP and len(w) > 2}


def read_playlist(path):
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


def stream(url):
    """Yield decompressed byte chunks, from EPG_CACHE when the file is cached."""
    if CACHE and os.path.isdir(CACHE):
        local = os.path.join(CACHE, os.path.basename(url))
        if os.path.exists(local):
            with open(local, "rb") as fh:
                head = fh.read(2)
                fh.seek(0)
                if head == b"\x1f\x8b":
                    with gzip.GzipFile(fileobj=fh) as gz:
                        while True:
                            chunk = gz.read(CHUNK)
                            if not chunk:
                                return
                            yield chunk
                else:
                    while True:
                        chunk = fh.read(CHUNK)
                        if not chunk:
                            return
                        yield chunk
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=300) as r:
        if url.endswith(".gz"):
            with gzip.GzipFile(fileobj=r) as gz:
                while True:
                    chunk = gz.read(CHUNK)
                    if not chunk:
                        return
                    yield chunk
        else:
            while True:
                chunk = r.read(CHUNK)
                if not chunk:
                    return
                yield chunk


def scan(chunks, wanted, now_epoch, horizon):
    """Return (id->display-name, id->[programme xml]) in one streaming pass."""
    names, progs = {}, {}
    carry = b""
    for chunk in chunks:
        buf = carry + chunk
        # channel elements
        for m in CH_RE.finditer(buf):
            cid = m.group(1).decode("utf-8", "replace")
            if cid not in names:
                names[cid] = m.group(2).decode("utf-8", "replace").strip()
        # programme blocks
        pos = 0
        while True:
            i = buf.find(PROG_OPEN, pos)
            if i < 0:
                break
            j = buf.find(PROG_CLOSE, i)
            if j < 0:
                break
            block = buf[i:j + len(PROG_CLOSE)]
            pos = j + len(PROG_CLOSE)
            m = CH_ATTR.search(block[:400])
            if not m:
                continue
            cid = m.group(1).decode("utf-8", "replace")
            if cid not in wanted:
                continue
            start_m = re.search(rb'start="([^"]+)"', block[:400])
            stop_m = re.search(rb'stop="([^"]+)"', block[:400])
            if stop_m and parse_epoch(stop_m.group(1).decode()) < now_epoch:
                continue
            if start_m and parse_epoch(start_m.group(1).decode()) > horizon:
                continue
            progs.setdefault(cid, []).append(block.decode("utf-8", "replace"))
        carry = buf[pos:] if pos else buf[-65536:]
        if len(carry) > 4 * CHUNK:
            carry = carry[-CHUNK:]
    return names, progs


def parse_epoch(value):
    m = re.match(r"(\d{14})\s*([+-]\d{4})?", value or "")
    if not m:
        return 0
    base = time.mktime(time.strptime(m.group(1), "%Y%m%d%H%M%S"))
    if m.group(2):
        sign = 1 if m.group(2)[0] == "+" else -1
        offset = int(m.group(2)[1:3]) * 3600 + int(m.group(2)[3:5]) * 60
        base -= sign * offset
    return base


def main():
    channels = read_playlist(PLAYLIST)
    if not channels:
        sys.exit("playlist empty: %s" % PLAYLIST)
    print("playlist channels: %d" % len(channels), flush=True)

    now = time.time()
    horizon = now + FUTURE_DAYS * 86400
    chosen = {}

    for idx, url in enumerate(SOURCES):
        name = os.path.basename(url)
        print("source %s" % name, flush=True)
        # ids we still need, matched by normalised name from a first (cheap) pass
        wanted_names = {norm(c[1]) for c in channels if norm(c[1]) not in chosen}
        try:
            names1, _ = scan(stream(url), set(), now, horizon)
        except Exception as exc:
            print("  skipped: %s" % exc)
            continue
        by_norm = {}
        for cid, dn in names1.items():
            k = norm(dn)
            if k in wanted_names:
                by_norm.setdefault(k, cid)
        if not by_norm:
            print("  %d channels, none matching our list" % len(names1))
            continue
        ids = set(by_norm.values())
        try:
            _, progs = scan(stream(url), ids, now, horizon)
        except Exception as exc:
            print("  second pass failed: %s" % exc)
            continue
        added = 0
        for cid, blocks in progs.items():
            for k, v in by_norm.items():
                if v == cid:
                    if k not in chosen and blocks:
                        chosen[k] = blocks
                        added += 1
                    break
        print("  %d channels, %d programme blocks, +%d for us (%d total)"
              % (len(names1), sum(len(v) for v in progs.values()), added, len(chosen)), flush=True)

    missing = [c for c in channels if norm(c[1]) not in chosen]
    if missing and chosen:
        print("fuzzy pass for %d unresolved channels" % len(missing), flush=True)
        keys = list(chosen)
        tok = {k: tokens(k) for k in keys}
        for _tvg, label, _l, _g in missing:
            want = tokens(label)
            if not want:
                continue
            best, score = None, 0.0
            for k in keys:
                have = tok[k]
                if not have:
                    continue
                j = len(want & have) / len(want | have)
                if j > score:
                    best, score = k, j
            if best and score >= 0.8:
                chosen[norm(label)] = chosen[best]

    out = ['<?xml version="1.0" encoding="utf-8"?>',
           '<tv generator-info-name="WaterTV merged EPG">']
    for tvg_id, label, logo, _grp in channels:
        icon = '<icon src="%s"/>' % esc(logo) if logo else ""
        out.append('  <channel id="%s"><display-name>%s</display-name>%s</channel>' % (esc(tvg_id), esc(label), icon))

    filled, seen, prog_count = 0, set(), 0
    for tvg_id, label, _logo, _grp in channels:
        if tvg_id in seen:
            continue
        blocks = chosen.get(norm(label))
        if not blocks:
            continue
        body = [re.sub(r'channel="[^"]+"', 'channel="%s"' % tvg_id, b, count=1) for b in blocks]
        seen.add(tvg_id)
        filled += 1
        prog_count += len(body)
        out.extend(body)
    out.append("</tv>")
    data = "\n".join(out)

    with gzip.open(OUT, "wb", compresslevel=9) as fh:
        fh.write(data.encode("utf-8"))

    print("channels with guide: %d / %d (%.0f%%) | programmes: %d"
          % (filled, len(channels), filled * 100.0 / len(channels), prog_count), flush=True)
    print("written: %s (%.0f KB gz)" % (OUT, os.path.getsize(OUT) / 1024.0), flush=True)


def esc(s):
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


if __name__ == "__main__":
    main()
