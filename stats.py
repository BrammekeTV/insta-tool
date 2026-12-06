"""Collecting Instagram insights into the local database, and turning them into
summaries and free (rule-based) tips."""
import json
import os
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from insta import GraphError, graph, list_media
from store import get_settings, load_config, merge_account_day, one, rows, run

TZ = ZoneInfo(os.environ.get("TZ", "Europe/Amsterdam"))
MEDIA_METRICS = ["views", "reach", "likes", "comments", "saved", "shares", "total_interactions"]
ACCOUNT_TOTALS = ["views", "reach", "profile_views", "accounts_engaged",
                  "total_interactions", "website_clicks", "profile_links_taps"]
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _val(item: dict):
    if "total_value" in item:
        return item["total_value"].get("value")
    vals = item.get("values") or []
    return vals[-1].get("value") if vals else None


async def _insights(path: str, token: str, metrics: list[str], **extra) -> dict:
    """Ask for all metrics at once; if Instagram rejects the set, ask one by one."""
    out = {}
    try:
        res = await graph("GET", f"{path}/insights", token, metric=",".join(metrics), **extra)
        for item in res.get("data", []):
            out[item["name"]] = _val(item)
        return out
    except GraphError:
        pass
    for m in metrics:
        try:
            res = await graph("GET", f"{path}/insights", token, metric=m, **extra)
            for item in res.get("data", []):
                out[item["name"]] = _val(item)
        except GraphError:
            continue
    return out


def parse_ts(ts: str) -> datetime:
    return datetime.strptime(ts.replace("+0000", "+00:00").replace("Z", "+00:00")[:25],
                             "%Y-%m-%dT%H:%M:%S%z")


async def collect(cfg: dict) -> dict:
    ig, token = cfg["ig_user_id"], cfg["page_token"]
    today = datetime.now(TZ).date().isoformat()
    report = {"posts": 0, "account": False}

    # follower count works at any size, so track it ourselves every day
    try:
        acc = await graph("GET", ig, token, fields="followers_count,follows_count,media_count")
        merge_account_day(today, {k: acc.get(k) for k in ("followers_count", "follows_count", "media_count")})
        report["account"] = True
    except GraphError as e:
        report["account_error"] = str(e)

    # yesterday's account totals
    now = datetime.now(timezone.utc)
    end = datetime(now.year, now.month, now.day, tzinfo=timezone.utc)
    start = end - timedelta(days=1)
    totals = await _insights(ig, token, ACCOUNT_TOTALS, period="day", metric_type="total_value",
                             since=int(start.timestamp()), until=int(end.timestamp()))
    if totals:
        merge_account_day(start.date().isoformat(), totals)

    # per-post stats
    try:
        media = await list_media(cfg, 40)
    except GraphError as e:
        report["media_error"] = str(e)
        media = []
    for m in media:
        product = m.get("media_product_type") or "FEED"
        if product == "STORY":
            continue
        data = await _insights(m["id"], token, MEDIA_METRICS)
        data.setdefault("likes", m.get("like_count"))
        data.setdefault("comments", m.get("comments_count"))
        thumb = m.get("thumbnail_url") if m.get("media_type") == "VIDEO" else m.get("media_url")
        run("""INSERT INTO media_info(media_id,timestamp,media_type,product_type,caption,permalink,thumb,latest)
               VALUES (?,?,?,?,?,?,?,?)
               ON CONFLICT(media_id) DO UPDATE SET caption=excluded.caption, thumb=excluded.thumb,
               permalink=excluded.permalink, latest=excluded.latest, product_type=excluded.product_type""",
            m["id"], m.get("timestamp"), m.get("media_type"), product, m.get("caption") or "",
            m.get("permalink"), thumb, json.dumps(data))
        run("INSERT OR REPLACE INTO media_stats(media_id,date,data) VALUES (?,?,?)",
            m["id"], today, json.dumps(data))
        report["posts"] += 1

    # forget posts that were deleted on Instagram
    if media:
        live = {m["id"] for m in media}
        oldest = min(m.get("timestamp", "") for m in media)
        for r in rows("SELECT media_id, timestamp FROM media_info"):
            if r["media_id"] not in live and (r["timestamp"] or "") >= oldest:
                run("DELETE FROM media_info WHERE media_id=?", r["media_id"])

    from store import update_config
    update_config(last_collect=datetime.now(timezone.utc).isoformat())
    return report


# ---------------------------------------------------------------- summaries
def fmt_label(r: dict) -> str:
    if r.get("product_type") == "REELS":
        return "Reel"
    return {"CAROUSEL_ALBUM": "Carousel", "VIDEO": "Video"}.get(r.get("media_type"), "Photo")


def posts_with_metrics() -> list[dict]:
    out = []
    for r in rows("SELECT * FROM media_info ORDER BY timestamp DESC"):
        m = json.loads(r["latest"] or "{}")
        eng = sum((m.get(k) or 0) for k in ("likes", "comments", "saved", "shares"))
        reach = m.get("reach") or 0
        when = parse_ts(r["timestamp"]).astimezone(TZ) if r["timestamp"] else None
        out.append({
            "id": r["media_id"], "caption": r["caption"], "permalink": r["permalink"],
            "thumb": r["thumb"], "format": fmt_label(r), "timestamp": r["timestamp"],
            "local_time": when.strftime("%a %d %b %H:%M") if when else "",
            "weekday": when.weekday() if when else None, "hour": when.hour if when else None,
            "metrics": m, "engagement": eng, "reach": reach, "views": m.get("views") or 0,
            "rate": round(eng / reach, 4) if reach else None,
        })
    return out


def _avg(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 4) if xs else None


def summary() -> dict:
    posts = posts_with_metrics()
    days = rows("SELECT date, data FROM account_daily ORDER BY date")
    followers = [{"date": d["date"], "value": json.loads(d["data"]).get("followers_count")}
                 for d in days if json.loads(d["data"]).get("followers_count") is not None]
    cutoff = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    recent = [p for p in posts if (p["timestamp"] or "") >= cutoff[:19]]
    by_format = defaultdict(list)
    for p in posts:
        by_format[p["format"]].append(p)
    by_weekday = defaultdict(list)
    by_slot = defaultdict(list)
    slots = [("Night (0-6)", 0, 6), ("Morning (6-12)", 6, 12),
             ("Afternoon (12-18)", 12, 18), ("Evening (18-24)", 18, 24)]
    for p in posts:
        if p["weekday"] is not None:
            by_weekday[p["weekday"]].append(p)
            for name, a, b in slots:
                if a <= p["hour"] < b:
                    by_slot[name].append(p)
    acct30 = defaultdict(int)
    for d in days:
        if d["date"] >= cutoff[:10]:
            for k, v in json.loads(d["data"]).items():
                if k in ACCOUNT_TOTALS and isinstance(v, (int, float)):
                    acct30[k] += v
    cfg = load_config()
    return {
        "last_collect": cfg.get("last_collect"),
        "followers": followers,
        "followers_now": followers[-1]["value"] if followers else None,
        "posts_30d": len(recent),
        "avg_reach_30d": _avg([p["reach"] for p in recent]),
        "avg_rate_30d": _avg([p["rate"] for p in recent]),
        "account_30d": dict(acct30),
        "top_posts": sorted(posts, key=lambda p: (p["reach"], p["engagement"]), reverse=True)[:8],
        "recent_posts": posts[:12],
        "by_format": [{"format": f, "count": len(ps), "avg_reach": _avg([p["reach"] for p in ps]),
                       "avg_rate": _avg([p["rate"] for p in ps]),
                       "avg_engagement": _avg([p["engagement"] for p in ps])}
                      for f, ps in sorted(by_format.items())],
        "by_weekday": [{"day": WEEKDAYS[i], "count": len(by_weekday[i]),
                        "avg_engagement": _avg([p["engagement"] for p in by_weekday[i]]),
                        "avg_reach": _avg([p["reach"] for p in by_weekday[i]])} for i in range(7)],
        "by_slot": [{"slot": n, "count": len(by_slot[n]),
                     "avg_engagement": _avg([p["engagement"] for p in by_slot[n]])} for n, _, _ in slots],
        "post_count": len(posts),
    }


# ---------------------------------------------------------------- free tips
def tips() -> list[dict]:
    out = []
    s = summary()
    settings = get_settings()
    posts = posts_with_metrics()
    now = datetime.now(TZ)

    if posts and posts[0]["timestamp"]:
        days = (now - parse_ts(posts[0]["timestamp"]).astimezone(TZ)).days
        if days >= 7:
            out.append({"icon": "clock", "text": f"It's been {days} days since your last post. "
                        "Posting regularly (2-4 times a week) helps Instagram show you to more people."})
    elif not posts:
        out.append({"icon": "camera", "text": "No post stats yet. Press Refresh on the Stats tab after connecting."})

    upcoming = rows("SELECT scheduled_at FROM drafts WHERE status='scheduled' AND scheduled_at >= ?",
                    datetime.now(timezone.utc).isoformat()[:19])
    week = [u for u in upcoming if u["scheduled_at"] <= (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()[:19]]
    if posts and not week:
        out.append({"icon": "calendar-x", "text": "Nothing scheduled for the next 7 days. "
                    "Batch-write 2-3 posts in one sitting and schedule them."})

    fmts = [f for f in s["by_format"] if f["count"] >= 2 and f["avg_reach"]]
    if len(fmts) >= 2:
        best = max(fmts, key=lambda f: f["avg_reach"])
        worst = min(fmts, key=lambda f: f["avg_reach"])
        if worst["avg_reach"] and best["avg_reach"] / worst["avg_reach"] >= 1.3:
            out.append({"icon": "trending-up", "text": f"Your {best['format']}s reach about "
                        f"{best['avg_reach'] / worst['avg_reach']:.1f}× more people than your "
                        f"{worst['format']}s. Lean into {best['format']}s."})
    elif posts and not any(p["format"] == "Reel" for p in posts):
        faceless = settings["profile"].get("faceless", True)
        out.append({"icon": "clapperboard", "text": "You haven't posted a Reel yet. Reels are Instagram's main way "
                    "to reach non-followers" + (
                        ", and they don't need your face: a hands-only process clip, a table-setup "
                        "timelapse, or product close-ups with text on screen all work."
                        if faceless else ": try a process clip or a table-setup timelapse.")})

    wd = [w for w in s["by_weekday"] if w["count"] >= 2 and w["avg_engagement"] is not None]
    if len(wd) >= 3:
        best = max(wd, key=lambda w: w["avg_engagement"])
        out.append({"icon": "calendar-check", "text": f"Your posts on {best['day']} get the most interaction so far "
                    f"(based on {best['count']} posts). Try scheduling key posts then."})

    for c in settings["conventions"]:
        try:
            start = datetime.fromisoformat(c["start"]).date()
            end = datetime.fromisoformat(c.get("end") or c["start"]).date()
        except (KeyError, ValueError):
            continue
        d = (start - now.date()).days
        if 0 < d <= 30:
            before = [u for u in upcoming if u["scheduled_at"][:10] < c["start"]]
            out.append({"icon": "tent", "text": f"{c['name']} is in {d} days. " + (
                "Plan an announcement, a sneak peek of new items and your booth info." if not before else
                f"You have {len(before)} post(s) scheduled before it. Add a 'see you tomorrow' post the day before.")})
        elif 0 <= (now.date() - end).days <= 4:
            out.append({"icon": "heart-handshake", "text": f"{c['name']} just ended. A thank-you/recap post with photos "
                        "from your table usually does well, and tag the convention."})

    if s["top_posts"] and s["top_posts"][0]["reach"]:
        t = s["top_posts"][0]
        cap = (t["caption"] or "").split("\n")[0][:60]
        out.append({"icon": "star", "text": f"Your best recent post ({t['format']}, {t['reach']} reached): "
                    f"“{cap}”. Something similar could work again."})

    if not settings["profile"].get("about"):
        out.append({"icon": "pen-line", "text": "Fill in 'About your business' in Settings so AI suggestions "
                    "match what you make and how you talk."})
    if (s["followers_now"] or 0) < 100:
        out.append({"icon": "sprout", "text": "Under 100 followers Instagram hides some stats (like when "
                    "followers are online), so best-time tips here come from your own posts' results."})
    return out
