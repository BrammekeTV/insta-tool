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
import video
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
    return (STATIC / "index.html").read_text(encoding="utf-8")


@app.get("/api/status", dependencies=A)
def status():
    cfg = load_config()
    return {"connected": bool(cfg.get("page_token")), "username": cfg.get("username"),
            "page_name": cfg.get("page_name"), "current_schedule_id": cfg.get("current_schedule_id"),
            "public_base_url": PUBLIC_BASE_URL, "ai_enabled": ai.enabled(),
            "ai_model": ai.ANTHROPIC_MODEL, "last_collect": cfg.get("last_collect"),
            "video_enabled": video.available()}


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


# ---------------------------------------------------------------- video maker
JOBS: dict[str, dict] = {}
RENDER_LOCK = asyncio.Lock()   # one render at a time, so the server stays responsive


async def _render_job(jid: str, src: Path, items: list[dict], opts: dict, music: Path | None, caption: str):
    job = JOBS[jid]
    try:
        async with RENDER_LOCK:
            job["status"] = "rendering"
            did = uuid.uuid4().hex
            (DRAFTS_DIR / did).mkdir(parents=True, exist_ok=True)
            accent = opts.pop("accent")
            segs = await asyncio.to_thread(video.plan, opts.pop("style"), items, **opts)

            def prog(f):
                job["progress"] = round(f, 2)
            info = await asyncio.to_thread(video.render, segs, DRAFTS_DIR / did / "00.mp4", accent, music, prog)
        run("INSERT INTO drafts(id,kind,caption,files,tags,fit,replace_id,scheduled_at,status) VALUES (?,?,?,?,?,?,?,?,?)",
            did, "reel", caption, json.dumps(["00.mp4"]), "[]", "pad-white", None, None, "draft")
        job.update(status="done", progress=1.0, draft_id=did, **info)
        log.info("video %s rendered into draft %s (%ss)", jid, did, info["seconds"])
    except Exception as e:  # report any failure to the user instead of hanging
        if "did" in locals():
            shutil.rmtree(DRAFTS_DIR / did, ignore_errors=True)
        job.update(status="failed", error=str(e) if isinstance(e, video.VideoError) else f"Rendering failed: {e}")
        log.warning("video %s failed: %s", jid, e)
    finally:
        shutil.rmtree(src, ignore_errors=True)


@app.post("/api/video", dependencies=A)
async def make_video(files: list[UploadFile] = File(...), style: str = Form("showcase"),
                     texts: str = Form("[]"), title: str = Form(""), subtitle: str = Form(""),
                     end_text: str = Form(""), big: str = Form(""), seconds: float = Form(2.5),
                     clip_seconds: float = Form(4.0), speed: float = Form(2.0),
                     accent: str = Form("#5EA832"), caption: str = Form(""),
                     music: UploadFile | None = File(None)):
    """Render photos/clips into a vertical Reel in the background. Poll /api/video/{job}."""
    if not video.available():
        raise HTTPException(400, "The video maker needs ffmpeg. Rebuild the container with the latest Dockerfile.")
    if style not in video.STYLES:
        raise HTTPException(400, "Unknown video style.")
    if len(files) > video.MAX_ITEMS:
        raise HTTPException(400, f"Use at most {video.MAX_ITEMS} photos or clips.")
    if len(caption) > 2200:
        raise HTTPException(400, "Caption is longer than Instagram's 2,200 character limit.")
    try:
        text_list = [str(t)[:200] for t in json.loads(texts or "[]")]
    except (ValueError, TypeError):
        raise HTTPException(400, "Texts were not in the expected format.")
    jid = uuid.uuid4().hex
    src = DRAFTS_DIR / f"vid-{jid}"
    names = await save_uploads(files, src)
    items = [{"path": src / n, "video": Path(n).suffix in VIDEO_EXT,
              "text": text_list[i] if i < len(text_list) else ""} for i, n in enumerate(names)]
    mpath = None
    if music is not None and music.filename:
        ext = Path(music.filename).suffix.lower()
        if ext not in video.AUDIO_EXT:
            shutil.rmtree(src, ignore_errors=True)
            raise HTTPException(400, "Music must be an MP3, M4A, AAC, WAV or OGG file.")
        mpath = src / f"music{ext}"
        with open(mpath, "wb") as fh:
            shutil.copyfileobj(music.file, fh)
    opts = {"style": style, "title": title[:200], "subtitle": subtitle[:300], "end_text": end_text[:200],
            "big": big[:12], "seconds": min(8.0, max(1.0, seconds)), "accent": accent,
            "clip_seconds": min(30.0, max(1.0, clip_seconds)), "speed": min(8.0, max(1.0, speed))}
    for old in list(JOBS)[:-30]:   # keep memory small
        if JOBS[old]["status"] in ("done", "failed"):
            JOBS.pop(old, None)
    JOBS[jid] = {"id": jid, "status": "queued", "progress": 0.0}
    asyncio.create_task(_render_job(jid, src, items, opts, mpath, caption))
    return JOBS[jid]


@app.get("/api/video/{jid}", dependencies=A)
def video_job(jid: str):
    if jid not in JOBS:
        raise HTTPException(404, "Unknown render job. The server may have restarted; try again.")
    return JOBS[jid]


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


@app.post("/api/ai/video", dependencies=A)
async def ai_video(style: str = Form("showcase"), about: str = Form(""), count: int = Form(3)):
    try:
        return await ai.video_text(style, about, max(0, min(count, video.MAX_ITEMS)))
    except ai.AIError as e:
        raise HTTPException(502, str(e))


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
