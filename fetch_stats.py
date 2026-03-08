"""
When Shift Happens — Stats Fetcher
===================================
Fetches YouTube Shorts, Instagram Reels/posts, and TikTok data
and writes results to data/stats.json.

Setup
-----
1. Copy .env.example → .env and fill in your API credentials.
2. Install dependencies:  pip install -r requirements.txt
3. Run:                   python fetch_stats.py

Supported flags
---------------
  --months 2026-01 2026-02      Only fetch specific months (default: current + previous)
  --platform youtube            Only fetch one platform
  --dry-run                     Print what would be fetched without writing

API notes
---------
  YouTube  : Requires a Google API key with YouTube Data API v3 enabled.
             https://console.cloud.google.com/apis/library/youtube.googleapis.com

  Instagram: Requires a long-lived Instagram Graph API access token
             (business or creator account linked to a Facebook page).
             https://developers.facebook.com/docs/instagram-api/getting-started

  TikTok   : TikTok's official Research/Display API requires an approved developer app.
             If you don't have API access, run with --platform youtube --platform instagram
             and enter TikTok data manually in data/stats.json.
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

try:
    import requests
    from dotenv import load_dotenv
except ImportError:
    print("Missing dependencies. Run: pip install -r requirements.txt")
    sys.exit(1)

load_dotenv()

# ── Config ──────────────────────────────────────────────────────────────────
YOUTUBE_API_KEY      = os.getenv("YOUTUBE_API_KEY", "")
YOUTUBE_CHANNEL_ID   = os.getenv("YOUTUBE_CHANNEL_ID", "")   # UC... format
INSTAGRAM_ACCESS_TOKEN = os.getenv("INSTAGRAM_ACCESS_TOKEN", "")
INSTAGRAM_USER_ID    = os.getenv("INSTAGRAM_USER_ID", "")     # numeric ID
TIKTOK_ACCESS_TOKEN  = os.getenv("TIKTOK_ACCESS_TOKEN", "")

DATA_FILE = Path(__file__).parent / "data" / "stats.json"

PLATFORM_DEFAULTS = {
    "youtube_shorts": {},
    "instagram": {},
    "tiktok": {},
}

# ── Helpers ──────────────────────────────────────────────────────────────────

def load_existing() -> dict:
    if DATA_FILE.exists():
        with open(DATA_FILE) as f:
            return json.load(f)
    return {
        "lastUpdated": None,
        "channel": {
            "name": "When Shift Happens",
            "youtube_handle": "@when-shift-happens",
            "instagram_handle": "kevinfollonier_",
            "tiktok_handle": "kevinfollonier_",
        },
        "platforms": PLATFORM_DEFAULTS.copy(),
    }


def save(data: dict, dry_run: bool):
    data["lastUpdated"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    if dry_run:
        print("\n[dry-run] Would write data/stats.json:")
        print(json.dumps(data, indent=2))
    else:
        DATA_FILE.parent.mkdir(exist_ok=True)
        with open(DATA_FILE, "w") as f:
            json.dump(data, f, indent=2)
        print(f"Saved → {DATA_FILE}")


def month_key(dt: datetime) -> str:
    return dt.strftime("%Y-%m")


def months_to_fetch(explicit: list[str]) -> list[str]:
    if explicit:
        return explicit
    now = datetime.now(timezone.utc)
    prev = datetime(now.year if now.month > 1 else now.year - 1,
                    now.month - 1 if now.month > 1 else 12, 1)
    return [month_key(prev), month_key(now)]


def empty_month():
    return {"posts": [], "totals": {"views": 0, "likes": 0, "comments": 0}}


def recalc_totals(month_data: dict):
    posts = month_data.get("posts", [])
    month_data["totals"] = {
        "views":    sum(p.get("views", 0)    for p in posts),
        "likes":    sum(p.get("likes", 0)    for p in posts),
        "comments": sum(p.get("comments", 0) for p in posts),
    }


# ── YouTube Shorts ───────────────────────────────────────────────────────────

def resolve_channel_id(api_key: str, handle: str) -> str | None:
    """Resolve @handle to channel ID via YouTube search."""
    url = "https://www.googleapis.com/youtube/v3/search"
    params = {
        "part": "snippet",
        "q": handle,
        "type": "channel",
        "maxResults": 1,
        "key": api_key,
    }
    r = requests.get(url, params=params, timeout=15)
    r.raise_for_status()
    items = r.json().get("items", [])
    if items:
        return items[0]["snippet"]["channelId"]
    return None


def is_short(video_id: str, api_key: str) -> bool:
    """A video is a Short if its duration is ≤ 60 seconds."""
    url = "https://www.googleapis.com/youtube/v3/videos"
    params = {"part": "contentDetails", "id": video_id, "key": api_key}
    r = requests.get(url, params=params, timeout=15)
    r.raise_for_status()
    items = r.json().get("items", [])
    if not items:
        return False
    duration = items[0]["contentDetails"]["duration"]  # ISO 8601
    return parse_iso8601_duration(duration) <= 60


def parse_iso8601_duration(d: str) -> int:
    """Return duration in seconds from ISO 8601 duration string."""
    import re
    m = re.fullmatch(
        r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", d
    )
    if not m:
        return 9999
    h, mi, s = (int(x or 0) for x in m.groups())
    return h * 3600 + mi * 60 + s


def fetch_youtube_shorts(months: list[str], data: dict):
    if not YOUTUBE_API_KEY:
        print("[YouTube] YOUTUBE_API_KEY not set — skipping.")
        return

    channel_id = YOUTUBE_CHANNEL_ID
    if not channel_id:
        print("[YouTube] Resolving channel ID from handle @when-shift-happens …")
        channel_id = resolve_channel_id(YOUTUBE_API_KEY, "when-shift-happens")
        if not channel_id:
            print("[YouTube] Could not resolve channel ID. Set YOUTUBE_CHANNEL_ID in .env")
            return
        print(f"[YouTube] Channel ID: {channel_id}")

    yt_data = data["platforms"].setdefault("youtube_shorts", {})

    for m in months:
        year, month = int(m[:4]), int(m[5:])
        published_after  = datetime(year, month, 1, tzinfo=timezone.utc).isoformat()
        # last day of month
        if month == 12:
            published_before = datetime(year + 1, 1, 1, tzinfo=timezone.utc).isoformat()
        else:
            published_before = datetime(year, month + 1, 1, tzinfo=timezone.utc).isoformat()

        print(f"[YouTube] Fetching Shorts for {m} …")

        month_entry = yt_data.get(m, empty_month())
        existing_ids = {p["id"] for p in month_entry.get("posts", [])}
        new_posts = []

        page_token = None
        while True:
            params = {
                "part": "snippet",
                "channelId": channel_id,
                "type": "video",
                "maxResults": 50,
                "order": "date",
                "publishedAfter": published_after,
                "publishedBefore": published_before,
                "key": YOUTUBE_API_KEY,
            }
            if page_token:
                params["pageToken"] = page_token

            r = requests.get(
                "https://www.googleapis.com/youtube/v3/search",
                params=params, timeout=20
            )
            if r.status_code != 200:
                print(f"[YouTube] API error {r.status_code}: {r.text[:200]}")
                break

            result = r.json()
            video_ids = [i["id"]["videoId"] for i in result.get("items", []) if "videoId" in i.get("id", {})]

            if video_ids:
                # Fetch stats + content details in bulk
                stats_r = requests.get(
                    "https://www.googleapis.com/youtube/v3/videos",
                    params={
                        "part": "statistics,contentDetails,snippet",
                        "id": ",".join(video_ids),
                        "key": YOUTUBE_API_KEY,
                    },
                    timeout=20,
                )
                stats_r.raise_for_status()

                for vid in stats_r.json().get("items", []):
                    vid_id = vid["id"]
                    duration = vid["contentDetails"]["duration"]
                    if parse_iso8601_duration(duration) > 60:
                        continue  # Not a Short

                    stats = vid.get("statistics", {})
                    snippet = vid.get("snippet", {})
                    post = {
                        "id":          vid_id,
                        "title":       snippet.get("title", ""),
                        "url":         f"https://www.youtube.com/shorts/{vid_id}",
                        "publishedAt": snippet.get("publishedAt", ""),
                        "thumbnail":   snippet.get("thumbnails", {}).get("medium", {}).get("url", ""),
                        "views":       int(stats.get("viewCount", 0)),
                        "likes":       int(stats.get("likeCount", 0)),
                        "comments":    int(stats.get("commentCount", 0)),
                    }

                    if vid_id in existing_ids:
                        # Update existing entry
                        for i, p in enumerate(month_entry["posts"]):
                            if p["id"] == vid_id:
                                month_entry["posts"][i] = post
                                break
                    else:
                        new_posts.append(post)

            page_token = result.get("nextPageToken")
            if not page_token:
                break

        month_entry["posts"].extend(new_posts)
        recalc_totals(month_entry)
        yt_data[m] = month_entry
        print(f"[YouTube] {m}: {len(month_entry['posts'])} Shorts, {month_entry['totals']['views']:,} total views")


# ── Instagram ────────────────────────────────────────────────────────────────

def fetch_instagram(months: list[str], data: dict):
    if not INSTAGRAM_ACCESS_TOKEN or not INSTAGRAM_USER_ID:
        print("[Instagram] INSTAGRAM_ACCESS_TOKEN or INSTAGRAM_USER_ID not set — skipping.")
        return

    ig_data = data["platforms"].setdefault("instagram", {})

    print("[Instagram] Fetching media …")

    fields = "id,caption,media_type,timestamp,like_count,comments_count,play_count,permalink"
    url = f"https://graph.instagram.com/v21.0/{INSTAGRAM_USER_ID}/media"
    params = {
        "fields": fields,
        "access_token": INSTAGRAM_ACCESS_TOKEN,
        "limit": 100,
    }

    all_media = []
    while True:
        r = requests.get(url, params=params, timeout=20)
        if r.status_code != 200:
            print(f"[Instagram] API error {r.status_code}: {r.text[:300]}")
            break
        result = r.json()
        all_media.extend(result.get("data", []))
        next_url = result.get("paging", {}).get("next")
        if not next_url:
            break
        url = next_url
        params = {}

    for m in months:
        month_entry = ig_data.get(m, empty_month())
        existing_ids = {p["id"] for p in month_entry.get("posts", [])}
        new_posts = []

        for item in all_media:
            ts = item.get("timestamp", "")
            item_month = ts[:7]  # "2026-01"
            if item_month != m:
                continue

            vid = item.get("id")
            views = item.get("play_count") or item.get("video_views") or 0
            post = {
                "id":          vid,
                "title":       (item.get("caption") or "")[:120],
                "url":         item.get("permalink", ""),
                "publishedAt": ts,
                "views":       int(views),
                "likes":       int(item.get("like_count", 0)),
                "comments":    int(item.get("comments_count", 0)),
            }

            if vid in existing_ids:
                for i, p in enumerate(month_entry["posts"]):
                    if p["id"] == vid:
                        month_entry["posts"][i] = post
                        break
            else:
                new_posts.append(post)

        month_entry["posts"].extend(new_posts)
        recalc_totals(month_entry)
        ig_data[m] = month_entry
        print(f"[Instagram] {m}: {len(month_entry['posts'])} posts, {month_entry['totals']['views']:,} total plays")


# ── TikTok ───────────────────────────────────────────────────────────────────

def fetch_tiktok(months: list[str], data: dict):
    """
    TikTok Research API — requires an approved developer application.
    https://developers.tiktok.com/products/research-api/

    If you don't have API access, set TikTok data manually in data/stats.json.
    """
    if not TIKTOK_ACCESS_TOKEN:
        print("[TikTok]  TIKTOK_ACCESS_TOKEN not set — skipping.")
        print("[TikTok]  Add TikTok posts manually to data/stats.json.")
        return

    tt_data = data["platforms"].setdefault("tiktok", {})

    for m in months:
        year, month = int(m[:4]), int(m[5:])
        # TikTok Research API date format: YYYYMMDD
        start = f"{year}{month:02d}01"
        if month == 12:
            end = f"{year+1}0101"
        else:
            end = f"{year}{month+1:02d}01"

        print(f"[TikTok]  Fetching videos for {m} …")

        headers = {
            "Authorization": f"Bearer {TIKTOK_ACCESS_TOKEN}",
            "Content-Type": "application/json",
        }
        payload = {
            "query": {
                "and": [
                    {"field_name": "username", "operation": "EQ", "field_values": ["kevinfollonier_"]},
                ],
            },
            "start_date": start,
            "end_date": end,
            "max_count": 100,
            "fields": ["id", "create_time", "desc", "video_description",
                       "view_count", "like_count", "comment_count", "share_count",
                       "video_duration", "embed_link"],
        }

        r = requests.post(
            "https://open.tiktokapis.com/v2/research/video/query/",
            json=payload, headers=headers, timeout=20
        )

        if r.status_code != 200:
            print(f"[TikTok]  API error {r.status_code}: {r.text[:300]}")
            continue

        videos = r.json().get("data", {}).get("videos", [])
        month_entry = tt_data.get(m, empty_month())
        existing_ids = {p["id"] for p in month_entry.get("posts", [])}
        new_posts = []

        for v in videos:
            vid_id = str(v.get("id", ""))
            post = {
                "id":          vid_id,
                "title":       v.get("desc") or v.get("video_description") or "",
                "url":         v.get("embed_link") or f"https://www.tiktok.com/@kevinfollonier_/video/{vid_id}",
                "publishedAt": datetime.fromtimestamp(v["create_time"], tz=timezone.utc).isoformat() if v.get("create_time") else "",
                "views":       int(v.get("view_count", 0)),
                "likes":       int(v.get("like_count", 0)),
                "comments":    int(v.get("comment_count", 0)),
            }
            if vid_id in existing_ids:
                for i, p in enumerate(month_entry["posts"]):
                    if p["id"] == vid_id:
                        month_entry["posts"][i] = post
                        break
            else:
                new_posts.append(post)

        month_entry["posts"].extend(new_posts)
        recalc_totals(month_entry)
        tt_data[m] = month_entry
        print(f"[TikTok]  {m}: {len(month_entry['posts'])} videos, {month_entry['totals']['views']:,} total views")


# ── Entry point ──────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Fetch WSH social media stats")
    parser.add_argument("--months", nargs="+", metavar="YYYY-MM",
                        help="Specific months to fetch (default: current + previous)")
    parser.add_argument("--platform", choices=["youtube", "instagram", "tiktok"],
                        action="append", dest="platforms",
                        help="Limit to specific platform(s) (can repeat)")
    parser.add_argument("--dry-run", action="store_true",
                        help="Print output without writing to disk")
    args = parser.parse_args()

    months = months_to_fetch(args.months or [])
    platforms = set(args.platforms or ["youtube", "instagram", "tiktok"])

    print(f"Fetching stats for months: {', '.join(months)}")
    print(f"Platforms: {', '.join(sorted(platforms))}")
    print()

    data = load_existing()

    if "youtube" in platforms:
        fetch_youtube_shorts(months, data)
    if "instagram" in platforms:
        fetch_instagram(months, data)
    if "tiktok" in platforms:
        fetch_tiktok(months, data)

    save(data, dry_run=args.dry_run)
    print("\nDone.")


if __name__ == "__main__":
    main()
