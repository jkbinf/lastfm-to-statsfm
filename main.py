import argparse
import csv
import json
import re
import time
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from spotify_scraper import SpotifyClient


def clean(s: str) -> str:
    return " ".join(re.findall(r"\w+", s.casefold(), flags=re.UNICODE))


def score_match(trk: str, art: str, alb: str, item_name: str, item_artists: str, item_album: str) -> float:
    t_score = SequenceMatcher(None, clean(trk), clean(item_name)).ratio()
    w_art, c_art = clean(art), clean(item_artists)
    a_score = SequenceMatcher(None, w_art, c_art).ratio()
    if w_art and w_art in c_art.split():
        a_score = max(a_score, 0.9)
    alb_score = (
        SequenceMatcher(None, clean(alb), clean(item_album)).ratio()
        if alb and item_album
        else 0.5
    )
    return 0.45 * a_score + 0.40 * t_score + 0.15 * alb_score


def main() -> None:
    parser = argparse.ArgumentParser(description="Convert Last.fm CSV export to Spotify Extended Streaming History JSON for stats.fm")
    parser.add_argument("csv_path", nargs="?", default="csv.csv", help="Path to Last.fm CSV export (default: csv.csv)")
    parser.add_argument("-o", "--out", default="Streaming_History_Audio_2026_0.json", help="Output JSON filename")
    parser.add_argument("-u", "--username", default="lastfm_import", help="Username field in output JSON")
    parser.add_argument("-c", "--country", default="US", help="2-letter country code (default: US)")
    parser.add_argument("--cache", default="spotify_track_cache.json", help="Local cache file for Spotify lookups")
    args = parser.parse_args()

    cache_path = Path(args.cache)
    cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}

    with open(args.csv_path, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))

    output, unmatched = [], []

    with SpotifyClient() as sp:
        for idx, r in enumerate(rows, 1):
            art = r.get("artist", "").strip()
            trk = r.get("track", "").strip()
            alb = r.get("album", "").strip()
            if not art or not trk or not r.get("uts"):
                continue

            k = f"{clean(art)}::{clean(trk)}::{clean(alb)}"
            if k not in cache:
                queries = [f"{trk} {art} {alb}".strip()]
                base_q = f"{trk} {art}".strip()
                if base_q not in queries:
                    queries.append(base_q)

                best = None
                try:
                    for q in queries:
                        res = sp.search(q, types=("track",), limit=10)
                        for item in res.tracks:
                            a_str = ", ".join(a.name for a in item.artists)
                            alb_name = item.album.name if item.album else alb
                            sc = score_match(trk, art, alb, item.name, a_str, alb_name)
                            if not best or sc > best[0]:
                                best = (sc, item.id, item.name, a_str, alb_name, int(item.duration_ms))
                        if best and best[0] >= 0.85:
                            break
                    cache[k] = list(best[1:]) if best else None
                except Exception as e:
                    print(f"Lookup error on {base_q}: {e}")
                    cache[k] = None
                time.sleep(0.3)

            info = cache[k]
            if not info:
                unmatched.append(r)
                continue

            sid, m_trk, m_art, m_alb, dur = info
            uts = int(r["uts"])
            ts = datetime.fromtimestamp(uts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            output.append({
                "ts": ts,
                "username": args.username,
                "platform": "Last.fm Import",
                "ms_played": max(dur, 30000),
                "conn_country": args.country,
                "ip_addr": "0.0.0.0",
                "master_metadata_track_name": m_trk,
                "master_metadata_album_artist_name": m_art,
                "master_metadata_album_album_name": m_alb,
                "spotify_track_uri": f"spotify:track:{sid}",
                "episode_name": None,
                "episode_show_name": None,
                "spotify_episode_uri": None,
                "reason_start": "trackdone",
                "reason_end": "trackdone",
                "shuffle": False,
                "skipped": False,
                "offline": False,
                "offline_timestamp": uts,
                "incognito_mode": False,
            })

            if idx % 100 == 0:
                cache_path.write_text(json.dumps(cache, indent=2, ensure_ascii=False), encoding="utf-8")
                print(f"{idx}/{len(rows)} processed...")

    cache_path.write_text(json.dumps(cache, indent=2, ensure_ascii=False), encoding="utf-8")
    output.sort(key=lambda x: x["ts"])
    Path(args.out).write_text(json.dumps(output, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Done! Saved {len(output)} matched plays to {args.out}. Unmatched: {len(unmatched)}")


if __name__ == "__main__":
    main()
