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
    if "on-screen text" in body["messages"][0]["content"][-1]["text"]:
        text = ('{"big":"13","title":"Days to go","subtitle":"Heroes Dutch Comic Con · Booth B12",'
                '"end_text":"See you in Utrecht!","items":["New holo stickers","Fresh enamel pins","Prints restocked"],'
                '"caption":"13 days until Heroes Dutch Comic Con!\\nCome find me at Artist Alley B12."}')
    elif "caption options" in body["messages"][0]["content"][-1]["text"]:
        text = '```json\n{"captions":[{"label":"Hook","text":"New stickers just dropped ✨"},{"label":"Cozy","text":"Packed these with love"}],"hashtags":["#stickers","#artistalley"],"alt_text":"A sheet of stickers"}\n```'
    else:
        text = '{"advice":["Post Reels twice a week"],"ideas":[{"title":"Hands-only packing timelapse","format":"Reel","when":"Thu 19:00","why":"Process content travels","how":"Film your hands packing orders","caption":"Packing orders today 📦"}]}'
    return {"content": [{"type": "text", "text": text}]}


@app.get("/_log")
def log():
    return LOG
