"""
When Shift Happens — Railway Server
=====================================
Serves the static dashboard and runs the stats fetcher on a daily schedule.

Environment variables (set in Railway dashboard):
  YOUTUBE_API_KEY        — Google API key with YouTube Data API v3 enabled
  YOUTUBE_CHANNEL_ID     — Channel ID (UCxxx...), optional if API resolves it
  INSTAGRAM_ACCESS_TOKEN — Instagram Graph API token
  INSTAGRAM_USER_ID      — Instagram numeric user ID
  TIKTOK_ACCESS_TOKEN    — TikTok Research API token (optional)
  FETCH_ON_STARTUP       — Set to "false" to skip initial fetch (default: true)
  FETCH_HOUR_UTC         — Hour (0-23) to run daily fetch (default: 6)
"""

import logging
import os
import subprocess
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
from flask import Flask, jsonify, request, send_file, send_from_directory

# ── Logging ──────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

# ── App ───────────────────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).parent
app = Flask(__name__, static_folder=str(BASE_DIR))

# ── Static routes ─────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return send_file(BASE_DIR / "index.html")

@app.route("/styles.css")
def styles():
    return send_file(BASE_DIR / "styles.css")

@app.route("/app.js")
def appjs():
    return send_file(BASE_DIR / "app.js")

@app.route("/data/stats.json")
def stats_json():
    f = BASE_DIR / "data" / "stats.json"
    if not f.exists():
        return jsonify({"error": "No data yet. Trigger /refresh to fetch."}), 404
    return send_file(f, mimetype="application/json")

# ── Fetch endpoint ─────────────────────────────────────────────────────────────

_fetch_lock = threading.Lock()
_fetch_status = {"running": False, "last_run": None, "last_result": None}


def run_fetch(months=None):
    """Run fetch_stats.py in a subprocess."""
    if not _fetch_lock.acquire(blocking=False):
        log.info("Fetch already running, skipping.")
        return {"status": "skipped", "reason": "already running"}

    _fetch_status["running"] = True
    try:
        cmd = [sys.executable, str(BASE_DIR / "fetch_stats.py")]
        if months:
            cmd += ["--months"] + months
        log.info("Running: %s", " ".join(cmd))
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        output = result.stdout + result.stderr
        log.info("Fetch complete (exit %d):\n%s", result.returncode, output)
        _fetch_status["last_run"] = datetime.now(timezone.utc).isoformat()
        _fetch_status["last_result"] = {
            "exit_code": result.returncode,
            "output": output[-3000:],  # last 3000 chars
        }
        return {"status": "ok", "exit_code": result.returncode, "output": output}
    except subprocess.TimeoutExpired:
        log.error("Fetch timed out.")
        return {"status": "error", "reason": "timeout"}
    except Exception as e:
        log.error("Fetch error: %s", e)
        return {"status": "error", "reason": str(e)}
    finally:
        _fetch_status["running"] = False
        _fetch_lock.release()


@app.route("/refresh", methods=["POST"])
def refresh():
    months = request.json.get("months") if request.is_json else None
    result = run_fetch(months)
    return jsonify(result)


@app.route("/status")
def status():
    return jsonify({
        "fetch": _fetch_status,
        "data_file_exists": (BASE_DIR / "data" / "stats.json").exists(),
        "server_time_utc": datetime.now(timezone.utc).isoformat(),
    })


# ── Scheduler ─────────────────────────────────────────────────────────────────

def start_scheduler():
    fetch_hour = int(os.getenv("FETCH_HOUR_UTC", "6"))
    scheduler = BackgroundScheduler(timezone="UTC")
    scheduler.add_job(
        run_fetch,
        trigger="cron",
        hour=fetch_hour,
        minute=0,
        id="daily_fetch",
    )
    scheduler.start()
    log.info("Scheduler started — daily fetch at %02d:00 UTC", fetch_hour)
    return scheduler


# ── Startup fetch ──────────────────────────────────────────────────────────────

def startup_fetch():
    """Run an initial fetch in a background thread so the server starts fast."""
    if os.getenv("FETCH_ON_STARTUP", "true").lower() == "false":
        log.info("FETCH_ON_STARTUP=false — skipping initial fetch.")
        return
    log.info("Running initial data fetch in background …")
    t = threading.Thread(target=run_fetch, daemon=True)
    t.start()


# ── Main ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    start_scheduler()
    startup_fetch()

    port = int(os.environ.get("PORT", 8080))
    log.info("Starting server on port %d", port)
    app.run(host="0.0.0.0", port=port, debug=False)
