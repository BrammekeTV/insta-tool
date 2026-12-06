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


VIDEO_STYLES = {
    "showcase": "a product showcase: a short title card, then one short line per photo/clip, then an end card",
    "announcement": "a convention announcement: a title and a details line that stay on screen, then an end card",
    "countdown": "a countdown to their next convention: a big number, a short title like 'days to go', a details line, one short line per photo/clip, then an end card",
    "process": "a making-of / process video: one short step label per photo/clip (2-4 words), then an end card showing the result",
}


async def video_text(style: str, about: str, count: int) -> dict:
    prompt = (f"{_profile_text()}\n\nWrite the on-screen text for a vertical Instagram Reel. It is "
              f"{VIDEO_STYLES.get(style, VIDEO_STYLES['showcase'])}. There are {count} photos/clips.\n"
              f"What the video is about: {about or 'their products and next convention'}\n\n"
              "Rules: text is read in about 2 seconds per screen, so keep every line short (title max 6 words, "
              "details max 10 words, per-item lines max 6 words). No hashtags, no emoji. If a convention is "
              "relevant, use its real name, dates and booth from above. Also write a caption for the post "
              "(hook first line, 1-3 short lines, light call to action, no hashtags).\n"
              'JSON shape: {"big": "number for countdown or empty", "title": "...", "subtitle": "...", '
              f'"end_text": "...", "items": [exactly {count} strings], "caption": "..."}}')
    return await _ask(SYSTEM, [{"type": "text", "text": prompt}], 1200)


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
