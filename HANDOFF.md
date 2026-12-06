# IG Studio: handoff from previous session

> **Update 2026-12-06:** since this handoff, the video maker (`video.py`, Create → Video maker) and a full
> redesign of `static/index.html` (light theme, green accent, Playfair/Inter, Lucide icons) were added, and
> settings moved to `.env` (see `.env.example` and `UNRAID.md`). The source listing below is the older version;
> the files in the repo are current.

Paste this whole file into a new coding session. It holds everything needed to continue: the goal,
decisions, API facts, how the code is laid out, what was tested, what's still open, and the
**complete source code** at the end.

---

## 1. Who the user is & what they want

- Small personal business that sells at **conventions** (art/merch type; exact products not stated yet).
- Has an **Instagram professional (Business) account**, already **linked to a Facebook Page**.
- **Fewer than 100 followers** (so some Instagram insights aren't available, see §3).
- Has an **Unraid server** at home, which runs the tool as a Docker container.
- Has a **Claude (Anthropic) API key**.
- Timezone: **Europe/Amsterdam**. Uses the tool mostly from a **phone**.
- **Does not want to show their face or appear on video.** All suggestions must be faceless
  (hands-only clips, product shots, flat lays, timelapses, text-on-screen Reels). This is a hard
  rule and a setting (`profile.faceless`, default `True`).

### Original asks
1. Manage Instagram: suggested posts, help attracting more people ("better algorithm"), easier editing and adding of posts.
2. Specifically: **replace the convention schedule post**. Upload a new image, have the tool **delete
   the old post**, **post the new one** with the same or a new caption, and **tag people** in the picture.
3. Then: **analytics, suggestions, help with posting**. All of it.
4. Last question (not built yet): **can Claude create/edit videos** for them? (see §7)

---

## 2. Key decisions

| Decision | Why |
|---|---|
| Self-hosted **FastAPI app in Docker on Unraid**, single-page vanilla-JS frontend | User has Unraid; tokens must stay server-side; Instagram needs to fetch media from a public URL |
| **Official Instagram API with Facebook Login** (graph.facebook.com, `v26.0`) | Only official route that supports publishing, deleting, insights and user tags. No scraping. |
| Auth to the tool: **HTTP Basic** (`APP_USER`/`APP_PASSWORD`) | Simple, works in phone browsers |
| Only `/media/*` is public (no auth) | Instagram's servers must download images/videos via `image_url`/`video_url` |
| **Publish new post first, delete old post after** | If publishing fails, the old post is untouched |
| Short-lived user token → long-lived user token → **Page token (non-expiring)**, stored in `/data/config.json` (chmod 600) | One-time setup |
| SQLite (`/data/app.db`) for drafts, per-post stats history, daily account stats | Instagram keeps account insights ~90 days; we keep our own history |
| Background loop every 30s publishes due scheduled posts; collects stats every 6h | No external cron needed |
| Best-time tips come from the user's **own post performance**, not `online_followers` | Under 100 followers Instagram doesn't return it |
| AI via **Anthropic Messages API** (`claude-sonnet-5-5` default, env `ANTHROPIC_MODEL`), JSON-only responses, image sent for caption suggestions | User has a key |
| Dark, mobile-first UI, bottom tab nav: Swap / Create / Plan / Stats / Ideas / Settings | Phone use |

---

## 3. Instagram API facts used (verified Dec 2026)

- **Deleting media is supported**: Meta added an IG Media Deleting API (Dec 2025 changelog) for posts,
  stories and Reels on accounts **linked to a Facebook Page**. Used as `DELETE /{ig-media-id}`.
- **Captions of published posts cannot be edited via API** (only `comment_enabled` can be toggled),
  and nobody can swap the image of a published post, even in the app. That's why "edit" = post new + delete old.
- **User tags**: `user_tags` on image containers: JSON `[{"username","x","y"}]`, x/y in 0–1.
  Also supported on stories since July 2025. Max 20. The tool only supports tags on **single-image** posts.
- Publishing flow: `POST /{ig-user-id}/media` (image_url | media_type=REELS+video_url | carousel children
  with `is_carousel_item=true` then `media_type=CAROUSEL&children=...`) → poll `GET /{container}?fields=status_code`
  until `FINISHED` → `POST /{ig-user-id}/media_publish creation_id=...`.
- Feed image aspect ratio must be **4:5 to 1.91:1**, JPEG. The tool pads (white/black) or crops, and **remaps tag coordinates**.
- Insights: `GET /{ig-user-id}/insights` (metric_type=total_value, period=day) for views, reach, profile_views,
  accounts_engaged, total_interactions, website_clicks, profile_links_taps. Per media: `GET /{media}/insights`
  with views, reach, likes, comments, saved, shares, total_interactions. The code asks for the full set and, if
  rejected, falls back to one metric at a time.
- `follower_count` and `online_followers` are **not available under 100 followers**. `online_followers` only covers 30 days.
  `followers_count` (a field on the IG user) works at any size, so the tool saves it daily.
- Account insights data is kept for **up to 90 days** by Instagram.
- Media must be at a **public https URL** (`image_url`/`video_url`).
- API posting limit: 100 posts per 24h.
- **Required token permissions**: `instagram_basic`, `instagram_content_publish`, `instagram_manage_contents`
  (delete), `instagram_manage_insights` (stats), `pages_show_list`, `pages_read_engagement`, `business_management`.
- The Meta app can stay in **Development mode**: the user is the app admin and only uses their own account.
- **Music**: Reels posted via the API can't use Instagram's music library. Use royalty-free or own audio,
  or post from the app if they want a trending sound.

---

## 4. Code layout (`ig-studio/`)

| File | Role |
|---|---|
| `app.py` | FastAPI app: auth, all routes, background loop (scheduler + stats collection), lifespan (marks stuck `publishing` drafts as failed on restart) |
| `insta.py` | `graph()` helper + `GraphError`, `prepare_image()` (EXIF fix, pad/crop to IG ratios, tag remap, JPEG, max width 1440), `publish()` for image/carousel/reel, `delete_media()`, `list_media()`, public media cleanup (3 days) |
| `stats.py` | `collect()` (followers, yesterday's account totals, per-post insights → SQLite), `summary()` (tiles, followers series, by format / weekday / time slot, top posts), `tips()` (free rule-based tips incl. convention countdown, faceless Reel tip) |
| `ai.py` | Anthropic calls: `captions()` (3 options + hashtags + alt text, optional image) and `ideas()` (advice + 6 ideas using profile, stats, conventions, schedule). Faceless HARD RULE injected into prompts. |
| `store.py` | Paths, `config.json` load/save (settings live under `settings`), SQLite schema + helpers |
| `static/index.html` | Whole frontend (vanilla JS, `Tagger` class for tap-to-tag, SVG line + bar charts with tooltips) |
| `Dockerfile`, `docker-compose.yml`, `requirements.txt` | python:3.12-slim + tzdata; port 8085→8080; volume `/mnt/user/appdata/ig-studio/data:/data` |
| `README.md` | User-facing setup guide (Unraid, Cloudflare Tunnel, Meta app, permissions) |

### Environment variables
`APP_USER`, `APP_PASSWORD` (required), `PUBLIC_BASE_URL` (public https base, no trailing slash),
`ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` (default `claude-sonnet-5-5`), `TZ` (default `Europe/Amsterdam`),
`DATA_DIR` (default `/data`), plus test overrides `GRAPH_BASE`, `GRAPH_VERSION` (default `v26.0`), `ANTHROPIC_BASE`.

### API routes (all need Basic auth except `/media/*` and `/healthz`)
- `GET /` UI · `GET /api/status` · `POST /api/setup` (app_id, app_secret, user_token, page_id?) · `POST /api/disconnect` (keeps settings) · `GET /api/selftest` (checks PUBLIC_BASE_URL reachability)
- `GET /api/posts` (live IG media) · `POST /api/replace` (image, caption, tags JSON, old_id, delete_old, fit)
- `GET /api/drafts` · `POST /api/drafts` (files[], kind=image|carousel|reel, caption, tags, fit, replace_id, scheduled_at ISO, action=draft|schedule|now) · `POST /api/drafts/{id}` (JSON: caption, scheduled_at, status) · `POST /api/drafts/{id}/publish` · `DELETE /api/drafts/{id}` · `GET /api/drafts/{id}/file/{name}`
- `GET /api/calendar` (scheduled/failed drafts, posted media, conventions; −21d to +90d)
- `GET /api/stats` · `POST /api/stats/refresh` · `GET /api/tips`
- `POST /api/ai/caption` (about, tone, kind, image?) · `POST /api/ai/ideas` (focus)
- `GET/POST /api/settings` (profile{about,audience,voice,language,faceless}, conventions[], hashtag_sets[], templates[])

### SQLite tables
`drafts` (id, kind, caption, files json, tags json, fit, replace_id, scheduled_at UTC, status draft|scheduled|publishing|published|failed, result, media_id, permalink, timestamps),
`media_info` (media_id, timestamp, media_type, product_type, caption, permalink, thumb, latest json),
`media_stats` (media_id, date, data json), `account_daily` (date, data json).

---

## 5. Testing done

Everything was tested **against a mock Graph API + mock Anthropic API** (`test/mock_graph.py`, included at the end).
Verified: setup/token exchange, swap (publish + delete), scheduled post fired by the background loop and
deleted the replaced post, carousel publish, Reel draft → edit → publish, wrong file type rejected, tag
coordinates remapped after padding, stats collection incl. the per-metric fallback, tips, AI captions (with
image) and ideas (faceless rule present in prompt), calendar. The UI rendered on a 390px phone viewport
with no JS errors. Chart labels were resized for mobile, and tooltips are clamped at the edges.

**Not yet tested against the real Instagram or Anthropic APIs.** Docker build not run (no Docker in that
environment). Python files compile.

---

## 6. Setup status for the user (their to-do)

1. Copy `ig-studio/` to `/mnt/user/appdata/ig-studio/src`, edit `docker-compose.yml` (password, PUBLIC_BASE_URL, ANTHROPIC_API_KEY), `docker compose up -d --build`.
2. Public https address: Cloudflare Tunnel (cloudflared container) recommended, or existing reverse proxy.
3. Meta developer app → App ID + secret → Graph API Explorer token with the permissions in §3 → paste into the tool's Connect screen.
4. Fill in Settings (business, conventions, hashtag sets).

An earlier first version was called "ig-schedule-tool" with data at `appdata/ig-schedule-tool/data`. The new
version uses `appdata/ig-studio/data`. Reconnect, or copy `config.json` across.

---

## 7. Open items / next steps

- **Video creation/editing (asked last, not started).** Plan offered:
  1. Make Reels in chat from the user's photos/clips (vertical 9:16, cuts, text overlays, captions, brand colours):
     product showcase, animated convention announcement ("Booth B12 · Dec 19–20"), process timelapse with text,
     sketch→final. **Faceless only.**
  2. Or add a **video maker to IG Studio**: ffmpeg in the container. The user picks photos/clips + a style
     (showcase / countdown / announcement / process) + text (Claude can write it). The server renders an MP4
     straight into Create as a Reel draft. Royalty-free/own audio only (API Reels can't use IG music).
  Waiting on the user to send photos/clips or pick an option.
- First real-world run: check real insight metric names and any Meta permission/menu differences, and confirm `DELETE` works on their account.
- Possible extras: tags on carousel items, Stories publishing, editing draft files, the `alt_text` field for image posts, comment management.
- Business details (what they make, audience, voice, convention names) are still unknown. Ask, or let the user fill Settings.

---

## 8. Complete source code

### `ig-studio/app.py`

```python
"""
IG Studio: a small self-hosted Instagram helper.

- Swap: replace a post (e.g. your convention schedule) with a new one, with tags
- Create / Plan: drafts, scheduling, photos, carousels, Reels
- Stats: per-post and account numbers, stored locally so history goes beyond 90 days
- Ideas: free tips from your numbers + Claude-written ideas and captions

Uses the official Instagram API with Facebook Login.
"""
import asyncio
import json
import logging
import os
import re
import secrets
import shutil
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from fastapi import Body, Depends, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials

import ai
import stats
from insta import (IMAGE_EXT, PUBLIC_BASE_URL, VIDEO_EXT, GraphError, delete_media, graph,
                   list_media, publish)
from store import (DRAFTS_DIR, MEDIA_DIR, get_settings, load_config, one, rows, run,
                   save_config, save_settings, update_config)

APP_USER = os.environ.get("APP_USER", "admin")
APP_PASSWORD = os.environ.get("APP_PASSWORD", "")
COLLECT_EVERY = timedelta(hours=6)
if not APP_PASSWORD:
    raise SystemExit("Set the APP_PASSWORD environment variable before starting.")

log = logging.getLogger("igstudio")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
STATIC = Path(__file__).parent / "static"


# ---------------------------------------------------------------- background work
def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connected_cfg():
    cfg = load_config()
    return cfg if cfg.get("page_token") and cfg.get("ig_user_id") else None


async def run_draft(draft_id: str) -> dict:
    """Publish a stored draft. Updates its row; returns the result dict."""
    d = one("SELECT * FROM drafts WHERE id=?", draft_id)
    cfg = connected_cfg()
    if not d or not cfg:
        raise HTTPException(400, "Draft not found or Instagram not connected.")
    run("UPDATE drafts SET status='publishing', updated_at=? WHERE id=?", now_iso(), draft_id)
    files = [DRAFTS_DIR / draft_id / f for f in json.loads(d["files"])]
    try:
        res = await publish(cfg, d["kind"], files, d["caption"] or "", json.loads(d["tags"]), d["fit"])
    except GraphError as e:
        run("UPDATE drafts SET status='failed', result=?, updated_at=? WHERE id=?",
            f"Not published: {e}", now_iso(), draft_id)
        log.warning("draft %s failed: %s", draft_id, e)
        return {"ok": False, "error": str(e)}
    res["deleted"], res["delete_error"] = await maybe_delete(cfg, d["replace_id"], res["new_id"], True)
    msg = "Published." + (" Old post deleted." if res["deleted"] else "") + \
          (f" Couldn't delete old post: {res['delete_error']}" if res["delete_error"] else "") + \
          (f" {res['note']}" if res.get("note") else "")
    run("UPDATE drafts SET status='published', result=?, media_id=?, permalink=?, updated_at=? WHERE id=?",
        msg, res["new_id"], res["permalink"], now_iso(), draft_id)
    log.info("draft %s published as %s", draft_id, res["new_id"])
    return {"ok": True, **res}


async def maybe_delete(cfg, old_id, new_id, delete_old):
    if not (delete_old and old_id and old_id != new_id):
        return False, None
    try:
        await delete_media(cfg, old_id)
        run("DELETE FROM media_info WHERE media_id=?", old_id)
        if cfg.get("current_schedule_id") == old_id:
            update_config(current_schedule_id=new_id)
        return True, None
    except GraphError as e:
        return False, str(e)


async def background_loop():
    while True:
        try:
            if connected_cfg():
                for d in rows("SELECT id FROM drafts WHERE status='scheduled' AND scheduled_at <= ?", now_iso()):
                    await run_draft(d["id"])
                last = load_config().get("last_collect")
                if not last or datetime.fromisoformat(last) < datetime.now(timezone.utc) - COLLECT_EVERY:
                    log.info("collecting stats: %s", await stats.collect(connected_cfg()))
        except Exception:
            log.exception("background loop error")
        await asyncio.sleep(30)


@asynccontextmanager
async def lifespan(app):
    # a post stuck in 'publishing' after a restart is reported, not retried (it may be live)
    run("UPDATE drafts SET status='failed', result='Interrupted by a restart while publishing. "
        "Check Instagram before retrying.' WHERE status='publishing'")
    task = asyncio.create_task(background_loop())
    yield
    task.cancel()


app = FastAPI(title="IG Studio", docs_url=None, redoc_url=None, lifespan=lifespan)
security = HTTPBasic()


def auth(creds: HTTPBasicCredentials = Depends(security)):
    ok_user = secrets.compare_digest(creds.username.encode(), APP_USER.encode())
    ok_pass = secrets.compare_digest(creds.password.encode(), APP_PASSWORD.encode())
    if not (ok_user and ok_pass):
        raise HTTPException(401, "Wrong login", headers={"WWW-Authenticate": "Basic"})


A = [Depends(auth)]


def require_cfg() -> dict:
    cfg = connected_cfg()
    if not cfg:
        raise HTTPException(400, "Not connected to Instagram yet. Finish setup first.")
    return cfg


def parse_tags(tags: str) -> list[dict]:
    try:
        out = [{"username": str(t["username"]).lstrip("@").strip(), "x": float(t["x"]), "y": float(t["y"])}
               for t in json.loads(tags or "[]") if str(t.get("username", "")).strip()]
    except (ValueError, KeyError, TypeError):
        raise HTTPException(400, "Tags were not in the expected format.")
    if len(out) > 20:
        raise HTTPException(400, "Instagram allows at most 20 tags per post.")
    return out


async def save_uploads(uploads: list[UploadFile], folder: Path) -> list[str]:
    folder.mkdir(parents=True, exist_ok=True)
    names = []
    for i, up in enumerate(uploads):
        ext = Path(up.filename or "").suffix.lower() or ".jpg"
        if ext not in IMAGE_EXT | VIDEO_EXT:
            raise HTTPException(400, f"{up.filename}: only images and MP4/MOV videos are supported.")
        name = f"{i:02d}{ext}"
        with open(folder / name, "wb") as fh:
            shutil.copyfileobj(up.file, fh)
        names.append(name)
    return names


def check_kind(kind: str, names: list[str]):
    vids = [n for n in names if Path(n).suffix in VIDEO_EXT]
    if kind == "image" and (len(names) != 1 or vids):
        raise HTTPException(400, "A photo post needs exactly one image.")
    if kind == "reel" and (len(names) != 1 or not vids):
        raise HTTPException(400, "A Reel needs exactly one MP4 or MOV video.")
    if kind == "carousel" and not 2 <= len(names) <= 10:
        raise HTTPException(400, "A carousel needs 2 to 10 items.")


def to_utc(s: str) -> str | None:
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(400, "Couldn't read the scheduled time.")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=stats.TZ)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------- public routes
MEDIA_NAME = re.compile(r"^[0-9a-f]{32}\.(jpg|mp4|mov)$|^ping\.txt$")


@app.get("/media/{name}")
def media(name: str):
    """Public on purpose: Instagram's servers download files from here."""
    if not MEDIA_NAME.match(name) or not (MEDIA_DIR / name).exists():
        raise HTTPException(404)
    return FileResponse(MEDIA_DIR / name)


@app.get("/healthz", response_class=PlainTextResponse)
def healthz():
    return "ok"


# ---------------------------------------------------------------- app + connection
@app.get("/", response_class=HTMLResponse, dependencies=A)
def index():
    return (STATIC / "index.html").read_text()


@app.get("/api/status", dependencies=A)
def status():
    cfg = load_config()
    return {"connected": bool(cfg.get("page_token")), "username": cfg.get("username"),
            "page_name": cfg.get("page_name"), "current_schedule_id": cfg.get("current_schedule_id"),
            "public_base_url": PUBLIC_BASE_URL, "ai_enabled": ai.enabled(),
            "ai_model": ai.ANTHROPIC_MODEL, "last_collect": cfg.get("last_collect")}


@app.post("/api/setup", dependencies=A)
async def setup(app_id: str = Form(...), app_secret: str = Form(...),
                user_token: str = Form(...), page_id: str = Form("")):
    """Swap a short-lived user token for a non-expiring Page token."""
    try:
        long = await graph("GET", "oauth/access_token", user_token.strip(),
                           grant_type="fb_exchange_token", client_id=app_id.strip(),
                           client_secret=app_secret.strip(), fb_exchange_token=user_token.strip())
        pages = await graph("GET", "me/accounts", long["access_token"],
                            fields="id,name,access_token,instagram_business_account{id,username}")
    except GraphError as e:
        raise HTTPException(502, f"Instagram said: {e}")
    linked = [p for p in pages.get("data", []) if p.get("instagram_business_account")]
    if page_id:
        linked = [p for p in linked if p["id"] == page_id]
    if not linked:
        raise HTTPException(400, "No Facebook Page with a linked Instagram account was found for this "
                                 "login. Check that you ticked the Page when generating the token.")
    if len(linked) > 1 and not page_id:
        return {"choose_page": [{"id": p["id"], "name": p["name"],
                                 "username": p["instagram_business_account"].get("username")} for p in linked]}
    p = linked[0]
    update_config(page_id=p["id"], page_name=p["name"], page_token=p["access_token"],
                  ig_user_id=p["instagram_business_account"]["id"],
                  username=p["instagram_business_account"].get("username"), last_collect=None)
    return {"ok": True, "username": p["instagram_business_account"].get("username"), "page_name": p["name"]}


@app.post("/api/disconnect", dependencies=A)
def disconnect():
    cfg = load_config()
    save_config({"settings": cfg.get("settings", {})})  # keep your settings
    return {"ok": True}


@app.get("/api/selftest", dependencies=A)
async def selftest():
    if not PUBLIC_BASE_URL:
        return {"ok": False, "message": "PUBLIC_BASE_URL is not set."}
    token = secrets.token_hex(8)
    (MEDIA_DIR / "ping.txt").write_text(token)
    url = f"{PUBLIC_BASE_URL}/media/ping.txt"
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as c:
            r = await c.get(url)
        ok = r.status_code == 200 and r.text.strip() == token
        return {"ok": ok, "message": "Public link works." if ok else
                f"Got HTTP {r.status_code} from {url}. Check your tunnel/proxy."}
    except httpx.HTTPError as e:
        return {"ok": False, "message": f"Could not reach {url}: {e}"}


# ---------------------------------------------------------------- posts + swap
@app.get("/api/posts", dependencies=A)
async def posts():
    cfg = require_cfg()
    try:
        return {"posts": await list_media(cfg), "current_schedule_id": cfg.get("current_schedule_id")}
    except GraphError as e:
        raise HTTPException(502, f"Instagram said: {e}")


@app.post("/api/replace", dependencies=A)
async def replace(image: UploadFile = File(...), caption: str = Form(""), tags: str = Form("[]"),
                  old_id: str = Form(""), delete_old: bool = Form(True), fit: str = Form("pad-white")):
    cfg = require_cfg()
    tmp = DRAFTS_DIR / f"swap-{uuid.uuid4().hex}"
    try:
        names = await save_uploads([image], tmp)
        check_kind("image", names)
        try:
            res = await publish(cfg, "image", [tmp / names[0]], caption, parse_tags(tags), fit)
        except GraphError as e:
            raise HTTPException(502, f"New post was NOT published, old post left alone. Instagram said: {e}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    update_config(current_schedule_id=res["new_id"])
    res["deleted"], res["delete_error"] = await maybe_delete(require_cfg(), old_id, res["new_id"], delete_old)
    return {"ok": True, **res}


# ---------------------------------------------------------------- drafts / scheduling
def draft_out(d: dict) -> dict:
    d = dict(d)
    d["files"] = json.loads(d["files"])
    d["tags"] = json.loads(d["tags"])
    return d


@app.get("/api/drafts", dependencies=A)
def list_drafts():
    ds = rows("SELECT * FROM drafts ORDER BY CASE status WHEN 'scheduled' THEN 0 WHEN 'draft' THEN 1 "
              "WHEN 'failed' THEN 2 ELSE 3 END, COALESCE(scheduled_at, updated_at) LIMIT 200")
    return {"drafts": [draft_out(d) for d in ds]}


@app.post("/api/drafts", dependencies=A)
async def create_draft(files: list[UploadFile] = File(...), kind: str = Form("image"),
                       caption: str = Form(""), tags: str = Form("[]"), fit: str = Form("pad-white"),
                       replace_id: str = Form(""), scheduled_at: str = Form(""),
                       action: str = Form("draft")):
    if action not in ("draft", "schedule", "now"):
        raise HTTPException(400, "Unknown action.")
    if len(caption) > 2200:
        raise HTTPException(400, "Caption is longer than Instagram's 2,200 character limit.")
    if action != "draft":
        require_cfg()
    when = to_utc(scheduled_at) if action == "schedule" else None
    if action == "schedule" and not when:
        raise HTTPException(400, "Pick a date and time to schedule.")
    did = uuid.uuid4().hex
    names = await save_uploads(files, DRAFTS_DIR / did)
    try:
        check_kind(kind, names)
    except HTTPException:
        shutil.rmtree(DRAFTS_DIR / did, ignore_errors=True)
        raise
    tag_list = parse_tags(tags) if kind == "image" else []
    run("INSERT INTO drafts(id,kind,caption,files,tags,fit,replace_id,scheduled_at,status) VALUES (?,?,?,?,?,?,?,?,?)",
        did, kind, caption, json.dumps(names), json.dumps(tag_list), fit, replace_id or None, when,
        "scheduled" if action == "schedule" else "draft")
    if action == "now":
        res = await run_draft(did)
        return {"id": did, **res}
    return {"id": did, "ok": True}


@app.post("/api/drafts/{did}", dependencies=A)
def update_draft(did: str, body: dict = Body(...)):
    d = one("SELECT * FROM drafts WHERE id=?", did)
    if not d:
        raise HTTPException(404)
    if d["status"] in ("published", "publishing"):
        raise HTTPException(400, "This post is already published.")
    caption = body.get("caption", d["caption"])
    if len(caption) > 2200:
        raise HTTPException(400, "Caption is longer than Instagram's 2,200 character limit.")
    status_ = body.get("status", d["status"])
    when = to_utc(body["scheduled_at"]) if "scheduled_at" in body else d["scheduled_at"]
    if status_ == "scheduled":
        require_cfg()
        if not when:
            raise HTTPException(400, "Pick a date and time to schedule.")
    elif status_ not in ("draft", "failed"):
        raise HTTPException(400, "Unknown status.")
    run("UPDATE drafts SET caption=?, scheduled_at=?, status=?, result=NULL, updated_at=? WHERE id=?",
        caption, when, status_, now_iso(), did)
    return {"ok": True}


@app.post("/api/drafts/{did}/publish", dependencies=A)
async def publish_draft(did: str):
    d = one("SELECT status FROM drafts WHERE id=?", did)
    if not d:
        raise HTTPException(404)
    if d["status"] in ("published", "publishing"):
        raise HTTPException(400, "Already published or publishing.")
    return await run_draft(did)


@app.delete("/api/drafts/{did}", dependencies=A)
def delete_draft(did: str):
    d = one("SELECT status FROM drafts WHERE id=?", did)
    if d and d["status"] == "publishing":
        raise HTTPException(400, "It's publishing right now.")
    run("DELETE FROM drafts WHERE id=?", did)
    if re.fullmatch(r"[0-9a-f]{32}", did):
        shutil.rmtree(DRAFTS_DIR / did, ignore_errors=True)
    return {"ok": True}


@app.get("/api/drafts/{did}/file/{name}", dependencies=A)
def draft_file(did: str, name: str):
    if not re.fullmatch(r"[0-9a-f]{32}", did) or not re.fullmatch(r"\d{2}\.\w{2,4}", name):
        raise HTTPException(404)
    f = DRAFTS_DIR / did / name
    if not f.exists():
        raise HTTPException(404)
    return FileResponse(f)


@app.get("/api/calendar", dependencies=A)
def calendar():
    start = (datetime.now(timezone.utc) - timedelta(days=21)).strftime("%Y-%m-%d")
    end = (datetime.now(timezone.utc) + timedelta(days=90)).strftime("%Y-%m-%d")
    items = []
    for d in rows("SELECT * FROM drafts WHERE status IN ('scheduled','failed') AND scheduled_at BETWEEN ? AND ?",
                  start, end + "T23:59:59Z"):
        items.append({"type": "scheduled" if d["status"] == "scheduled" else "failed", "when": d["scheduled_at"],
                      "kind": d["kind"], "title": (d["caption"] or "").split("\n")[0][:80], "id": d["id"],
                      "thumb": f"/api/drafts/{d['id']}/file/{json.loads(d['files'])[0]}"})
    for m in rows("SELECT * FROM media_info WHERE timestamp >= ?", start):
        items.append({"type": "posted", "when": m["timestamp"], "kind": stats.fmt_label(m),
                      "title": (m["caption"] or "").split("\n")[0][:80], "permalink": m["permalink"],
                      "thumb": m["thumb"]})
    cons = [c for c in get_settings()["conventions"] if (c.get("end") or c.get("start") or "") >= start]
    return {"items": sorted(items, key=lambda i: i["when"] or ""), "conventions": cons}


# ---------------------------------------------------------------- stats + tips
@app.get("/api/stats", dependencies=A)
def get_stats():
    return stats.summary()


@app.post("/api/stats/refresh", dependencies=A)
async def refresh_stats():
    report = await stats.collect(require_cfg())
    return {"report": report, **stats.summary()}


@app.get("/api/tips", dependencies=A)
def get_tips():
    return {"tips": stats.tips()}


# ---------------------------------------------------------------- AI
@app.post("/api/ai/caption", dependencies=A)
async def ai_caption(about: str = Form(""), tone: str = Form(""), kind: str = Form("photo"),
                     image: UploadFile | None = File(None)):
    tmp = None
    try:
        if image is not None and image.filename and Path(image.filename).suffix.lower() in IMAGE_EXT:
            tmp = DRAFTS_DIR / f"ai-{uuid.uuid4().hex}{Path(image.filename).suffix.lower()}"
            with open(tmp, "wb") as fh:
                shutil.copyfileobj(image.file, fh)
        hashtags = " ".join(h["text"] for h in get_settings()["hashtag_sets"])[:600]
        return await ai.captions(about, tone, kind, tmp, hashtags)
    except ai.AIError as e:
        raise HTTPException(502, str(e))
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)


@app.post("/api/ai/ideas", dependencies=A)
async def ai_ideas(focus: str = Form("")):
    try:
        return await ai.ideas(focus)
    except ai.AIError as e:
        raise HTTPException(502, str(e))


# ---------------------------------------------------------------- settings
@app.get("/api/settings", dependencies=A)
def read_settings():
    return get_settings()


@app.post("/api/settings", dependencies=A)
def write_settings(body: dict = Body(...)):
    s = get_settings()
    if isinstance(body.get("profile"), dict):
        s["profile"].update({k: v for k, v in body["profile"].items()
                             if k in ("about", "audience", "voice", "language", "faceless")})
    for key in ("conventions", "hashtag_sets", "templates"):
        if isinstance(body.get(key), list):
            items = []
            for it in body[key][:100]:
                if isinstance(it, dict):
                    it = {k: str(v)[:3000] for k, v in it.items()}
                    it.setdefault("id", uuid.uuid4().hex[:8])
                    items.append(it)
            s[key] = items
    save_settings(s)
    return s
```

### `ig-studio/insta.py`

```python
"""Talking to the Instagram API (with Facebook Login) and preparing media."""
import asyncio
import json
import os
import shutil
import time
import uuid
from pathlib import Path

import httpx
from PIL import Image, ImageOps

from store import MEDIA_DIR

GRAPH_VERSION = os.environ.get("GRAPH_VERSION", "v26.0")
GRAPH_BASE = os.environ.get("GRAPH_BASE", "https://graph.facebook.com").rstrip("/")
GRAPH = f"{GRAPH_BASE}/{GRAPH_VERSION}"
PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "").rstrip("/")
MEDIA_KEEP_SECONDS = 3 * 24 * 3600

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".gif", ".bmp", ".tif", ".tiff"}
VIDEO_EXT = {".mp4", ".mov"}


class GraphError(Exception):
    pass


async def graph(method: str, path: str, token: str, **params):
    params["access_token"] = token
    async with httpx.AsyncClient(timeout=120) as client:
        if method == "POST":
            r = await client.post(f"{GRAPH}/{path}", data=params)
        else:
            r = await client.request(method, f"{GRAPH}/{path}", params=params)
    try:
        body = r.json()
    except ValueError:
        raise GraphError(f"Instagram returned {r.status_code}: {r.text[:300]}")
    if r.status_code >= 400 or (isinstance(body, dict) and "error" in body):
        err = body.get("error", {}) if isinstance(body, dict) else {}
        raise GraphError(err.get("error_user_msg") or err.get("message") or r.text[:300])
    return body


# ---------------------------------------------------------------- media prep
MIN_RATIO, MAX_RATIO = 4 / 5, 1.91
MAX_WIDTH = 1440


def prepare_image(src: Path, fit: str, tags: list[dict] | None = None):
    """Make an Instagram-safe JPEG in the public media folder.
    Returns (path, remapped_tags, note)."""
    tags = tags or []
    img = ImageOps.exif_transpose(Image.open(src)).convert("RGB")
    w, h = img.size
    ratio = w / h
    note = ""
    px = [(t["x"] * w, t["y"] * h, t["username"]) for t in tags]

    if ratio < MIN_RATIO or ratio > MAX_RATIO:
        target = MIN_RATIO if ratio < MIN_RATIO else MAX_RATIO
        if fit == "crop":
            if ratio < MIN_RATIO:
                nh = round(w / target); top = (h - nh) // 2
                img = img.crop((0, top, w, top + nh))
                px = [(x, y - top, u) for x, y, u in px]
            else:
                nw = round(h * target); left = (w - nw) // 2
                img = img.crop((left, 0, left + nw, h))
                px = [(x - left, y, u) for x, y, u in px]
            note = "Image was cropped to fit Instagram's shape limits."
        else:
            colour = (0, 0, 0) if fit == "pad-black" else (255, 255, 255)
            if ratio < MIN_RATIO:
                nw = round(h * target); left = (nw - w) // 2
                canvas = Image.new("RGB", (nw, h), colour); canvas.paste(img, (left, 0))
                px = [(x + left, y, u) for x, y, u in px]
            else:
                nh = round(w / target); top = (nh - h) // 2
                canvas = Image.new("RGB", (w, nh), colour); canvas.paste(img, (0, top))
                px = [(x, y + top, u) for x, y, u in px]
            img = canvas
            note = "Borders were added so the whole image fits Instagram's shape limits."

    W, H = img.size
    new_tags = [{"username": u, "x": round(x / W, 4), "y": round(y / H, 4)}
                for x, y, u in px if 0 <= x / W <= 1 and 0 <= y / H <= 1]
    if len(new_tags) < len(tags):
        note += " Some tags fell outside the cropped area and were dropped."
    if W > MAX_WIDTH:
        img = img.resize((MAX_WIDTH, round(H * MAX_WIDTH / W)), Image.LANCZOS)
    out = MEDIA_DIR / f"{uuid.uuid4().hex}.jpg"
    img.save(out, "JPEG", quality=92, optimize=True)
    return out, new_tags, note.strip()


def publish_copy_video(src: Path) -> Path:
    out = MEDIA_DIR / f"{uuid.uuid4().hex}{src.suffix.lower()}"
    shutil.copyfile(src, out)
    return out


def public_url(p: Path) -> str:
    return f"{PUBLIC_BASE_URL}/media/{p.name}"


def cleanup_media():
    cutoff = time.time() - MEDIA_KEEP_SECONDS
    for f in MEDIA_DIR.glob("*"):
        if f.is_file() and f.stat().st_mtime < cutoff:
            f.unlink(missing_ok=True)


# ---------------------------------------------------------------- publishing
async def _wait(cid: str, token: str, seconds: int):
    deadline = time.time() + seconds
    while time.time() < deadline:
        st = await graph("GET", cid, token, fields="status_code,status")
        code = st.get("status_code")
        if code in ("FINISHED", "PUBLISHED"):
            return
        if code in ("ERROR", "EXPIRED"):
            raise GraphError(f"Instagram couldn't process the file ({st.get('status', code)}).")
        await asyncio.sleep(3)
    raise GraphError("Instagram took too long to process the file. Try again.")


async def publish(cfg: dict, kind: str, files: list[Path], caption: str,
                  tags: list[dict] | None = None, fit: str = "pad-white") -> dict:
    """Publish a post. files are original uploads; they are prepared here.
    Raises GraphError (nothing was published) or returns result dict."""
    if not PUBLIC_BASE_URL:
        raise GraphError("PUBLIC_BASE_URL is not set, so Instagram can't fetch the file.")
    if len(caption) > 2200:
        raise GraphError("Caption is longer than Instagram's 2,200 character limit.")
    cleanup_media()
    ig, token = cfg["ig_user_id"], cfg["page_token"]
    notes = []

    if kind == "image":
        jpg, tags, note = prepare_image(files[0], fit, tags)
        notes.append(note)
        params = {"image_url": public_url(jpg), "caption": caption}
        if tags:
            params["user_tags"] = json.dumps(tags)
        cid = (await graph("POST", f"{ig}/media", token, **params))["id"]
        await _wait(cid, token, 90)

    elif kind == "carousel":
        if not 2 <= len(files) <= 10:
            raise GraphError("A carousel needs between 2 and 10 items.")
        children = []
        for f in files:
            if f.suffix.lower() in VIDEO_EXT:
                p = publish_copy_video(f)
                c = await graph("POST", f"{ig}/media", token, media_type="VIDEO",
                                video_url=public_url(p), is_carousel_item="true")
                await _wait(c["id"], token, 600)
            else:
                jpg, _, note = prepare_image(f, fit)
                notes.append(note)
                c = await graph("POST", f"{ig}/media", token,
                                image_url=public_url(jpg), is_carousel_item="true")
            children.append(c["id"])
        cid = (await graph("POST", f"{ig}/media", token, media_type="CAROUSEL",
                           children=",".join(children), caption=caption))["id"]
        await _wait(cid, token, 120)

    elif kind == "reel":
        p = publish_copy_video(files[0])
        cid = (await graph("POST", f"{ig}/media", token, media_type="REELS",
                           video_url=public_url(p), caption=caption,
                           share_to_feed="true"))["id"]
        await _wait(cid, token, 900)
    else:
        raise GraphError(f"Unknown post type {kind}")

    pub = await graph("POST", f"{ig}/media_publish", token, creation_id=cid)
    new_id = pub["id"]
    permalink = None
    try:
        permalink = (await graph("GET", new_id, token, fields="permalink")).get("permalink")
    except GraphError:
        pass
    note = " ".join(n for n in dict.fromkeys(notes) if n)
    return {"new_id": new_id, "permalink": permalink, "note": note,
            "config_issue": pub.get("config_issue")}


async def delete_media(cfg: dict, media_id: str):
    await graph("DELETE", media_id, cfg["page_token"])


async def list_media(cfg: dict, limit: int = 30) -> list[dict]:
    res = await graph("GET", f"{cfg['ig_user_id']}/media", cfg["page_token"],
                      fields="id,caption,media_type,media_product_type,media_url,"
                             "thumbnail_url,permalink,timestamp,like_count,comments_count",
                      limit=limit)
    return res.get("data", [])
```

### `ig-studio/stats.py`

```python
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
            out.append({"icon": "⏰", "text": f"It's been {days} days since your last post. "
                        "Posting regularly (2-4 times a week) helps Instagram show you to more people."})
    elif not posts:
        out.append({"icon": "📸", "text": "No post stats yet. Press Refresh on the Stats tab after connecting."})

    upcoming = rows("SELECT scheduled_at FROM drafts WHERE status='scheduled' AND scheduled_at >= ?",
                    datetime.now(timezone.utc).isoformat()[:19])
    week = [u for u in upcoming if u["scheduled_at"] <= (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()[:19]]
    if posts and not week:
        out.append({"icon": "🗓️", "text": "Nothing scheduled for the next 7 days. "
                    "Batch-write 2-3 posts in one sitting and schedule them."})

    fmts = [f for f in s["by_format"] if f["count"] >= 2 and f["avg_reach"]]
    if len(fmts) >= 2:
        best = max(fmts, key=lambda f: f["avg_reach"])
        worst = min(fmts, key=lambda f: f["avg_reach"])
        if worst["avg_reach"] and best["avg_reach"] / worst["avg_reach"] >= 1.3:
            out.append({"icon": "📈", "text": f"Your {best['format']}s reach about "
                        f"{best['avg_reach'] / worst['avg_reach']:.1f}× more people than your "
                        f"{worst['format']}s. Lean into {best['format']}s."})
    elif posts and not any(p["format"] == "Reel" for p in posts):
        faceless = settings["profile"].get("faceless", True)
        out.append({"icon": "🎬", "text": "You haven't posted a Reel yet. Reels are Instagram's main way "
                    "to reach non-followers" + (
                        ", and they don't need your face: a hands-only process clip, a table-setup "
                        "timelapse, or product close-ups with text on screen all work."
                        if faceless else ": try a process clip or a table-setup timelapse.")})

    wd = [w for w in s["by_weekday"] if w["count"] >= 2 and w["avg_engagement"] is not None]
    if len(wd) >= 3:
        best = max(wd, key=lambda w: w["avg_engagement"])
        out.append({"icon": "📅", "text": f"Your posts on {best['day']} get the most interaction so far "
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
            out.append({"icon": "🎪", "text": f"{c['name']} is in {d} days. " + (
                "Plan an announcement, a sneak peek of new items and your booth info." if not before else
                f"You have {len(before)} post(s) scheduled before it. Add a 'see you tomorrow' post the day before.")})
        elif 0 <= (now.date() - end).days <= 4:
            out.append({"icon": "🙏", "text": f"{c['name']} just ended. A thank-you/recap post with photos "
                        "from your table usually does well, and tag the convention."})

    if s["top_posts"] and s["top_posts"][0]["reach"]:
        t = s["top_posts"][0]
        cap = (t["caption"] or "").split("\n")[0][:60]
        out.append({"icon": "⭐", "text": f"Your best recent post ({t['format']}, {t['reach']} reached): "
                    f"“{cap}”. Something similar could work again."})

    if not settings["profile"].get("about"):
        out.append({"icon": "✍️", "text": "Fill in 'About your business' in Settings so AI suggestions "
                    "match what you make and how you talk."})
    if (s["followers_now"] or 0) < 100:
        out.append({"icon": "🌱", "text": "Under 100 followers Instagram hides some stats (like when "
                    "followers are online), so best-time tips here come from your own posts' results."})
    return out
```

### `ig-studio/ai.py`

```python
"""Suggestions written by Claude (Anthropic API)."""
import base64
import io
import json
import os
import re
from datetime import datetime
from pathlib import Path

import httpx
from PIL import Image, ImageOps

from stats import TZ, summary
from store import get_settings, rows

ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5-5")
ANTHROPIC_BASE = os.environ.get("ANTHROPIC_BASE", "https://api.anthropic.com").rstrip("/")


class AIError(Exception):
    pass


def enabled() -> bool:
    return bool(ANTHROPIC_API_KEY)


def _image_block(path: Path) -> dict:
    img = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    img.thumbnail((1024, 1024))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                        "data": base64.b64encode(buf.getvalue()).decode()}}


def _profile_text() -> str:
    s = get_settings()
    p = s["profile"]
    lines = [
        f"Business / what they make: {p.get('about') or '(not filled in)'}",
        f"Target audience: {p.get('audience') or '(not filled in)'}",
        f"Voice / tone: {p.get('voice') or '(not filled in)'}",
        f"Write captions in: {p.get('language') or 'English'}",
    ]
    if p.get("faceless", True):
        lines.append("HARD RULE: the creator does NOT show their face and does NOT appear or talk on "
                     "camera. Never suggest selfies, face reveals, talking-head videos, 'get ready with "
                     "me', or anything requiring them on screen. Good alternatives: hands-only process "
                     "shots, product close-ups, flat lays, table/booth setup, timelapses, screen "
                     "recordings, text-on-screen Reels with trending audio, optional voiceover.")
    today = datetime.now(TZ).date()
    cons = []
    for c in s["conventions"]:
        if (c.get("end") or c.get("start") or "") >= today.isoformat():
            cons.append(f"- {c.get('name')} {c.get('start')}–{c.get('end') or c.get('start')}"
                        f" in {c.get('location') or '?'}" + (f", booth {c['booth']}" if c.get("booth") else ""))
    lines.append("Upcoming conventions:\n" + ("\n".join(cons) if cons else "- none listed"))
    lines.append(f"Today is {today.strftime('%A %d %B %Y')}.")
    return "\n".join(lines)


def _stats_text() -> str:
    s = summary()
    out = [f"Followers: {s['followers_now']}", f"Posts in last 30 days: {s['posts_30d']}",
           f"Average reach per post (30d): {s['avg_reach_30d']}"]
    for f in s["by_format"]:
        out.append(f"{f['format']}: {f['count']} posts, avg reach {f['avg_reach']}, avg interactions {f['avg_engagement']}")
    out.append("Top posts:")
    for p in s["top_posts"][:5]:
        out.append(f"- [{p['format']}, {p['local_time']}] reach {p['reach']}, interactions {p['engagement']}: "
                   f"{(p['caption'] or '')[:160]!r}")
    out.append("Most recent posts:")
    for p in s["recent_posts"][:6]:
        out.append(f"- [{p['format']}, {p['local_time']}] reach {p['reach']}: {(p['caption'] or '')[:100]!r}")
    wd = [f"{w['day']}: {w['count']} posts, avg interactions {w['avg_engagement']}" for w in s["by_weekday"] if w["count"]]
    out.append("By weekday posted: " + "; ".join(wd))
    sched = rows("SELECT kind, scheduled_at, substr(caption,1,80) AS c FROM drafts "
                 "WHERE status='scheduled' ORDER BY scheduled_at LIMIT 10")
    out.append("Already scheduled: " + ("; ".join(f"{r['scheduled_at'][:16]} {r['kind']}: {r['c']!r}" for r in sched) or "nothing"))
    return "\n".join(out)


async def _ask(system: str, content: list, max_tokens: int = 2000) -> dict:
    if not enabled():
        raise AIError("No ANTHROPIC_API_KEY set on the container.")
    async with httpx.AsyncClient(timeout=120) as c:
        r = await c.post(f"{ANTHROPIC_BASE}/v1/messages",
                         headers={"x-api-key": ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01",
                                  "content-type": "application/json"},
                         json={"model": ANTHROPIC_MODEL, "max_tokens": max_tokens, "system": system,
                               "messages": [{"role": "user", "content": content}]})
    if r.status_code >= 400:
        try:
            msg = r.json()["error"]["message"]
        except Exception:
            msg = r.text[:300]
        raise AIError(f"Claude API error: {msg}")
    text = "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise AIError("Claude's answer couldn't be read. Try again.")
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        raise AIError("Claude's answer couldn't be read. Try again.")


SYSTEM = ("You are a friendly, practical Instagram coach for a small independent creator who sells "
          "at conventions. Be specific to their business, avoid generic marketing fluff, keep captions "
          "natural and human (no walls of emoji, no cringe). Respond with JSON only.")


async def captions(about: str, tone: str, kind: str, image: Path | None, hashtags_hint: str) -> dict:
    prompt = (f"{_profile_text()}\n\nWrite 3 different Instagram caption options for a {kind} post.\n"
              f"What the post is about: {about or '(see image)'}\n"
              f"Desired tone for this post: {tone or 'match their usual voice'}\n"
              f"Their saved hashtags (reuse relevant ones): {hashtags_hint or 'none'}\n\n"
              "Each caption: a strong first line (hook), 1-4 short lines, a light call to action "
              "(save/share/comment/visit booth/link in bio) where it fits. Keep hashtags OUT of the "
              "caption text; suggest them separately (8-15, mix of niche and broader, no banned/spammy tags).\n"
              'JSON shape: {"captions": [{"label": "short style name", "text": "..."}], '
              '"hashtags": ["#tag", ...], "alt_text": "one-sentence image description for accessibility"}')
    content = [_image_block(image)] if image else []
    content.append({"type": "text", "text": prompt})
    return await _ask(SYSTEM, content, 1500)


async def ideas(focus: str) -> dict:
    prompt = (f"{_profile_text()}\n\nTheir Instagram stats (small account, treat patterns as hints, not proof):\n"
              f"{_stats_text()}\n\nFocus requested: {focus or 'general growth and convention promotion'}\n\n"
              "Give: (1) 3-5 short pieces of advice based on their actual numbers and situation; "
              "(2) 6 concrete post ideas they could make this week or for their next convention. "
              "For each idea give the format (Photo, Carousel or Reel), a suggested day and time "
              "(local, based on their data if any, otherwise sensible defaults), why it should work, "
              "and a ready-to-edit caption starter. Respect any hard rules above.\n"
              'JSON shape: {"advice": ["..."], "ideas": [{"title": "...", "format": "Reel", '
              '"when": "Thu 19:00", "why": "...", "how": "what to shoot/make, 1-2 sentences", '
              '"caption": "..."}]}')
    return await _ask(SYSTEM, [{"type": "text", "text": prompt}], 3000)
```

### `ig-studio/store.py`

```python
"""Settings (config.json) and the SQLite database for drafts and stats."""
import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
MEDIA_DIR = DATA_DIR / "media"      # public: Instagram fetches from here
DRAFTS_DIR = DATA_DIR / "drafts"    # private: files of saved/scheduled posts
CONFIG_FILE = DATA_DIR / "config.json"
DB_FILE = DATA_DIR / "app.db"

for d in (MEDIA_DIR, DRAFTS_DIR):
    d.mkdir(parents=True, exist_ok=True)

DEFAULT_SETTINGS = {
    "profile": {"about": "", "audience": "", "voice": "", "language": "English",
                "faceless": True},   # never suggest showing face / talking on camera
    "conventions": [],      # {id, name, start, end, location, booth}
    "hashtag_sets": [],     # {id, name, text}
    "templates": [],        # {id, name, text}
}

_lock = threading.Lock()


# ---------------------------------------------------------------- config
def load_config() -> dict:
    if CONFIG_FILE.exists():
        return json.loads(CONFIG_FILE.read_text())
    return {}


def save_config(cfg: dict):
    with _lock:
        tmp = CONFIG_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(cfg, indent=2))
        os.chmod(tmp, 0o600)
        tmp.replace(CONFIG_FILE)


def update_config(**changes):
    cfg = load_config()
    cfg.update(changes)
    save_config(cfg)
    return cfg


def get_settings() -> dict:
    s = json.loads(json.dumps(DEFAULT_SETTINGS))
    saved = load_config().get("settings", {})
    for k, v in saved.items():
        if isinstance(v, dict) and isinstance(s.get(k), dict):
            s[k].update(v)
        else:
            s[k] = v
    return s


def save_settings(settings: dict):
    cfg = load_config()
    cfg["settings"] = settings
    save_config(cfg)


# ---------------------------------------------------------------- database
SCHEMA = """
CREATE TABLE IF NOT EXISTS drafts (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,              -- image | carousel | reel
  caption TEXT DEFAULT '',
  files TEXT DEFAULT '[]',         -- json list of file names in drafts/<id>/
  tags TEXT DEFAULT '[]',          -- json list (single image only)
  fit TEXT DEFAULT 'pad-white',
  replace_id TEXT,                 -- delete this post after publishing
  scheduled_at TEXT,               -- UTC ISO, null = plain draft
  status TEXT DEFAULT 'draft',     -- draft | scheduled | publishing | published | failed
  result TEXT,
  media_id TEXT,
  permalink TEXT,
  created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
  updated_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE TABLE IF NOT EXISTS media_info (
  media_id TEXT PRIMARY KEY,
  timestamp TEXT, media_type TEXT, product_type TEXT,
  caption TEXT, permalink TEXT, thumb TEXT,
  latest TEXT DEFAULT '{}'         -- json of latest metrics
);
CREATE TABLE IF NOT EXISTS media_stats (
  media_id TEXT, date TEXT, data TEXT,
  PRIMARY KEY (media_id, date)
);
CREATE TABLE IF NOT EXISTS account_daily (
  date TEXT PRIMARY KEY, data TEXT
);
"""


def _connect():
    con = sqlite3.connect(DB_FILE, timeout=30)
    con.row_factory = sqlite3.Row
    return con


with _connect() as _c:
    _c.executescript(SCHEMA)


@contextmanager
def db():
    con = _connect()
    try:
        yield con
        con.commit()
    finally:
        con.close()


def rows(sql, *args) -> list[dict]:
    with db() as con:
        return [dict(r) for r in con.execute(sql, args).fetchall()]


def one(sql, *args):
    r = rows(sql, *args)
    return r[0] if r else None


def run(sql, *args):
    with db() as con:
        con.execute(sql, args)


def merge_account_day(date: str, data: dict):
    with db() as con:
        r = con.execute("SELECT data FROM account_daily WHERE date=?", (date,)).fetchone()
        cur = json.loads(r["data"]) if r else {}
        cur.update(data)
        con.execute("INSERT OR REPLACE INTO account_daily(date, data) VALUES (?,?)",
                    (date, json.dumps(cur)))
```

### `ig-studio/static/index.html`

```html
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#16131c">
<title>IG Studio</title>
<style>
  :root {
    --bg: #16131c; --card: #211d29; --line: #342e40; --text: #f2eef7; --muted: #a49cb2;
    --accent: #ff7a59; --accent2: #ffb347; --ok: #5fd39a; --bad: #ff6b81; --r: 14px;
  }
  * { box-sizing: border-box; }
  html { -webkit-text-size-adjust: 100%; }
  body { margin: 0; background: var(--bg); color: var(--text);
         font: 16px/1.45 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
         padding: env(safe-area-inset-top) 0 calc(84px + env(safe-area-inset-bottom)); }
  header { padding: 18px 18px 2px; max-width: 680px; margin: 0 auto; display: flex; justify-content: space-between; align-items: baseline; gap: 10px; }
  header h1 { margin: 0; font-size: 22px; letter-spacing: -.02em; }
  header p { margin: 0; color: var(--muted); font-size: 13px; text-align: right; }
  main { max-width: 680px; margin: 0 auto; padding: 0 12px; }
  .card { background: var(--card); border: 1px solid var(--line); border-radius: var(--r); padding: 16px; margin: 12px 0; }
  .card h2 { margin: 0 0 6px; font-size: 17px; display: flex; gap: 10px; align-items: center; }
  .card h3 { margin: 14px 0 6px; font-size: 15px; }
  .step { width: 24px; height: 24px; border-radius: 50%; display: inline-grid; place-items: center;
          background: linear-gradient(135deg, var(--accent), var(--accent2)); color: #1b1020; font-size: 13px; font-weight: 700; flex: none; }
  .hint { color: var(--muted); font-size: 14px; margin: 0 0 10px; }
  label { display: block; font-size: 14px; color: var(--muted); margin: 10px 0 4px; }
  input[type=text], input[type=password], input[type=date], input[type=datetime-local], textarea, select {
    width: 100%; background: #17141e; color: var(--text); border: 1px solid var(--line);
    border-radius: 10px; padding: 11px 12px; font: inherit; color-scheme: dark; }
  textarea { min-height: 140px; resize: vertical; }
  button { font: inherit; border: 0; border-radius: 10px; padding: 10px 14px; cursor: pointer; background: #2f2939; color: var(--text); }
  button.primary { background: linear-gradient(135deg, var(--accent), var(--accent2)); color: #1b1020; font-weight: 700; }
  button.small { padding: 6px 10px; font-size: 14px; }
  button.danger { background: rgba(255,107,129,.15); color: #ffb3bf; }
  button.big { width: 100%; padding: 15px; font-size: 17px; margin-top: 4px; }
  button:disabled { opacity: .5; cursor: default; }
  .row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  .grow { flex: 1; min-width: 0; }
  .grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; }
  .post { position: relative; aspect-ratio: 1; border-radius: 8px; overflow: hidden; border: 2px solid transparent; background: #17141e; padding: 0; }
  .post img { width: 100%; height: 100%; object-fit: cover; display: block; }
  .post.sel { border-color: var(--accent); }
  .badge { position: absolute; left: 4px; top: 4px; background: rgba(0,0,0,.72); font-size: 11px; padding: 2px 6px; border-radius: 6px; }
  .post.sel::after { content: "✓"; position: absolute; right: 5px; top: 3px; color: var(--accent); font-weight: 800; text-shadow: 0 0 4px #000; }
  .sel-outline { outline: 2px solid var(--accent); }
  .drop { border: 2px dashed var(--line); border-radius: var(--r); padding: 24px 14px; text-align: center; color: var(--muted); display: block; cursor: pointer; }
  .stage { position: relative; display: none; border-radius: 10px; overflow: hidden; touch-action: manipulation; user-select: none; }
  .stage img { width: 100%; display: block; }
  .dot { position: absolute; transform: translate(-50%, -100%); background: rgba(0,0,0,.82); color: #fff; font-size: 13px;
         padding: 4px 8px; border-radius: 8px; white-space: nowrap; pointer-events: none; }
  .dot::after { content: ""; position: absolute; left: 50%; bottom: -6px; transform: translateX(-50%); border: 6px solid transparent; border-top-color: rgba(0,0,0,.82); border-bottom: 0; }
  .tagbox { display: none; margin-top: 10px; }
  .chips { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 8px; }
  .chip { background: #2f2939; border-radius: 999px; padding: 5px 6px 5px 12px; font-size: 14px; display: inline-flex; gap: 6px; align-items: center; }
  .chip button { padding: 2px 8px; border-radius: 999px; background: #3d3549; }
  .check { display: flex; gap: 10px; align-items: flex-start; margin: 10px 0; color: var(--text); }
  .check input { width: 20px; height: 20px; margin-top: 2px; accent-color: var(--accent); flex: none; }
  .count { font-size: 12px; color: var(--muted); }
  .msg { border-radius: 10px; padding: 12px; margin-top: 10px; font-size: 15px; display: none; }
  .msg.ok { background: rgba(95,211,154,.12); border: 1px solid var(--ok); display: block; }
  .msg.bad { background: rgba(255,107,129,.12); border: 1px solid var(--bad); display: block; }
  .msg.info { background: #2a2433; border: 1px solid var(--line); display: block; }
  a { color: var(--accent2); }
  .hidden { display: none !important; }
  details summary { cursor: pointer; color: var(--muted); font-size: 14px; }
  .seg { display: flex; background: #17141e; border: 1px solid var(--line); border-radius: 10px; padding: 3px; gap: 3px; }
  .seg button { flex: 1; background: transparent; padding: 8px; }
  .seg button.on { background: #3a3246; font-weight: 600; }
  .strip { display: flex; gap: 6px; overflow-x: auto; padding-bottom: 4px; }
  .strip .th { width: 84px; height: 84px; flex: none; border-radius: 8px; overflow: hidden; background: #17141e; display: grid; place-items: center; font-size: 26px; position: relative; }
  .strip .th img { width: 100%; height: 100%; object-fit: cover; }
  .strip .th span { position: absolute; left: 4px; top: 2px; font-size: 11px; background: rgba(0,0,0,.7); border-radius: 5px; padding: 0 5px; }
  video.prev { width: 100%; border-radius: 10px; max-height: 60vh; background: #000; }
  .opt { background: #17141e; border: 1px solid var(--line); border-radius: 10px; padding: 12px; margin-top: 8px; }
  .opt .lbl { font-size: 12px; color: var(--accent2); text-transform: uppercase; letter-spacing: .05em; }
  .opt p { margin: 4px 0 8px; white-space: pre-wrap; }
  /* nav */
  nav { position: fixed; left: 0; right: 0; bottom: 0; background: rgba(22,19,28,.96); backdrop-filter: blur(8px);
        border-top: 1px solid var(--line); padding: 6px 4px calc(6px + env(safe-area-inset-bottom)); z-index: 5; }
  nav .in { max-width: 680px; margin: 0 auto; display: grid; grid-template-columns: repeat(6, 1fr); }
  nav button { background: none; padding: 4px 0; display: flex; flex-direction: column; align-items: center; gap: 1px; font-size: 11px; color: var(--muted); }
  nav button b { font-size: 20px; font-weight: 400; line-height: 1.2; filter: grayscale(1) opacity(.7); }
  nav button.on { color: var(--text); }
  nav button.on b { filter: none; }
  /* stats */
  .tiles { display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px; }
  .tile { background: #17141e; border: 1px solid var(--line); border-radius: 12px; padding: 12px; }
  .tile .v { font-size: 26px; font-weight: 700; letter-spacing: -.02em; }
  .tile .k { font-size: 13px; color: var(--muted); }
  table { width: 100%; border-collapse: collapse; font-size: 14px; }
  th, td { text-align: left; padding: 7px 4px; border-bottom: 1px solid var(--line); }
  th { color: var(--muted); font-weight: 500; }
  td.n, th.n { text-align: right; font-variant-numeric: tabular-nums; }
  .chart { position: relative; }
  .chart svg { width: 100%; height: auto; display: block; overflow: visible; }
  .tip { position: absolute; pointer-events: none; background: #0f0d14; border: 1px solid var(--line); border-radius: 8px;
         padding: 6px 9px; font-size: 13px; white-space: nowrap; transform: translate(-50%, -110%); display: none; z-index: 2; }
  .plist { display: flex; flex-direction: column; gap: 8px; }
  .pitem { display: flex; gap: 10px; align-items: center; }
  .pitem img { width: 54px; height: 54px; border-radius: 8px; object-fit: cover; background: #17141e; flex: none; }
  .pitem .meta { font-size: 13px; color: var(--muted); }
  .pitem .cap { font-size: 14px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  /* plan */
  .day { margin-top: 14px; font-size: 13px; color: var(--muted); text-transform: uppercase; letter-spacing: .05em; }
  .ev { display: flex; gap: 10px; align-items: center; padding: 8px 0; border-bottom: 1px solid var(--line); }
  .ev img, .ev .ph { width: 46px; height: 46px; border-radius: 8px; object-fit: cover; background: #17141e; flex: none; display: grid; place-items: center; }
  .pill { font-size: 11px; padding: 2px 7px; border-radius: 999px; background: #3a3246; white-space: nowrap; }
  .pill.scheduled { background: rgba(255,179,71,.18); color: var(--accent2); }
  .pill.posted, .pill.published { background: rgba(95,211,154,.15); color: var(--ok); }
  .pill.failed { background: rgba(255,107,129,.15); color: #ffb3bf; }
  .con { background: linear-gradient(135deg, rgba(255,122,89,.18), rgba(255,179,71,.12)); border: 1px solid rgba(255,179,71,.35);
         border-radius: 10px; padding: 9px 12px; margin-top: 8px; font-size: 14px; }
  .tips li { margin: 0 0 10px; list-style: none; display: flex; gap: 10px; }
  .tips { padding: 0; margin: 0; }
  .idea { background: #17141e; border: 1px solid var(--line); border-radius: 12px; padding: 12px; margin-top: 10px; }
  .idea h4 { margin: 0 0 4px; font-size: 16px; }
  .idea .why { font-size: 14px; color: var(--muted); margin: 4px 0; }
  .item { display: flex; gap: 8px; align-items: flex-start; padding: 8px 0; border-bottom: 1px solid var(--line); }
  .item .grow div:first-child { font-weight: 600; }
  .item .grow div + div { font-size: 13px; color: var(--muted); white-space: pre-wrap; }
  .spin { display: inline-block; width: 14px; height: 14px; border: 2px solid var(--muted); border-top-color: transparent; border-radius: 50%; animation: s 1s linear infinite; vertical-align: -2px; }
  @keyframes s { to { transform: rotate(360deg); } }
</style>
</head>
<body>
<header>
  <h1>IG Studio</h1>
  <p id="who">Loading…</p>
</header>
<main>

<!-- ======================= SETUP ======================= -->
<section class="card hidden" id="setup">
  <h2>Connect Instagram</h2>
  <p class="hint">One-time setup. The README explains how to get these three values from Meta.</p>
  <label>App ID</label><input type="text" id="appId" inputmode="numeric" autocomplete="off">
  <label>App secret</label><input type="password" id="appSecret" autocomplete="off">
  <label>Access token (from Graph API Explorer)</label><textarea id="userToken" style="min-height:90px"></textarea>
  <div id="pagePick" class="hidden"><label>Which account?</label><select id="pageId"></select></div>
  <div class="row" style="margin-top:12px"><button class="primary" id="connectBtn">Connect</button></div>
  <div class="msg" id="setupMsg"></div>
</section>

<!-- ======================= SWAP ======================= -->
<div class="tab hidden" id="tab-swap">
  <section class="card">
    <h2><span class="step">1</span>Old post to replace</h2>
    <p class="hint">Tap the post to replace, for example your current convention schedule. It's deleted only after the new one is live.</p>
    <div class="grid" id="swapPosts"></div>
    <div class="row" style="margin-top:10px">
      <button id="swapNone">Don't replace anything, just post</button>
      <button id="swapReload" aria-label="Reload posts">↻</button>
    </div>
  </section>
  <section class="card">
    <h2><span class="step">2</span>New image</h2>
    <label class="drop" id="swapDrop">📷 Tap to choose the new image
      <input type="file" id="swapFile" accept="image/*" hidden></label>
    <div class="stage" id="swapStage"><img id="swapPreview" alt="New image preview"></div>
    <div class="tagbox" id="swapTagbox"><div class="row">
      <input type="text" id="swapTagName" placeholder="@username" autocapitalize="off" autocorrect="off" class="grow">
      <button class="primary" id="swapTagAdd">Tag</button><button id="swapTagCancel">✕</button></div></div>
    <p class="hint hidden" id="swapTagHint" style="margin-top:10px">Tap the image where you want to tag someone.</p>
    <div class="chips" id="swapChips"></div>
    <div class="row hidden" id="swapChange" style="margin-top:10px"><button id="swapChangeBtn">Choose a different image</button></div>
  </section>
  <section class="card">
    <h2><span class="step">3</span>Caption</h2>
    <textarea id="swapCaption" maxlength="2200" placeholder="Write a caption…"></textarea>
    <div class="row" style="justify-content:space-between; margin-top:6px">
      <button id="swapUseOld" class="small" disabled>Use old caption</button>
      <span class="count" id="swapCount">0 / 2200</span>
    </div>
    <label class="check"><input type="checkbox" id="swapDelete" checked>
      <span>Delete the old post once the new one is live<br><span class="hint">Its likes and comments go with it.</span></span></label>
    <label>If the image is too tall or wide for Instagram</label>
    <select id="swapFit">
      <option value="pad-white">Add white borders (keeps everything visible)</option>
      <option value="pad-black">Add black borders</option>
      <option value="crop">Crop the middle</option>
    </select>
    <button class="primary big" id="swapGo" disabled style="margin-top:14px">Replace post</button>
    <div class="msg" id="swapResult"></div>
  </section>
</div>

<!-- ======================= CREATE ======================= -->
<div class="tab hidden" id="tab-create">
  <section class="card">
    <h2>New post</h2>
    <div class="seg" id="kindSeg">
      <button data-k="image" class="on">Photo</button><button data-k="carousel">Carousel</button><button data-k="reel">Reel</button>
    </div>
    <label class="drop" id="cDrop" style="margin-top:12px"><span id="cDropText">📷 Tap to choose a photo</span>
      <input type="file" id="cFile" hidden></label>
    <div class="stage" id="cStage"><img id="cPreview" alt="Photo preview"></div>
    <div class="tagbox" id="cTagbox"><div class="row">
      <input type="text" id="cTagName" placeholder="@username" autocapitalize="off" autocorrect="off" class="grow">
      <button class="primary" id="cTagAdd">Tag</button><button id="cTagCancel">✕</button></div></div>
    <p class="hint hidden" id="cTagHint" style="margin-top:10px">Tap the photo to tag people.</p>
    <div class="chips" id="cChips"></div>
    <div class="strip hidden" id="cStrip"></div>
    <video class="prev hidden" id="cVideo" controls playsinline muted></video>
    <div class="row hidden" id="cChange" style="margin-top:10px"><button id="cChangeBtn">Choose different files</button></div>
  </section>

  <section class="card">
    <h2>Caption</h2>
    <div class="row" style="margin-bottom:8px">
      <button class="small primary" id="aiOpen">✨ Write with AI</button>
      <select id="insHash" class="grow" style="width:auto; padding:7px 10px; font-size:14px"><option value="">+ Hashtag set</option></select>
      <select id="insTpl" class="grow" style="width:auto; padding:7px 10px; font-size:14px"><option value="">+ Template</option></select>
    </div>
    <div id="aiPanel" class="opt hidden">
      <label style="margin-top:0">What's this post about?</label>
      <input type="text" id="aiAbout" placeholder="e.g. new holographic stickers, restock for Dutch Comic Con">
      <label>Tone</label>
      <select id="aiTone">
        <option value="">My usual voice</option><option>Playful</option><option>Hype / announcement</option>
        <option>Cozy and personal</option><option>Informative</option><option>Short and punchy</option>
      </select>
      <p class="hint" style="margin-top:8px">If you've picked a photo, Claude looks at it too.</p>
      <button class="primary" id="aiGo">Suggest captions</button>
      <div id="aiOut"></div>
    </div>
    <textarea id="cCaption" maxlength="2200" placeholder="Write a caption…" style="margin-top:8px"></textarea>
    <div class="count" id="cCount" style="text-align:right">0 / 2200</div>
  </section>

  <section class="card">
    <h2>When</h2>
    <label style="margin-top:0">Schedule for</label>
    <input type="datetime-local" id="cWhen">
    <details style="margin-top:12px"><summary>More options</summary>
      <label>After posting, delete this older post (optional)</label>
      <select id="cReplace"><option value="">Don't delete anything</option></select>
      <label>If a photo is too tall or wide</label>
      <select id="cFit"><option value="pad-white">Add white borders</option><option value="pad-black">Add black borders</option><option value="crop">Crop the middle</option></select>
    </details>
    <div class="row" style="margin-top:14px">
      <button id="cDraft">Save draft</button>
      <button id="cSchedule" class="grow">Schedule</button>
      <button id="cNow" class="primary grow">Post now</button>
    </div>
    <div class="msg" id="cResult"></div>
  </section>
</div>

<!-- ======================= PLAN ======================= -->
<div class="tab hidden" id="tab-plan">
  <section class="card">
    <div class="row" style="justify-content:space-between"><h2 style="margin:0">Calendar</h2><button class="small" id="planReload">↻</button></div>
    <div id="planCons"></div>
    <div id="planAgenda"><p class="hint">Loading…</p></div>
    <details style="margin-top:12px"><summary>Recently posted</summary><div id="planPast"></div></details>
  </section>
  <section class="card">
    <h2>Drafts & scheduled</h2>
    <div id="draftList"><p class="hint">Loading…</p></div>
  </section>
</div>

<!-- ======================= STATS ======================= -->
<div class="tab hidden" id="tab-stats">
  <section class="card">
    <div class="row" style="justify-content:space-between">
      <h2 style="margin:0">Overview</h2>
      <button class="small" id="statsRefresh">↻ Refresh</button>
    </div>
    <p class="hint" id="statsWhen" style="margin-top:4px"></p>
    <div class="tiles" id="statTiles"></div>
    <div id="acct30" class="hint" style="margin-top:10px"></div>
  </section>
  <section class="card">
    <h2>Followers</h2>
    <div class="chart" id="folChart"></div>
  </section>
  <section class="card">
    <h2>What works</h2>
    <h3>By format</h3>
    <table id="fmtTable"></table>
    <h3>Interactions by day you posted</h3>
    <p class="hint">Average likes + comments + saves + shares per post. Small samples, so treat these as hints.</p>
    <div class="chart" id="wdChart"></div>
    <h3>By time of day</h3>
    <table id="slotTable"></table>
  </section>
  <section class="card">
    <h2>Top posts</h2>
    <div class="plist" id="topPosts"></div>
  </section>
</div>

<!-- ======================= IDEAS ======================= -->
<div class="tab hidden" id="tab-ideas">
  <section class="card">
    <h2>Quick tips</h2>
    <p class="hint">Based on your own numbers and calendar. Free, no AI.</p>
    <ul class="tips" id="tips"></ul>
  </section>
  <section class="card">
    <h2>✨ Ideas from Claude</h2>
    <p class="hint">Uses your stats, conventions and business profile (Settings).</p>
    <input type="text" id="ideaFocus" placeholder="Optional focus, e.g. promote my booth at Heroes Dutch Comic Con">
    <button class="primary big" id="ideaGo" style="margin-top:10px">Get ideas</button>
    <div id="ideaOut"></div>
  </section>
</div>

<!-- ======================= SETTINGS ======================= -->
<div class="tab hidden" id="tab-settings">
  <section class="card">
    <h2>About your business</h2>
    <p class="hint">Claude uses this to write captions and ideas that sound like you.</p>
    <label>What do you make / sell?</label><textarea id="sAbout" style="min-height:80px" placeholder="e.g. Original fantasy art prints, stickers and enamel pins. I sell at Dutch and Belgian cons."></textarea>
    <label>Who's your audience?</label><input type="text" id="sAudience" placeholder="e.g. anime & fantasy fans, 18-35">
    <label>Your voice</label><input type="text" id="sVoice" placeholder="e.g. warm, a bit nerdy, light humour">
    <label>Caption language</label><input type="text" id="sLang" placeholder="English">
    <label class="check"><input type="checkbox" id="sFaceless" checked>
      <span>Never suggest showing my face or me on video<br><span class="hint">Ideas stick to hands-only clips, product shots, timelapses and text-on-screen Reels.</span></span></label>
    <button class="primary" id="sSaveProfile">Save</button> <span class="count" id="sSaved"></span>
  </section>

  <section class="card">
    <h2>Conventions</h2>
    <div id="conList"></div>
    <details style="margin-top:10px"><summary>+ Add convention</summary>
      <label>Name</label><input type="text" id="conName" placeholder="Heroes Dutch Comic Con">
      <div class="row"><div class="grow"><label>Start</label><input type="date" id="conStart"></div>
        <div class="grow"><label>End</label><input type="date" id="conEnd"></div></div>
      <label>Location</label><input type="text" id="conLoc" placeholder="Jaarbeurs, Utrecht">
      <label>Booth / table</label><input type="text" id="conBooth" placeholder="Artist Alley B12">
      <button class="primary" id="conAdd" style="margin-top:10px">Add</button>
    </details>
  </section>

  <section class="card">
    <h2>Hashtag sets</h2>
    <div id="hashList"></div>
    <details style="margin-top:10px"><summary>+ Add hashtag set</summary>
      <label>Name</label><input type="text" id="hashName" placeholder="Convention">
      <label>Hashtags</label><textarea id="hashText" style="min-height:70px" placeholder="#artistalley #comiccon #dutchartist"></textarea>
      <button class="primary" id="hashAdd" style="margin-top:10px">Add</button>
    </details>
  </section>

  <section class="card">
    <h2>Caption templates</h2>
    <div id="tplList"></div>
    <details style="margin-top:10px"><summary>+ Add template</summary>
      <label>Name</label><input type="text" id="tplName" placeholder="Convention footer">
      <label>Text</label><textarea id="tplText" style="min-height:80px" placeholder="📍 Find me at {booth}&#10;🛒 Shop link in bio"></textarea>
      <button class="primary" id="tplAdd" style="margin-top:10px">Add</button>
    </details>
  </section>

  <section class="card">
    <h2>Connection</h2>
    <p class="hint" id="connInfo"></p>
    <div class="row">
      <button id="testBtn">Test public link</button>
      <button id="disconnectBtn" class="danger">Disconnect</button>
    </div>
    <div class="msg" id="testMsg"></div>
  </section>
</div>
</main>

<nav class="hidden" id="nav"><div class="in">
  <button data-t="swap"><b>🔁</b>Swap</button>
  <button data-t="create"><b>➕</b>Create</button>
  <button data-t="plan"><b>🗓️</b>Plan</button>
  <button data-t="stats"><b>📊</b>Stats</button>
  <button data-t="ideas"><b>💡</b>Ideas</button>
  <button data-t="settings"><b>⚙️</b>Settings</button>
</div></nav>

<script>
const $ = id => document.getElementById(id);
const S = { status: null, posts: null, settings: null };

async function api(path, opts = {}) {
  if (opts.json) { opts.body = JSON.stringify(opts.json); opts.headers = { "content-type": "application/json" }; opts.method = opts.method || "POST"; delete opts.json; }
  const r = await fetch(path, opts);
  let body; try { body = await r.json(); } catch { body = { detail: r.statusText }; }
  if (!r.ok) throw new Error(typeof body.detail === "string" ? body.detail : ("Error " + r.status));
  return body;
}
const show = (el, kind, html) => { el.className = "msg " + kind; el.innerHTML = html; };
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const num = v => v == null ? "–" : (Math.abs(v) >= 1000 ? (v / 1000).toFixed(1).replace(/\.0$/, "") + "k" : String(Math.round(v * 10) / 10));
const pct = v => v == null ? "–" : (v * 100).toFixed(1) + "%";
const fmtWhen = iso => new Date(iso).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const dayKey = iso => new Date(iso).toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" });
const localInput = d => { const p = n => String(n).padStart(2, "0"); return `${d.getFullYear()}-${p(d.getMonth()+1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`; };
const busy = (btn, on, label) => { if (on) { btn.dataset.l = btn.innerHTML; btn.innerHTML = '<span class="spin"></span> ' + (label || ""); btn.disabled = true; } else { btn.innerHTML = btn.dataset.l || btn.innerHTML; btn.disabled = false; } };

// ---------------------------------------------------------------- tagging helper
class Tagger {
  constructor(p) { Object.assign(this, p); this.tags = []; this.pending = null;
    this.stage.onclick = e => this.tap(e);
    this.add.onclick = () => this.commit();
    this.input.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); this.commit(); } };
    this.cancel.onclick = () => { this.pending = null; this.box.style.display = "none"; this.render(); };
  }
  reset() { this.tags = []; this.pending = null; this.box.style.display = "none"; this.render(); }
  tap(e) {
    const r = this.img.getBoundingClientRect();
    const x = (e.clientX - r.left) / r.width, y = (e.clientY - r.top) / r.height;
    if (x < 0 || x > 1 || y < 0 || y > 1) return;
    if (this.tags.length >= 20) { alert("Instagram allows at most 20 tags."); return; }
    this.pending = { x, y }; this.box.style.display = "block"; this.input.value = ""; this.input.focus(); this.render();
  }
  commit() {
    const u = this.input.value.trim().replace(/^@/, "");
    if (!u || !this.pending) return;
    this.tags.push({ username: u, ...this.pending }); this.pending = null; this.box.style.display = "none"; this.render();
  }
  render() {
    this.stage.querySelectorAll(".dot").forEach(d => d.remove());
    const all = this.tags.map(t => ({ ...t, label: "@" + t.username }));
    if (this.pending) all.push({ ...this.pending, label: "＋" });
    for (const t of all) { const d = document.createElement("div"); d.className = "dot"; d.textContent = t.label;
      d.style.left = t.x * 100 + "%"; d.style.top = t.y * 100 + "%"; this.stage.appendChild(d); }
    this.chips.innerHTML = this.tags.map((t, i) => `<span class="chip">@${esc(t.username)}<button data-i="${i}" aria-label="Remove">✕</button></span>`).join("");
    this.chips.querySelectorAll("button").forEach(b => b.onclick = () => { this.tags.splice(+b.dataset.i, 1); this.render(); });
  }
}

// ---------------------------------------------------------------- tabs
const loaders = {};
let current = null;
function go(tab) {
  current = tab;
  document.querySelectorAll(".tab").forEach(t => t.classList.add("hidden"));
  $("tab-" + tab).classList.remove("hidden");
  document.querySelectorAll("nav button").forEach(b => b.classList.toggle("on", b.dataset.t === tab));
  try { localStorage.setItem("tab", tab); } catch {}
  window.scrollTo(0, 0);
  loaders[tab]?.();
}
document.querySelectorAll("nav button").forEach(b => b.onclick = () => go(b.dataset.t));

async function getPosts(force) {
  if (!S.posts || force) { const r = await api("/api/posts"); S.posts = r.posts; S.status.current_schedule_id = r.current_schedule_id; }
  return S.posts;
}
async function getSettings(force) { if (!S.settings || force) S.settings = await api("/api/settings"); return S.settings; }
const thumbOf = p => p.media_type === "VIDEO" ? p.thumbnail_url : p.media_url;

// ---------------------------------------------------------------- boot
async function boot() {
  S.status = await api("/api/status");
  if (!S.status.connected) { $("who").textContent = "Not connected"; $("setup").classList.remove("hidden"); return; }
  $("who").textContent = "@" + (S.status.username || "?");
  $("nav").classList.remove("hidden");
  let t = "swap"; try { t = localStorage.getItem("tab") || "swap"; } catch {}
  go($("tab-" + t) ? t : "swap");
}

$("connectBtn").onclick = async () => {
  const fd = new FormData();
  fd.append("app_id", $("appId").value); fd.append("app_secret", $("appSecret").value); fd.append("user_token", $("userToken").value);
  if (!$("pagePick").classList.contains("hidden")) fd.append("page_id", $("pageId").value);
  busy($("connectBtn"), true, "Connecting"); show($("setupMsg"), "info", "Connecting…");
  try {
    const r = await api("/api/setup", { method: "POST", body: fd });
    if (r.choose_page) {
      $("pageId").innerHTML = r.choose_page.map(p => `<option value="${esc(p.id)}">@${esc(p.username)} (${esc(p.name)})</option>`).join("");
      $("pagePick").classList.remove("hidden");
      show($("setupMsg"), "info", "You have several linked accounts. Pick one and press Connect again.");
    } else { show($("setupMsg"), "ok", "Connected as @" + esc(r.username) + "!"); setTimeout(() => location.reload(), 900); }
  } catch (e) { show($("setupMsg"), "bad", esc(e.message)); }
  busy($("connectBtn"), false);
};

// ================================================================ SWAP
const sw = { oldId: null, oldCaption: "", file: null };
const swTag = new Tagger({ stage: $("swapStage"), img: $("swapPreview"), chips: $("swapChips"), box: $("swapTagbox"),
  input: $("swapTagName"), add: $("swapTagAdd"), cancel: $("swapTagCancel") });
loaders.swap = async (force) => {
  $("swapPosts").innerHTML = '<p class="hint">Loading your posts…</p>';
  try {
    await getPosts(force); renderSwapPosts();
    if (!sw.oldId) { const cur = S.posts.find(p => p.id === S.status.current_schedule_id); if (cur) swSelect(cur.id); }
  } catch (e) { $("swapPosts").innerHTML = `<div class="msg bad">${esc(e.message)}</div>`; }
};
function renderSwapPosts() {
  $("swapPosts").innerHTML = S.posts.map(p => {
    const b = p.id === S.status.current_schedule_id ? "current schedule" : (p.media_type === "VIDEO" ? "video" : p.media_type === "CAROUSEL_ALBUM" ? "carousel" : "");
    return `<button class="post ${p.id === sw.oldId ? "sel" : ""}" data-id="${esc(p.id)}">${thumbOf(p) ? `<img src="${esc(thumbOf(p))}" alt="" loading="lazy">` : ""}${b ? `<span class="badge">${b}</span>` : ""}</button>`;
  }).join("") || '<p class="hint">No posts yet.</p>';
  $("swapPosts").querySelectorAll(".post").forEach(b => b.onclick = () => swSelect(b.dataset.id));
  $("swapNone").classList.toggle("sel-outline", sw.oldId === null);
}
function swSelect(id) {
  sw.oldId = sw.oldId === id ? null : id;
  const p = S.posts.find(x => x.id === sw.oldId);
  sw.oldCaption = p ? (p.caption || "") : "";
  $("swapUseOld").disabled = !sw.oldCaption;
  if (p && !$("swapCaption").value.trim()) { $("swapCaption").value = sw.oldCaption; swCount(); }
  renderSwapPosts(); swGo();
}
$("swapNone").onclick = () => { sw.oldId = null; sw.oldCaption = ""; $("swapUseOld").disabled = true; renderSwapPosts(); swGo(); };
$("swapReload").onclick = () => loaders.swap(true);
$("swapFile").onchange = e => {
  const f = e.target.files[0]; if (!f) return;
  sw.file = f; $("swapPreview").src = URL.createObjectURL(f);
  $("swapStage").style.display = "block"; $("swapDrop").style.display = "none";
  $("swapTagHint").classList.remove("hidden"); $("swapChange").classList.remove("hidden");
  swTag.reset(); swGo();
};
$("swapChangeBtn").onclick = () => $("swapFile").click();
const swCount = () => $("swapCount").textContent = $("swapCaption").value.length + " / 2200";
$("swapCaption").oninput = swCount;
$("swapUseOld").onclick = () => { $("swapCaption").value = sw.oldCaption; swCount(); };
function swGo() { $("swapGo").disabled = !sw.file; $("swapGo").textContent = sw.oldId ? "Replace post" : "Post"; }
$("swapGo").onclick = async () => {
  const del = sw.oldId && $("swapDelete").checked;
  const summary = (sw.oldId ? (del ? "Post the new image, then DELETE the old post." : "Post the new image (old post stays).") : "Post the new image.")
    + (swTag.tags.length ? `\nTagging: ${swTag.tags.map(t => "@" + t.username).join(", ")}` : "");
  if (!confirm(summary + "\n\nGo ahead?")) return;
  const fd = new FormData();
  fd.append("image", sw.file); fd.append("caption", $("swapCaption").value); fd.append("tags", JSON.stringify(swTag.tags));
  fd.append("old_id", sw.oldId || ""); fd.append("delete_old", del ? "true" : "false"); fd.append("fit", $("swapFit").value);
  busy($("swapGo"), true, "Posting… (~30s)");
  show($("swapResult"), "info", "Uploading and waiting for Instagram to process the image…");
  try {
    const r = await api("/api/replace", { method: "POST", body: fd });
    show($("swapResult"), "ok", resultHtml(r));
    sw.file = null; sw.oldId = null; $("swapFile").value = ""; $("swapCaption").value = ""; swCount();
    $("swapStage").style.display = "none"; $("swapDrop").style.display = "block";
    $("swapTagHint").classList.add("hidden"); $("swapChange").classList.add("hidden"); swTag.reset();
    loaders.swap(true);
  } catch (e) { show($("swapResult"), "bad", "❌ " + esc(e.message)); }
  busy($("swapGo"), false); swGo();
};
function resultHtml(r) {
  let h = "✅ Live on Instagram" + (r.permalink ? `: <a href="${esc(r.permalink)}" target="_blank" rel="noopener">open post</a>` : "") + ".";
  if (r.deleted) h += "<br>🗑️ Old post deleted.";
  if (r.delete_error) h += `<br>⚠️ Couldn't delete the old post: ${esc(r.delete_error)}. You can delete it in the app.`;
  if (r.config_issue) h += `<br>⚠️ Instagram noted: ${esc(r.config_issue)} (e.g. some tags didn't stick).`;
  if (r.note) h += `<br><span class="hint">${esc(r.note)}</span>`;
  return h;
}

// ================================================================ CREATE
const cr = { kind: "image", files: [] };
const cTag = new Tagger({ stage: $("cStage"), img: $("cPreview"), chips: $("cChips"), box: $("cTagbox"),
  input: $("cTagName"), add: $("cTagAdd"), cancel: $("cTagCancel") });
const kindText = { image: "📷 Tap to choose a photo", carousel: "🖼️ Tap to choose 2–10 photos/videos", reel: "🎬 Tap to choose a video (MP4/MOV)" };
function setKind(k) {
  cr.kind = k;
  document.querySelectorAll("#kindSeg button").forEach(b => b.classList.toggle("on", b.dataset.k === k));
  $("cDropText").textContent = kindText[k];
  $("cFile").multiple = k === "carousel";
  $("cFile").accept = k === "image" ? "image/*" : k === "reel" ? "video/mp4,video/quicktime" : "image/*,video/mp4,video/quicktime";
  clearFiles();
}
document.querySelectorAll("#kindSeg button").forEach(b => b.onclick = () => setKind(b.dataset.k));
function clearFiles() {
  cr.files = []; $("cFile").value = ""; cTag.reset();
  ["cStage"].forEach(i => $(i).style.display = "none");
  ["cStrip", "cVideo", "cChange", "cTagHint"].forEach(i => $(i).classList.add("hidden"));
  $("cDrop").style.display = "block";
}
$("cFile").onchange = e => {
  const fs = [...e.target.files]; if (!fs.length) return;
  if (cr.kind === "carousel" && (fs.length < 2 || fs.length > 10)) { alert("Pick between 2 and 10 files for a carousel."); return; }
  cr.files = fs; cTag.reset(); $("cDrop").style.display = "none"; $("cChange").classList.remove("hidden");
  if (cr.kind === "image") { $("cPreview").src = URL.createObjectURL(fs[0]); $("cStage").style.display = "block"; $("cTagHint").classList.remove("hidden"); }
  else if (cr.kind === "reel") { $("cVideo").src = URL.createObjectURL(fs[0]); $("cVideo").classList.remove("hidden"); }
  else {
    $("cStrip").innerHTML = fs.map((f, i) => f.type.startsWith("video") ? `<div class="th">🎬<span>${i + 1}</span></div>`
      : `<div class="th"><img src="${URL.createObjectURL(f)}" alt=""><span>${i + 1}</span></div>`).join("");
    $("cStrip").classList.remove("hidden");
  }
};
$("cChangeBtn").onclick = () => $("cFile").click();
const cCount = () => $("cCount").textContent = $("cCaption").value.length + " / 2200";
$("cCaption").oninput = cCount;
function insertText(t) { const c = $("cCaption"); c.value = c.value.trimEnd() + (c.value.trim() ? "\n\n" : "") + t; cCount(); }

loaders.create = async () => {
  const s = await getSettings();
  $("insHash").innerHTML = '<option value="">+ Hashtag set</option>' + s.hashtag_sets.map((h, i) => `<option value="${i}">${esc(h.name)}</option>`).join("");
  $("insTpl").innerHTML = '<option value="">+ Template</option>' + s.templates.map((t, i) => `<option value="${i}">${esc(t.name)}</option>`).join("");
  if (!$("cWhen").value) { const d = new Date(Date.now() + 864e5); d.setHours(19, 0, 0, 0); $("cWhen").value = localInput(d); }
  try {
    await getPosts();
    const keep = $("cReplace").value;
    $("cReplace").innerHTML = '<option value="">Don\'t delete anything</option>' + S.posts.map(p =>
      `<option value="${esc(p.id)}">${p.id === S.status.current_schedule_id ? "⭐ " : ""}${esc(new Date(p.timestamp).toLocaleDateString())}: ${esc((p.caption || "(no caption)").slice(0, 50))}</option>`).join("");
    $("cReplace").value = keep;
  } catch {}
};
$("insHash").onchange = e => { if (e.target.value !== "") insertText(S.settings.hashtag_sets[+e.target.value].text); e.target.value = ""; };
$("insTpl").onchange = e => { if (e.target.value !== "") insertText(S.settings.templates[+e.target.value].text); e.target.value = ""; };

$("aiOpen").onclick = () => {
  if (!S.status.ai_enabled) { alert("Add ANTHROPIC_API_KEY to the container settings to use AI (see README)."); return; }
  $("aiPanel").classList.toggle("hidden");
};
$("aiGo").onclick = async () => {
  const fd = new FormData();
  fd.append("about", $("aiAbout").value); fd.append("tone", $("aiTone").value);
  fd.append("kind", { image: "photo", carousel: "carousel", reel: "Reel" }[cr.kind]);
  const img = cr.files.find(f => f.type.startsWith("image")); if (img) fd.append("image", img);
  busy($("aiGo"), true, "Thinking…"); $("aiOut").innerHTML = "";
  try {
    const r = await api("/api/ai/caption", { method: "POST", body: fd });
    let h = (r.captions || []).map((c, i) => `<div class="opt"><div class="lbl">${esc(c.label || "Option " + (i + 1))}</div><p>${esc(c.text)}</p><button class="small primary" data-c="${i}">Use this</button></div>`).join("");
    if (r.hashtags?.length) h += `<div class="opt"><div class="lbl">Hashtags</div><p>${esc(r.hashtags.join(" "))}</p><button class="small" id="aiTags">Add hashtags</button></div>`;
    if (r.alt_text) h += `<p class="hint" style="margin-top:8px">Image description: ${esc(r.alt_text)}</p>`;
    $("aiOut").innerHTML = h;
    $("aiOut").querySelectorAll("[data-c]").forEach(b => b.onclick = () => { $("cCaption").value = r.captions[+b.dataset.c].text; cCount(); });
    if ($("aiTags")) $("aiTags").onclick = () => insertText(r.hashtags.join(" "));
  } catch (e) { $("aiOut").innerHTML = `<div class="msg bad">${esc(e.message)}</div>`; }
  busy($("aiGo"), false);
};

async function submitCreate(action, btn) {
  if (!cr.files.length) { alert("Choose a file first."); return; }
  if (action === "schedule") {
    if (!$("cWhen").value) { alert("Pick a date and time."); return; }
    if (new Date($("cWhen").value) < new Date()) { alert("That time is in the past."); return; }
  }
  if (action === "now" && !confirm("Post this to Instagram right now?" + ($("cReplace").value ? "\nThe selected old post will be deleted afterwards." : ""))) return;
  const fd = new FormData();
  cr.files.forEach(f => fd.append("files", f));
  fd.append("kind", cr.kind); fd.append("caption", $("cCaption").value); fd.append("tags", JSON.stringify(cTag.tags));
  fd.append("fit", $("cFit").value); fd.append("replace_id", $("cReplace").value); fd.append("action", action);
  if (action === "schedule") fd.append("scheduled_at", new Date($("cWhen").value).toISOString());
  busy(btn, true, action === "now" ? "Posting…" : "Saving…");
  show($("cResult"), "info", action === "now" ? "Uploading and waiting for Instagram… Reels can take a few minutes." : "Saving…");
  try {
    const r = await api("/api/drafts", { method: "POST", body: fd });
    if (action === "now") { if (r.ok) show($("cResult"), "ok", resultHtml(r)); else throw new Error(r.error); }
    else show($("cResult"), "ok", action === "schedule" ? `🗓️ Scheduled for ${esc(fmtWhen($("cWhen").value))}. See the Plan tab.` : "💾 Saved as a draft. Find it on the Plan tab.");
    clearFiles(); $("cCaption").value = ""; cCount(); $("cReplace").value = ""; S.posts = null;
  } catch (e) { show($("cResult"), "bad", "❌ " + esc(e.message)); }
  busy(btn, false);
}
$("cDraft").onclick = () => submitCreate("draft", $("cDraft"));
$("cSchedule").onclick = () => submitCreate("schedule", $("cSchedule"));
$("cNow").onclick = () => submitCreate("now", $("cNow"));

// ================================================================ PLAN
loaders.plan = async () => {
  try {
    const [cal, dr] = await Promise.all([api("/api/calendar"), api("/api/drafts")]);
    const now = new Date(), todayStr = now.toISOString().slice(0, 10);
    $("planCons").innerHTML = cal.conventions.filter(c => (c.end || c.start) >= todayStr).map(c => {
      const d = Math.ceil((new Date(c.start) - now) / 864e5);
      return `<div class="con">🎪 <b>${esc(c.name)}</b>, ${esc(c.start)}${c.end && c.end !== c.start ? " – " + esc(c.end) : ""}${c.booth ? " · " + esc(c.booth) : ""}<br><span class="hint">${d > 0 ? `in ${d} day${d === 1 ? "" : "s"}` : "happening now"}</span></div>`;
    }).join("");
    const up = cal.items.filter(i => i.type !== "posted" && new Date(i.when) >= new Date(now - 864e5));
    $("planAgenda").innerHTML = up.length ? agenda(up) : '<p class="hint" style="margin-top:10px">Nothing scheduled. Use Create, or get ideas on the Ideas tab.</p>';
    const past = cal.items.filter(i => i.type === "posted").reverse();
    $("planPast").innerHTML = past.length ? agenda(past) : '<p class="hint">No posts in the last 3 weeks.</p>';
    renderDrafts(dr.drafts);
  } catch (e) { $("planAgenda").innerHTML = `<div class="msg bad">${esc(e.message)}</div>`; }
};
$("planReload").onclick = () => loaders.plan();
function agenda(items) {
  let h = "", last = "";
  for (const i of items) {
    const k = dayKey(i.when); if (k !== last) { h += `<div class="day">${esc(k)}</div>`; last = k; }
    const t = new Date(i.when).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
    const img = i.thumb && !/\.(mp4|mov)$/i.test(i.thumb) ? `<img src="${esc(i.thumb)}" alt="" loading="lazy">` : `<div class="ph">${i.kind === "reel" || i.kind === "Reel" ? "🎬" : "🖼️"}</div>`;
    h += `<div class="ev">${img}<div class="grow"><div class="cap" style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc(i.title || "(no caption)")}</div>
      <div class="hint" style="margin:0">${t} · ${esc(i.kind)} ${i.permalink ? `· <a href="${esc(i.permalink)}" target="_blank" rel="noopener">view</a>` : ""}</div></div><span class="pill ${i.type}">${i.type}</span></div>`;
  }
  return h;
}
function renderDrafts(list) {
  const open = list.filter(d => d.status !== "published");
  const done = list.filter(d => d.status === "published").slice(-5).reverse();
  if (!open.length && !done.length) { $("draftList").innerHTML = '<p class="hint">No drafts yet.</p>'; return; }
  $("draftList").innerHTML = open.map(d => {
    const f = d.files[0], isImg = !/\.(mp4|mov)$/i.test(f);
    return `<div class="item" data-id="${d.id}">
      ${isImg ? `<img src="/api/drafts/${d.id}/file/${esc(f)}" alt="" style="width:54px;height:54px;border-radius:8px;object-fit:cover">` : '<div class="ev"><div class="ph">🎬</div></div>'}
      <div class="grow"><div>${esc((d.caption || "(no caption)").split("\n")[0].slice(0, 60))}</div>
        <div>${esc(d.kind)}${d.files.length > 1 ? ` · ${d.files.length} items` : ""} · ${d.scheduled_at && d.status === "scheduled" ? "🗓️ " + esc(fmtWhen(d.scheduled_at)) : "not scheduled"}${d.replace_id ? " · replaces a post" : ""}</div>
        ${d.result && d.status === "failed" ? `<div style="color:#ffb3bf">${esc(d.result)}</div>` : ""}
        <div class="edit hidden" style="margin-top:8px">
          <textarea class="eCap" maxlength="2200" style="min-height:110px">${esc(d.caption || "")}</textarea>
          <label>Time</label><input type="datetime-local" class="eWhen" value="${d.scheduled_at ? localInput(new Date(d.scheduled_at)) : ""}">
          <div class="row" style="margin-top:8px">
            <button class="small primary eSched">${d.status === "scheduled" ? "Save" : "Schedule"}</button>
            ${d.status === "scheduled" ? '<button class="small eUnsched">Unschedule</button>' : '<button class="small eSave">Save draft</button>'}
            <button class="small eNow">Post now</button><button class="small danger eDel">Delete</button>
          </div></div></div>
      <span class="pill ${d.status}">${d.status}</span></div>`;
  }).join("") + (done.length ? `<details style="margin-top:10px"><summary>Recently published from here</summary>${done.map(d =>
    `<div class="item"><div class="grow"><div>${esc((d.caption || "").split("\n")[0].slice(0, 60) || "(no caption)")}</div><div>${esc(d.result || "")} ${d.permalink ? `<a href="${esc(d.permalink)}" target="_blank" rel="noopener">view</a>` : ""}</div></div></div>`).join("")}</details>` : "");
  $("draftList").querySelectorAll(".item[data-id]").forEach(el => {
    const id = el.dataset.id, q = s => el.querySelector(s);
    el.querySelector(".grow > div").onclick = () => q(".edit").classList.toggle("hidden");
    el.querySelector(".grow > div").style.cursor = "pointer";
    const save = async (status, btn) => {
      const body = { caption: q(".eCap").value, status };
      if (q(".eWhen").value) body.scheduled_at = new Date(q(".eWhen").value).toISOString();
      if (status === "scheduled" && (!q(".eWhen").value || new Date(q(".eWhen").value) < new Date())) { alert("Pick a time in the future."); return; }
      busy(btn, true); try { await api(`/api/drafts/${id}`, { json: body }); loaders.plan(); } catch (e) { alert(e.message); busy(btn, false); }
    };
    q(".eSched").onclick = e => save("scheduled", e.target);
    if (q(".eUnsched")) q(".eUnsched").onclick = e => save("draft", e.target);
    if (q(".eSave")) q(".eSave").onclick = e => save("draft", e.target);
    q(".eNow").onclick = async e => {
      if (!confirm("Post this to Instagram right now?")) return;
      await api(`/api/drafts/${id}`, { json: { caption: q(".eCap").value } }).catch(() => {});
      busy(e.target, true, "Posting…");
      try { const r = await api(`/api/drafts/${id}/publish`, { method: "POST" }); if (!r.ok) alert("Not posted: " + r.error); S.posts = null; loaders.plan(); }
      catch (err) { alert(err.message); busy(e.target, false); }
    };
    q(".eDel").onclick = async () => { if (!confirm("Delete this draft? (Nothing on Instagram is touched.)")) return; await api(`/api/drafts/${id}`, { method: "DELETE" }); loaders.plan(); };
  });
}

// ================================================================ STATS
loaders.stats = async () => { renderStats(await api("/api/stats")); };
$("statsRefresh").onclick = async () => {
  busy($("statsRefresh"), true, "Fetching");
  try { renderStats(await api("/api/stats/refresh", { method: "POST" })); } catch (e) { alert(e.message); }
  busy($("statsRefresh"), false);
};
function renderStats(s) {
  $("statsWhen").textContent = s.last_collect ? "Updated " + fmtWhen(s.last_collect) + " · refreshes automatically every 6 hours" : "No data yet. Press Refresh.";
  $("statTiles").innerHTML = [
    ["Followers", num(s.followers_now)], ["Posts (30 days)", num(s.posts_30d)],
    ["Avg reach / post (30d)", num(s.avg_reach_30d)], ["Interaction rate (30d)", pct(s.avg_rate_30d)],
  ].map(([k, v]) => `<div class="tile"><div class="v">${v}</div><div class="k">${k}</div></div>`).join("");
  const a = s.account_30d || {}, bits = [];
  if (a.views) bits.push(`${num(a.views)} views`); if (a.reach) bits.push(`${num(a.reach)} accounts reached (sum of days)`);
  if (a.profile_views) bits.push(`${num(a.profile_views)} profile visits`); if (a.profile_links_taps || a.website_clicks) bits.push(`${num((a.profile_links_taps || 0) + (a.website_clicks || 0))} link taps`);
  $("acct30").textContent = bits.length ? "Last 30 days: " + bits.join(" · ") : "";
  lineChart($("folChart"), s.followers.map(f => ({ label: new Date(f.date).toLocaleDateString(undefined, { day: "numeric", month: "short" }), v: f.value })));
  $("fmtTable").innerHTML = '<tr><th>Format</th><th class="n">Posts</th><th class="n">Avg reach</th><th class="n">Avg interactions</th></tr>' +
    (s.by_format.map(f => `<tr><td>${esc(f.format)}</td><td class="n">${f.count}</td><td class="n">${num(f.avg_reach)}</td><td class="n">${num(f.avg_engagement)}</td></tr>`).join("") || '<tr><td colspan="4" class="hint">No data yet</td></tr>');
  barChart($("wdChart"), s.by_weekday.map(w => ({ label: w.day, v: w.avg_engagement, n: w.count })));
  $("slotTable").innerHTML = '<tr><th>Posted in the…</th><th class="n">Posts</th><th class="n">Avg interactions</th></tr>' +
    s.by_slot.map(x => `<tr><td>${esc(x.slot)}</td><td class="n">${x.count}</td><td class="n">${num(x.avg_engagement)}</td></tr>`).join("");
  $("topPosts").innerHTML = s.top_posts.map(p => `<a class="pitem" href="${esc(p.permalink)}" target="_blank" rel="noopener" style="color:inherit;text-decoration:none">
    <img src="${esc(p.thumb || "")}" alt="" loading="lazy"><div class="grow"><div class="cap">${esc((p.caption || "(no caption)").split("\n")[0])}</div>
    <div class="meta">${esc(p.format)} · ${esc(p.local_time)}<br>${num(p.reach)} reached · ${num(p.views)} views · ${num(p.engagement)} interactions</div></div></a>`).join("") || '<p class="hint">No posts yet.</p>';
}
const W = 360, H = 190, PAD = { l: 34, r: 10, t: 16, b: 24 };
function tipFor(box) { let t = box.querySelector(".tip"); if (!t) { t = document.createElement("div"); t.className = "tip"; box.appendChild(t); } return t; }
function edge(tip, left, width) { tip.style.left = left + "px"; tip.style.transform = left > width * .7 ? "translate(-100%,-110%)" : left < width * .3 ? "translate(0,-110%)" : ""; }
function niceMax(v) { if (v <= 0) return 1; const p = Math.pow(10, Math.floor(Math.log10(v))); return Math.ceil(v / p * 1.1) * p; }
function lineChart(box, pts) {
  if (pts.length < 2) { box.innerHTML = `<p class="hint">${pts.length ? `${num(pts[0].v)} followers today. ` : ""}The tool saves your follower count every day, so this chart fills in over time.</p>`; return; }
  const vals = pts.map(p => p.v), lo = Math.min(...vals), hi = Math.max(...vals);
  const min = Math.max(0, Math.floor(lo - (hi - lo) * .15 - 1)), max = Math.ceil(hi + (hi - lo) * .15 + 1);
  const x = i => PAD.l + i * (W - PAD.l - PAD.r) / (pts.length - 1), y = v => PAD.t + (1 - (v - min) / (max - min)) * (H - PAD.t - PAD.b);
  const ticks = [min, Math.round((min + max) / 2), max];
  const every = Math.ceil(pts.length / 6);
  box.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Followers over time">
    ${ticks.map(t => `<line x1="${PAD.l}" x2="${W - PAD.r}" y1="${y(t)}" y2="${y(t)}" stroke="#342e40" stroke-width="1"/><text x="${PAD.l - 6}" y="${y(t) + 4}" fill="#a49cb2" font-size="11" text-anchor="end">${t}</text>`).join("")}
    ${pts.map((p, i) => i % every === 0 || i === pts.length - 1 ? `<text x="${x(i)}" y="${H - 8}" fill="#a49cb2" font-size="11" text-anchor="middle">${esc(p.label)}</text>` : "").join("")}
    <polyline fill="none" stroke="#ff7a59" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" points="${pts.map((p, i) => x(i) + "," + y(p.v)).join(" ")}"/>
    <circle cx="${x(pts.length - 1)}" cy="${y(vals.at(-1))}" r="4" fill="#ff7a59" stroke="#211d29" stroke-width="2"/>
    <text x="${x(pts.length - 1) - 8}" y="${y(vals.at(-1)) - 10}" fill="#f2eef7" font-size="12" text-anchor="end">${vals.at(-1)}</text>
    <line class="xh" x1="0" x2="0" y1="${PAD.t}" y2="${H - PAD.b}" stroke="#a49cb2" stroke-width="1" stroke-dasharray="3 3" visibility="hidden"/>
    <circle class="hd" r="5" fill="#ff7a59" stroke="#211d29" stroke-width="2" visibility="hidden"/>
    <rect x="${PAD.l}" y="0" width="${W - PAD.l - PAD.r}" height="${H}" fill="transparent" class="hit"/></svg>`;
  const svg = box.querySelector("svg"), tip = tipFor(box), xh = svg.querySelector(".xh"), hd = svg.querySelector(".hd");
  const move = e => {
    const r = svg.getBoundingClientRect(), sx = (e.clientX - r.left) / r.width * W;
    const i = Math.max(0, Math.min(pts.length - 1, Math.round((sx - PAD.l) / (W - PAD.l - PAD.r) * (pts.length - 1))));
    xh.setAttribute("x1", x(i)); xh.setAttribute("x2", x(i)); xh.setAttribute("visibility", "visible");
    hd.setAttribute("cx", x(i)); hd.setAttribute("cy", y(pts[i].v)); hd.setAttribute("visibility", "visible");
    tip.style.display = "block"; edge(tip, x(i) / W * r.width, r.width); tip.style.top = y(pts[i].v) / H * r.height + "px";
    tip.innerHTML = `${esc(pts[i].label)}: <b>${pts[i].v}</b> followers`;
  };
  const hide = () => { tip.style.display = "none"; xh.setAttribute("visibility", "hidden"); hd.setAttribute("visibility", "hidden"); };
  svg.addEventListener("pointermove", move); svg.addEventListener("pointerdown", move); svg.addEventListener("pointerleave", hide);
}
function barChart(box, bars) {
  if (!bars.some(b => b.v)) { box.innerHTML = '<p class="hint">Not enough posts with stats yet.</p>'; return; }
  const max = niceMax(Math.max(...bars.map(b => b.v || 0)));
  const bw = (W - PAD.l - PAD.r) / bars.length, y = v => PAD.t + (1 - v / max) * (H - PAD.t - PAD.b), base = H - PAD.b;
  const best = bars.reduce((a, b) => (b.v || 0) > (a.v || 0) ? b : a);
  box.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Average interactions by weekday posted">
    ${[0, max / 2, max].map(t => `<line x1="${PAD.l}" x2="${W - PAD.r}" y1="${y(t)}" y2="${y(t)}" stroke="#342e40"/><text x="${PAD.l - 6}" y="${y(t) + 4}" fill="#a49cb2" font-size="11" text-anchor="end">${num(t)}</text>`).join("")}
    ${bars.map((b, i) => { const bx = PAD.l + i * bw + bw * .2, w = bw * .6, v = b.v || 0, top = y(v), h = base - top;
      const r = Math.min(4, h / 2, w / 2);
      const path = v ? `M${bx},${base} V${top + r} Q${bx},${top} ${bx + r},${top} H${bx + w - r} Q${bx + w},${top} ${bx + w},${top + r} V${base} Z` : "";
      return `<g class="bar" data-i="${i}">${path ? `<path d="${path}" fill="#ff7a59" opacity="${b === best ? 1 : .55}"/>` : ""}
        <text x="${bx + w / 2}" y="${base + 18}" fill="#a49cb2" font-size="11" text-anchor="middle">${b.label}</text>
        ${b === best && v ? `<text x="${bx + w / 2}" y="${top - 6}" fill="#f2eef7" font-size="11" text-anchor="middle">${num(v)}</text>` : ""}
        <rect x="${PAD.l + i * bw}" y="0" width="${bw}" height="${H}" fill="transparent"/></g>`; }).join("")}
  </svg>`;
  const svg = box.querySelector("svg"), tip = tipFor(box);
  svg.querySelectorAll(".bar").forEach(g => {
    const on = () => { const b = bars[+g.dataset.i], r = svg.getBoundingClientRect();
      tip.style.display = "block"; edge(tip, (PAD.l + (+g.dataset.i + .5) * bw) / W * r.width, r.width); tip.style.top = y(b.v || 0) / H * r.height + "px";
      tip.innerHTML = `${b.label}: <b>${num(b.v)}</b> avg · ${b.n} post${b.n === 1 ? "" : "s"}`; };
    g.addEventListener("pointerenter", on); g.addEventListener("pointerdown", on);
    g.addEventListener("pointerleave", () => tip.style.display = "none");
  });
}

// ================================================================ IDEAS
loaders.ideas = async () => {
  try { const r = await api("/api/tips"); $("tips").innerHTML = r.tips.map(t => `<li><span>${t.icon}</span><span>${esc(t.text)}</span></li>`).join("") || '<li class="hint">No tips right now. Nice work!</li>'; }
  catch (e) { $("tips").innerHTML = `<li class="hint">${esc(e.message)}</li>`; }
};
$("ideaGo").onclick = async () => {
  if (!S.status.ai_enabled) { alert("Add ANTHROPIC_API_KEY to the container settings to use AI (see README)."); return; }
  const fd = new FormData(); fd.append("focus", $("ideaFocus").value);
  busy($("ideaGo"), true, "Claude is thinking… (~20s)"); $("ideaOut").innerHTML = "";
  try {
    const r = await api("/api/ai/ideas", { method: "POST", body: fd });
    let h = r.advice?.length ? `<h3>Advice</h3><ul class="tips">${r.advice.map(a => `<li><span>👉</span><span>${esc(a)}</span></li>`).join("")}</ul>` : "";
    h += (r.ideas || []).map((i, n) => `<div class="idea"><div class="row" style="justify-content:space-between"><h4>${esc(i.title)}</h4><span class="pill">${esc(i.format)}${i.when ? " · " + esc(i.when) : ""}</span></div>
      ${i.how ? `<div style="font-size:14px">${esc(i.how)}</div>` : ""}<div class="why">${esc(i.why || "")}</div>
      ${i.caption ? `<div class="opt"><p>${esc(i.caption)}</p></div>` : ""}<button class="small primary" data-n="${n}" style="margin-top:8px">Use this idea</button></div>`).join("");
    $("ideaOut").innerHTML = h;
    $("ideaOut").querySelectorAll("[data-n]").forEach(b => b.onclick = () => {
      const i = r.ideas[+b.dataset.n];
      const k = /reel|video/i.test(i.format) ? "reel" : /carousel/i.test(i.format) ? "carousel" : "image";
      go("create"); setKind(k); $("cCaption").value = i.caption || ""; cCount();
      $("aiAbout").value = i.title || "";
    });
  } catch (e) { $("ideaOut").innerHTML = `<div class="msg bad">${esc(e.message)}</div>`; }
  busy($("ideaGo"), false);
};

// ================================================================ SETTINGS
loaders.settings = async () => {
  const s = await getSettings(true);
  $("sAbout").value = s.profile.about || ""; $("sAudience").value = s.profile.audience || "";
  $("sVoice").value = s.profile.voice || ""; $("sLang").value = s.profile.language || ""; $("sFaceless").checked = s.profile.faceless !== false;
  renderList("conList", s.conventions, c => [c.name, `${c.start}${c.end && c.end !== c.start ? " – " + c.end : ""}${c.location ? " · " + c.location : ""}${c.booth ? " · " + c.booth : ""}`], "conventions");
  renderList("hashList", s.hashtag_sets, h => [h.name, h.text], "hashtag_sets");
  renderList("tplList", s.templates, t => [t.name, t.text], "templates");
  $("connInfo").innerHTML = `Connected as <b>@${esc(S.status.username)}</b> via the Facebook Page “${esc(S.status.page_name)}”.<br>
    Public link: ${esc(S.status.public_base_url || "not set")}<br>AI: ${S.status.ai_enabled ? "on (" + esc(S.status.ai_model) + ")" : "off: add ANTHROPIC_API_KEY to the container"}`;
};
function renderList(el, items, fn, key) {
  $(el).innerHTML = items.map((it, i) => { const [a, b] = fn(it); return `<div class="item"><div class="grow"><div>${esc(a)}</div><div>${esc(b)}</div></div><button class="small danger" data-i="${i}" aria-label="Remove">✕</button></div>`; }).join("") || '<p class="hint">None yet.</p>';
  $(el).querySelectorAll("button").forEach(b => b.onclick = async () => { S.settings[key].splice(+b.dataset.i, 1); await saveSettings({ [key]: S.settings[key] }); loaders.settings(); });
}
async function saveSettings(part) { S.settings = await api("/api/settings", { json: part }); }
$("sSaveProfile").onclick = async () => {
  await saveSettings({ profile: { about: $("sAbout").value, audience: $("sAudience").value, voice: $("sVoice").value, language: $("sLang").value, faceless: $("sFaceless").checked } });
  $("sSaved").textContent = "Saved ✓"; setTimeout(() => $("sSaved").textContent = "", 2000);
};
function addItem(key, obj, clear) { return async () => {
  if (Object.values(obj()).some(v => v === null)) return;
  S.settings[key].push(obj()); await saveSettings({ [key]: S.settings[key] }); clear.forEach(i => $(i).value = ""); loaders.settings();
}; }
$("conAdd").onclick = addItem("conventions", () => ($("conName").value && $("conStart").value) ? { name: $("conName").value, start: $("conStart").value, end: $("conEnd").value || $("conStart").value, location: $("conLoc").value, booth: $("conBooth").value } : (alert("Add at least a name and a start date."), { x: null }), ["conName", "conStart", "conEnd", "conLoc", "conBooth"]);
$("hashAdd").onclick = addItem("hashtag_sets", () => ($("hashName").value && $("hashText").value) ? { name: $("hashName").value, text: $("hashText").value } : (alert("Add a name and hashtags."), { x: null }), ["hashName", "hashText"]);
$("tplAdd").onclick = addItem("templates", () => ($("tplName").value && $("tplText").value) ? { name: $("tplName").value, text: $("tplText").value } : (alert("Add a name and text."), { x: null }), ["tplName", "tplText"]);
$("testBtn").onclick = async () => {
  show($("testMsg"), "info", "Testing…");
  try { const r = await api("/api/selftest"); show($("testMsg"), r.ok ? "ok" : "bad", esc(r.message)); } catch (e) { show($("testMsg"), "bad", esc(e.message)); }
};
$("disconnectBtn").onclick = async () => {
  if (!confirm("Remove the saved Instagram connection? Your settings, drafts and stats stay.")) return;
  await api("/api/disconnect", { method: "POST" }); location.reload();
};

boot().catch(e => { $("who").textContent = e.message; });
</script>
</body>
</html>
```

### `ig-studio/requirements.txt`

```text
fastapi==0.115.6
uvicorn[standard]==0.34.0
httpx==0.28.1
pillow==11.1.0
python-multipart==0.0.20
```

### `ig-studio/Dockerfile`

```dockerfile
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/data
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN apt-get update && apt-get install -y --no-install-recommends tzdata && rm -rf /var/lib/apt/lists/*
COPY *.py ./
COPY static ./static

VOLUME /data
EXPOSE 8080
HEALTHCHECK --interval=60s --timeout=5s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8080/healthz')" || exit 1

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers", "--forwarded-allow-ips", "*"]
```

### `ig-studio/docker-compose.yml`

```yaml
services:
  ig-studio:
    build: .
    image: ig-studio:latest
    container_name: ig-studio
    restart: unless-stopped
    ports:
      - "8085:8080"
    environment:
      APP_USER: "admin"
      APP_PASSWORD: "change-me-to-something-long"
      # The public https address that points at this container (no trailing slash).
      PUBLIC_BASE_URL: "https://ig.example.com"
      # Your Claude API key, for AI captions and ideas (leave empty to switch AI off).
      ANTHROPIC_API_KEY: ""
      # Optional: which Claude model to use.
      ANTHROPIC_MODEL: "claude-sonnet-5-5"
      # Your timezone, used for scheduling and "best time" stats.
      TZ: "Europe/Amsterdam"
    volumes:
      - /mnt/user/appdata/ig-studio/data:/data
```

### `ig-studio/README.md`

````markdown
# IG Studio: your self-hosted Instagram helper

A small web app for your Unraid server that you use from your phone. It has six tabs:

| Tab | What it does |
|---|---|
| 🔁 **Swap** | Replace a post, such as your convention schedule: upload a new image, tag people, keep or edit the caption. The new post goes live first, **then** the old one is deleted. |
| ➕ **Create** | Make a photo, carousel (2–10 items) or Reel post. Post it now, schedule it, or save it as a draft. Insert saved hashtag sets and caption templates, or let Claude write caption options (it looks at your photo too). A scheduled post can also delete an older post once it's live, so a schedule swap can go out at a set time. |
| 🗓️ **Plan** | A calendar of your scheduled and recent posts, plus your upcoming conventions. Edit a draft's caption or time, post it now, or delete it. |
| 📊 **Stats** | Followers, reach, views and interactions per post. It also shows what works best for you: which format, which day you post, which time of day. |
| 💡 **Ideas** | Free tips from your own numbers and calendar, and post ideas and advice from Claude. Tap **Use this idea** to start a post from one. |
| ⚙️ **Settings** | Your business profile (Claude uses it to sound like you), conventions, hashtag sets, caption templates, connection. |

**No face, no video of you:** *"Never suggest showing my face or me on video"* is on by default.
Claude then only suggests faceless content: hands-only process clips, product shots, flat lays,
booth-setup timelapses, and text-on-screen Reels.

It uses Instagram's official API, so there's no risk of your account being flagged for scraping or unofficial automation.

---

## Setup

### Step 1: Put the files on Unraid and start the container

1. Copy this folder to your server, for example to `/mnt/user/appdata/ig-studio/src`.
2. Open `docker-compose.yml` and fill in:
   - `APP_PASSWORD`: the password for logging in to the tool
   - `PUBLIC_BASE_URL`: your public address from step 2 (you can fill this in afterwards)
   - `ANTHROPIC_API_KEY`: your Claude API key (from console.anthropic.com)
   - `TZ`: already set to `Europe/Amsterdam`
3. Start it, using either option:
   - **Compose Manager plugin** (Apps → "Compose Manager"): add a stack pointing at the folder, then press *Compose Up*.
   - **Terminal** (`>_` icon in the Unraid web UI):
     ```bash
     cd /mnt/user/appdata/ig-studio/src
     docker compose up -d --build
     ```
4. Open `http://YOUR-UNRAID-IP:8085` and log in with `admin` and your password.

After changing settings or updating the files, run `docker compose up -d --build` again.
Your data (connection, drafts, stats) is kept in `/mnt/user/appdata/ig-studio/data`.

### Step 2: Give it a public https address

Instagram's servers download your images and videos from your server, so they need a public address.

**A. Cloudflare Tunnel (recommended, no port forwarding)**
1. Add a domain to Cloudflare (a cheap one is fine).
2. In the Cloudflare dashboard go to **Zero Trust → Networks → Tunnels → Create tunnel**, then copy the token.
3. On Unraid, install the **cloudflared** container from Apps and paste the token in.
4. Add a *Public hostname*, for example `ig.yourdomain.com`, pointing to `http://YOUR-UNRAID-IP:8085`.
5. Set `PUBLIC_BASE_URL: "https://ig.yourdomain.com"` and restart the container.

**B. A reverse proxy you already use** (Nginx Proxy Manager, SWAG, Traefik): add a host for port 8085 with SSL.

Only `/media/...` is open without a password. Files there are removed automatically after 3 days.
To check it works: **Settings → Connection → Test public link**.

### Step 3: Connect Instagram through a Meta app (one time, about 10 minutes)

Meta sometimes renames its menus, but the steps stay roughly the same.

1. Go to <https://developers.facebook.com> with the Facebook account that manages your Page.
2. **My Apps → Create app.** Choose the Business / "manage your Page and Instagram" option (the one that uses *Facebook Login*).
3. Add the **Instagram** product (Instagram API with *Facebook Login*).
4. Under **App settings → Basic**, copy the **App ID** and the **App secret**.
5. Open the **Graph API Explorer** (<https://developers.facebook.com/tools/explorer>):
   - Choose your app, then **Get User Access Token**
   - Tick: `instagram_basic`, `instagram_content_publish`, `instagram_manage_contents`,
     `instagram_manage_insights`, `pages_show_list`, `pages_read_engagement`, `business_management`
   - Press **Generate Access Token**, and make sure your Page and Instagram account are ticked in the popup
   - Copy the token
6. In the tool, paste the App ID, App secret and token, and press **Connect**.

The tool turns that token into one that doesn't expire. You can leave the app in **Development mode**.
Since you're its admin, it works for your own account without Meta reviewing it.

### Step 4: Fill in Settings

Add what you make, who it's for and how you talk, plus your upcoming conventions and a few hashtag sets.
The tips and Claude's ideas get much better with this information.

---

## Good to know

- **Stats under 100 followers:** Instagram doesn't share follower demographics or "when your followers
  are online" until you reach 100 followers. The tool instead works out your best day and time from how
  your own posts performed, and saves your follower count every day so you can see growth.
- **History:** Instagram only keeps account stats for about 90 days. The tool saves a copy every 6 hours,
  so your history keeps growing past that.
- **Scheduling:** the server checks every 30 seconds and publishes posts that are due. It has to be running at that time.
- **Reels:** must be MP4 or MOV. Instagram can take a few minutes to process them.
- **Image shapes:** feed images must be between 4:5 and 1.91:1. Images outside that get borders or are cropped (your choice).
- **Tags:** up to 20 per photo. Tagging works on single photos, not carousels or Reels.
- **Deleting** a post also removes its likes and comments.
- **Claude costs:** each caption or ideas request is one short call to the API. For one account
  that's usually cents per day at most.

## Files

| File | What it is |
|---|---|
| `app.py` | Web server, routes, background scheduler |
| `insta.py` | Talking to Instagram, image preparation, publishing |
| `stats.py` | Collecting stats, summaries, free tips |
| `ai.py` | Claude captions and ideas |
| `store.py` | Settings and database |
| `static/index.html` | The phone-friendly app |
| `data/config.json`, `data/app.db` | Your connection, settings, drafts and stats. Keep these private. |
````

### `test/mock_graph.py`

```python
"""Minimal fake of the Instagram Graph API + Anthropic API used by the tool."""
import itertools
import random
import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
ids = itertools.count(1000)
MEDIA = {}
for i, (ts, mt, pt) in enumerate([("2026-11-10T18:00:00+0000", "IMAGE", "FEED"), ("2026-11-14T12:00:00+0000", "VIDEO", "REELS"),
                                  ("2026-11-19T19:00:00+0000", "CAROUSEL_ALBUM", "FEED"), ("2026-11-22T10:00:00+0000", "IMAGE", "FEED"),
                                  ("2026-11-27T18:30:00+0000", "VIDEO", "REELS"), ("2026-12-01T17:00:00+0000", "IMAGE", "FEED")]):
    mid = str(500 + i)
    MEDIA[mid] = {"id": mid, "caption": f"Post {i} about stickers\nmore", "media_type": mt, "media_product_type": pt,
                  "media_url": "https://example.com/a.jpg", "thumbnail_url": "https://example.com/t.jpg",
                  "permalink": f"https://instagram.com/p/{mid}", "timestamp": ts, "like_count": 10 + i, "comments_count": i}
CONTAINERS = {}
LOG = []
random.seed(1)


@app.api_route("/v26.0/{path:path}", methods=["GET", "POST", "DELETE"])
async def graph(path: str, request: Request):
    params = dict(request.query_params)
    if request.method == "POST":
        params.update(dict(await request.form()))
    LOG.append((request.method, path, {k: v for k, v in params.items() if k != "access_token"}))
    if path == "oauth/access_token":
        return {"access_token": "LONG_USER"}
    if path == "me/accounts":
        return {"data": [{"id": "p1", "name": "My Page", "access_token": "PAGE_TOKEN",
                          "instagram_business_account": {"id": "ig1", "username": "artist"}}]}
    if params.get("access_token") != "PAGE_TOKEN":
        return JSONResponse({"error": {"message": "bad token"}}, 400)
    if path == "ig1" and request.method == "GET":
        return {"followers_count": 63, "follows_count": 120, "media_count": len(MEDIA)}
    if path == "ig1/insights":
        if "online_followers" in params["metric"]:
            return JSONResponse({"error": {"message": "not enough followers"}}, 400)
        return {"data": [{"name": m, "total_value": {"value": random.randint(5, 200)}} for m in params["metric"].split(",")]}
    if path.endswith("/insights"):
        mid = path.split("/")[0]
        ms = params["metric"].split(",")
        if MEDIA.get(mid, {}).get("media_type") == "CAROUSEL_ALBUM" and len(ms) > 1:
            return JSONResponse({"error": {"message": "metric shares not supported"}}, 400)  # exercise fallback
        return {"data": [{"name": m, "values": [{"value": random.randint(1, 300)}]} for m in ms]}
    if path == "ig1/media" and request.method == "GET":
        return {"data": sorted(MEDIA.values(), key=lambda m: m["timestamp"], reverse=True)}
    if path == "ig1/media" and request.method == "POST":
        url = params.get("image_url") or params.get("video_url")
        if url:
            async with httpx.AsyncClient() as c:
                r = await c.get(url)
            if r.status_code != 200:
                return JSONResponse({"error": {"message": "media fetch failed"}}, 400)
        cid = str(next(ids))
        CONTAINERS[cid] = params
        return {"id": cid}
    if path == "ig1/media_publish":
        c = CONTAINERS[params["creation_id"]]
        mid = str(next(ids))
        mt = {"REELS": "VIDEO", "CAROUSEL": "CAROUSEL_ALBUM"}.get(c.get("media_type"), "IMAGE")
        MEDIA[mid] = {"id": mid, "caption": c.get("caption"), "media_type": mt,
                      "media_product_type": "REELS" if mt == "VIDEO" else "FEED", "media_url": c.get("image_url"),
                      "permalink": f"https://instagram.com/p/{mid}", "timestamp": "2026-12-05T20:00:00+0000"}
        return {"id": mid}
    if path in CONTAINERS:
        return {"status_code": "FINISHED"}
    if path in MEDIA:
        if request.method == "DELETE":
            del MEDIA[path]
            return {"success": True}
        return MEDIA[path]
    return JSONResponse({"error": {"message": f"unknown {path}"}}, 404)


@app.post("/v1/messages")
async def claude(request: Request):
    body = await request.json()
    LOG.append(("CLAUDE", body["model"], {"has_image": any(b.get("type") == "image" for b in body["messages"][0]["content"]),
                                         "faceless_rule": "does NOT show their face" in body["messages"][0]["content"][-1]["text"]}))
    if "caption options" in body["messages"][0]["content"][-1]["text"]:
        text = '```json\n{"captions":[{"label":"Hook","text":"New stickers just dropped ✨"},{"label":"Cozy","text":"Packed these with love"}],"hashtags":["#stickers","#artistalley"],"alt_text":"A sheet of stickers"}\n```'
    else:
        text = '{"advice":["Post Reels twice a week"],"ideas":[{"title":"Hands-only packing timelapse","format":"Reel","when":"Thu 19:00","why":"Process content travels","how":"Film your hands packing orders","caption":"Packing orders today 📦"}]}'
    return {"content": [{"type": "text", "text": text}]}


@app.get("/_log")
def log():
    return LOG
```
