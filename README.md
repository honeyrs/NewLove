# WaterTV channel playlists

M3U playlists built from the WaterTV / Vayu TV Android app (`com.vayutv.modern`) bundled channel catalog.
Every URL was HTTP-verified before being added: **1308 of 1465 channels are live**.

---

## Files

| File | Channels | What it is |
|---|---|---|
| `watertv.m3u` | 1308 | Full working list, grouped by category |
| `watertv-hd.m3u` | 562 | Only HD channels |
| `watertv-news.m3u` | 441 | News category only |
| `starplus.m3u` | 2 | STAR PLUS + STAR PLUS HD |

Categories: News, Entertainment, Movies, Music, Kids, Sports, Devotional, Infotainment, Lifestyle, Religious, Documentary, Comedy, GEC, Cooking, Educational.

---

## ⚠️ IMPORTANT — User-Agent is required

The origin server (`202.65.134.50`) **rejects desktop/player user agents with `401 Unauthorized`**.
It only answers requests whose UA looks like a native Android HTTP stack.

**Set the UA to `okhttp/4.12.0`** (or `Dalvik/2.1.0 (Linux; U; Android 12)`).

| User-Agent | Result |
|---|---|
| `okhttp/4.12.0` | ✅ 200 |
| `Dalvik/2.1.0 (Linux; U; Android 12)` | ✅ 200 |
| `Mozilla/5.0 ... Chrome/120` | ❌ 401 |
| `VLC/3.0.20 LibVLC/3.0.20` | ❌ 401 |
| `ExoPlayerLib/2.19.1` | ❌ 401 |

---

## Nuvio + IPTV setup

1. **Settings → Integrations → Live TV → Playlists → Add playlist**
2. Fill in:
   - **Name:** `WaterTV`
   - **Playlist URL:** the **raw** link of `watertv.m3u`, e.g.
     `https://raw.githubusercontent.com/<your-user>/<your-repo>/main/watertv.m3u`
   - **User agent (optional):** `okhttp/4.12.0`  ← do not leave this empty
3. Save → let the guide load → play.

Streams are fetched **directly from the CDN**; there is no proxy in the media path. The playlist itself is only downloaded once.

## Other players

- **VLC (desktop):** open the file directly — the per-entry `#EXTVLCOPT` is not needed if you launch with
  `vlc --http-user-agent="okhttp/4.12.0"`.
- **TiviMate / OTT Navigator:** Settings → playlist → **Custom User-Agent** = `okhttp/4.12.0`.
- **ffplay:** `ffplay -user_agent "okhttp/4.12.0" <url>`
- **mpv:** `mpv --user-agent="okhttp/4.12.0" <url>`

---

## What is NOT in these lists

- **702 Pioneer channels on `10.200.253.30`** — RFC1918 private IP, reachable only from inside the
  provider / Jio STB network. Their public edge (`202.65.134.50`) is what these playlists use.
- **157 dead channels** — original scan returned 404 / 403 / timeout / DASH-only manifests.
- DASH (`.mpd`) streams — not included, these are HLS-only playlists.

## Notes

- Channel logos point to the provider's own EPG bucket and to `tv-logos` on GitHub.
- Playlists are plain text; refresh by re-running the checker if the provider rotates stream IDs.
- This repo is a **client-side playlist only**. It hosts nothing and is not affiliated with the app,
  the provider, or any broadcaster. All channel names, logos and streams belong to their owners.
