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
