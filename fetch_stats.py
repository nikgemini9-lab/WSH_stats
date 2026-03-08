"""
When Shift Happens — Google Sheets Data Fetcher
================================================
Reads stats directly from your Google Sheets spreadsheet and writes data/stats.json.

Required environment variables:
  GOOGLE_SHEET_ID   — Spreadsheet ID from the URL:
                      https://docs.google.com/spreadsheets/d/<ID>/edit
  GOOGLE_API_KEY    — Google API key with Google Sheets API enabled
                      (enable it at: console.cloud.google.com → APIs → Google Sheets API)

Optional:
  DEFAULT_YEAR      — Override the year for all tabs (e.g. "2025").
                      By default the year is auto-detected from the tab name or inferred.

Tab naming (case-insensitive, any order):
  "November Instagram"              → instagram, 2025-11
  "October Instagram Clips Views"   → instagram, 2025-10
  "October TikTok Clips Views"      → tiktok,    2025-10
  "November X Clips Views"          → twitter,   2025-11
  "January YouTube Shorts"          → youtube_shorts, 2025-01

Expected sheet layout per tab:
  Row 1-2 : Title / merged cells  (skipped automatically)
  Row 3   : Headers  →  Reel Number | Date | Views | Comments | Likes | Links
  Row 4+  : Data rows
"""

import json
import logging
import os
import re
import sys
from datetime import date, datetime
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

# ── Constants ─────────────────────────────────────────────────────────────────

SHEETS_BASE = "https://sheets.googleapis.com/v4/spreadsheets"

MONTH_NAMES = {
    "january": 1, "february": 2, "march": 3, "april": 4,
    "may": 5, "june": 6, "july": 7, "august": 8,
    "september": 9, "october": 10, "november": 11, "december": 12,
}

# Longer keywords first so they match before shorter ones
PLATFORM_KEYWORDS = [
    ("instagram", "instagram"),
    ("tiktok",    "tiktok"),
    ("youtube",   "youtube_shorts"),
    ("shorts",    "youtube_shorts"),
    ("x clips",   "twitter"),
    ("twitter",   "twitter"),
]

# ── Tab name parsing ──────────────────────────────────────────────────────────

def parse_tab_name(tab_name: str) -> tuple:
    """Return (platform_key, 'YYYY-MM') or (None, None) if unrecognised."""
    lower = tab_name.lower()

    month_num = None
    for name, num in MONTH_NAMES.items():
        if name in lower:
            month_num = num
            break

    if month_num is None:
        return None, None

    platform = None
    for kw, key in PLATFORM_KEYWORDS:
        if kw in lower:
            platform = key
            break

    if platform is None:
        # Check for a bare " x " (space-padded) to catch "X Clips"
        if re.search(r"\bx\b", lower):
            platform = "twitter"

    if platform is None:
        return None, None

    # Year: explicit env > parse from tab name > infer from month
    env_year = os.getenv("DEFAULT_YEAR")
    if env_year and env_year.isdigit():
        year = int(env_year)
    else:
        m = re.search(r"\b(202\d)\b", tab_name)
        year = int(m.group(1)) if m else _infer_year(month_num)

    ym = f"{year}-{month_num:02d}"
    log.info("  Tab %-35s → platform=%-15s month=%s", f"'{tab_name}'", platform, ym)
    return platform, ym


def _infer_year(month_num: int) -> int:
    today = date.today()
    # If the month hasn't happened yet this year it must be last year
    if month_num > today.month:
        return today.year - 1
    return today.year


# ── Date parsing ──────────────────────────────────────────────────────────────

def parse_date(date_str: str, year: int) -> str | None:
    if not date_str:
        return None
    s = str(date_str).strip()

    # Already ISO: 2025-11-01
    if re.match(r"\d{4}-\d{2}-\d{2}", s):
        return s[:10]

    # MM/DD/YYYY or M/D/YYYY
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m:
        return f"{m.group(3)}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"

    # "November 1" or "Nov 1" (sheet stores month name)
    for name, num in MONTH_NAMES.items():
        for variant in (name, name[:3]):
            if s.lower().startswith(variant):
                day_part = s[len(variant):].strip().lstrip(",").strip()
                try:
                    day = int(float(day_part))
                    return f"{year}-{num:02d}-{day:02d}"
                except (ValueError, TypeError):
                    pass

    # Numeric day only (sheet shows just "1", "3", etc.)
    try:
        day = int(float(s))
        if 1 <= day <= 31:
            return f"{year}-99-{day:02d}"   # month unknown, best effort
    except (ValueError, TypeError):
        pass

    return None


# ── Number parsing ────────────────────────────────────────────────────────────

def to_int(val) -> int:
    try:
        return int(str(val).replace(",", "").strip())
    except (ValueError, AttributeError, TypeError):
        return 0


# ── Google Sheets API ─────────────────────────────────────────────────────────

def sheets_get(path: str, api_key: str, **params) -> dict:
    url = f"{SHEETS_BASE}/{path}"
    resp = requests.get(url, params={"key": api_key, **params}, timeout=20)
    resp.raise_for_status()
    return resp.json()


def get_sheet_tabs(sheet_id: str, api_key: str) -> list:
    data = sheets_get(sheet_id, api_key, fields="sheets.properties.title")
    return [s["properties"]["title"] for s in data.get("sheets", [])]


def get_tab_values(sheet_id: str, tab_title: str, api_key: str) -> list:
    safe = tab_title.replace("'", "\\'")
    data = sheets_get(
        f"{sheet_id}/values/'{safe}'",
        api_key,
        valueRenderOption="UNFORMATTED_VALUE",
    )
    return data.get("values", [])


# ── Row parsing ───────────────────────────────────────────────────────────────

def find_header_row(rows: list) -> tuple:
    """
    Find the row that contains 'date' and 'views' headers.
    Returns (row_index, {lowercase_header: col_index}).
    """
    for i, row in enumerate(rows):
        lower = [str(c).strip().lower() for c in row]
        if "date" in lower and "views" in lower:
            return i, {h: idx for idx, h in enumerate(lower)}
    return -1, {}


def parse_tab_rows(rows: list, year: int) -> list:
    header_idx, col_map = find_header_row(rows)
    if header_idx < 0:
        log.warning("    No header row with 'Date' + 'Views' found — skipping tab")
        return []

    c_date     = col_map.get("date")
    c_views    = col_map.get("views")
    c_likes    = col_map.get("likes")
    c_comments = col_map.get("comments")
    c_link     = col_map.get("links") or col_map.get("link") or col_map.get("url")

    if c_date is None or c_views is None:
        log.warning("    Missing required columns — skipping tab")
        return []

    def cell(row, idx):
        if idx is None or idx >= len(row):
            return ""
        return str(row[idx]).strip()

    posts = []
    for row in rows[header_idx + 1:]:
        if not row or all(str(c).strip() in ("", "0") for c in row):
            continue

        raw_date = cell(row, c_date)
        views    = to_int(cell(row, c_views))

        if not raw_date:
            continue
        # Skip totals / summary rows that have text in the date column
        if any(kw in str(raw_date).lower() for kw in ("total", "average", "sum")):
            continue
        if views == 0:
            continue

        published = parse_date(raw_date, year)
        if not published:
            log.debug("    Could not parse date: %r", raw_date)
            continue

        url = cell(row, c_link) if c_link is not None else ""
        title = _title_from_url(url) or published

        posts.append({
            "title":       title,
            "publishedAt": published,
            "views":       views,
            "likes":       to_int(cell(row, c_likes))    if c_likes    is not None else 0,
            "comments":    to_int(cell(row, c_comments)) if c_comments is not None else 0,
            "url":         url or None,
        })

    return posts


def _title_from_url(url: str) -> str | None:
    if not url:
        return None
    m = re.search(r"/reel/([A-Za-z0-9_-]+)", url)
    if m:
        return f"Reel {m.group(1)[:8]}"
    m = re.search(r"/video/(\d+)", url)
    if m:
        return f"Video …{m.group(1)[-6:]}"
    m = re.search(r"/status/(\d+)", url)
    if m:
        return f"Post …{m.group(1)[-6:]}"
    m = re.search(r"/shorts/([A-Za-z0-9_-]+)", url)
    if m:
        return f"Short {m.group(1)[:8]}"
    return None


# ── Main ───────────────────────────────────────────────────────────────────────

def fetch_all() -> dict:
    api_key  = os.getenv("GOOGLE_API_KEY") or os.getenv("YOUTUBE_API_KEY")
    sheet_id = os.getenv("GOOGLE_SHEET_ID")

    if not api_key:
        log.error("Set GOOGLE_API_KEY (or YOUTUBE_API_KEY) environment variable.")
        sys.exit(1)
    if not sheet_id:
        log.error("Set GOOGLE_SHEET_ID environment variable.")
        sys.exit(1)

    log.info("Fetching tab list from sheet %s …", sheet_id)
    try:
        tabs = get_sheet_tabs(sheet_id, api_key)
    except requests.HTTPError as e:
        status = e.response.status_code if e.response is not None else "?"
        log.error("Google Sheets API returned HTTP %s", status)
        if status == 403:
            log.error(
                "Fix: make sure the sheet is shared (Anyone with link → Viewer) "
                "AND Google Sheets API is enabled in your Google Cloud project."
            )
        elif status == 400:
            log.error("Fix: check that GOOGLE_SHEET_ID is correct.")
        sys.exit(1)

    log.info("Found %d tab(s): %s", len(tabs), tabs)

    platforms: dict = {}

    for tab in tabs:
        platform, ym = parse_tab_name(tab)
        if not platform or not ym:
            log.info("  Skipping '%s' (no platform/month detected)", tab)
            continue

        year = int(ym.split("-")[0])
        rows  = get_tab_values(sheet_id, tab, api_key)
        posts = parse_tab_rows(rows, year)
        log.info("    → %d posts", len(posts))

        if not posts:
            continue

        totals = {
            "views":    sum(p["views"]    for p in posts),
            "likes":    sum(p["likes"]    for p in posts),
            "comments": sum(p["comments"] for p in posts),
        }

        platforms.setdefault(platform, {})
        if ym not in platforms[platform]:
            platforms[platform][ym] = {"totals": totals, "posts": posts}
        else:
            # Merge (multiple tabs → same platform+month)
            existing = platforms[platform][ym]
            existing["posts"].extend(posts)
            for k in totals:
                existing["totals"][k] += totals[k]

    return {
        "lastUpdated": datetime.now().strftime("%b %d, %Y %H:%M UTC"),
        "platforms": platforms,
    }


def main():
    data = fetch_all()
    out_dir = Path(__file__).parent / "data"
    out_dir.mkdir(exist_ok=True)
    out_path = out_dir / "stats.json"
    out_path.write_text(json.dumps(data, indent=2))
    total_posts = sum(
        len(month["posts"])
        for plat in data["platforms"].values()
        for month in plat.values()
    )
    log.info(
        "Wrote %s  (%d platform(s), %d total posts)",
        out_path, len(data["platforms"]), total_posts,
    )


if __name__ == "__main__":
    main()
