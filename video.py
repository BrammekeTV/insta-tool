"""Video maker: turns photos and clips into a vertical Reel (1080x1920 MP4) with text overlays.

Everything is rendered with ffmpeg (installed in the Docker image). Text is drawn with Pillow
into transparent PNGs and laid over the video, so wrapping and styling are easy to control.

Styles:
- showcase:     optional title card, then each photo/clip with its own line of text, optional end card
- announcement: the title + details stay on screen over a slow montage of the photos/clips
- countdown:    big "N days to go" card, then the photos/clips with a small banner, optional end card
- process:      each photo/clip labelled "Step 1, 2, ...", clips sped up, optional end card
"""
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

W, H, FPS = 1080, 1920, 30
FADE = 0.25
MAX_ITEMS = 20
MAX_TOTAL = 90.0
AUDIO_EXT = {".mp3", ".m4a", ".aac", ".wav", ".ogg"}
STYLES = ("showcase", "announcement", "countdown", "process")
FFMPEG = os.environ.get("FFMPEG", "ffmpeg")

FONT_CANDIDATES = [
    os.environ.get("VIDEO_FONT", ""),
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
]


class VideoError(Exception):
    pass


def available() -> bool:
    return shutil.which(FFMPEG) is not None


# ---------------------------------------------------------------- text drawing
def _font(size: int):
    for f in FONT_CANDIDATES:
        if f and Path(f).exists():
            return ImageFont.truetype(f, size)
    return ImageFont.load_default(size)


_EMOJI = re.compile("[\U0001F000-\U0001FAFF\U00002600-\U000027BF\uFE0F\u200D]")


def clean(text: str) -> str:
    """The bundled font has no colour emoji; drop them instead of showing empty boxes."""
    return re.sub(r"[ \t]+", " ", _EMOJI.sub("", text or "")).strip()


def _wrap(draw, text, font, max_w):
    lines = []
    for para in text.split("\n"):
        words, cur = para.split(), ""
        for w in words:
            test = f"{cur} {w}".strip()
            if draw.textlength(test, font=font) <= max_w or not cur:
                cur = test
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)
    return [l for l in lines if l is not None]


def _hex(c: str, default=(255, 122, 89)):
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})", c or "")
    return tuple(int(m.group(1)[i:i + 2], 16) for i in (0, 2, 4)) if m else default


def _block(draw, lines, font, cx, y, fill, shadow=True, gap=1.18):
    """Draw centred lines starting at y; returns the y after the block."""
    size = font.size
    for line in lines:
        w = draw.textlength(line, font=font)
        x = cx - w / 2
        if shadow:
            draw.text((x + 4, y + 5), line, font=font, fill=(0, 0, 0, 150))
        draw.text((x, y), line, font=font, fill=fill)
        y += size * gap
    return y


def _fit_lines(draw, text, start_size, max_w, max_lines, min_size=40):
    size = start_size
    while True:
        font = _font(size)
        lines = _wrap(draw, text, font, max_w)
        if len(lines) <= max_lines or size <= min_size:
            return font, lines[:max_lines + 2]
        size -= 6


def text_layer(path: Path, *, title="", subtitle="", caption="", banner="", label="",
               big="", accent="#ff7a59"):
    """Transparent 1080x1920 PNG. Text stays inside Instagram's safe area
    (top ~250px and bottom ~420px are covered by the app's buttons and caption)."""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    acc = _hex(accent)
    cx, max_w = W // 2 - 30, 860   # shifted left a little: Instagram's buttons sit on the right

    if banner:
        f = _font(46)
        lines = _wrap(d, clean(banner).upper(), f, max_w - 60)[:2]
        bh = int(len(lines) * f.size * 1.2 + 36)
        d.rounded_rectangle((cx - max_w // 2, 270, cx + max_w // 2, 270 + bh), 26, fill=acc + (235,))
        _block(d, lines, f, cx, 288, (20, 14, 26, 255), shadow=False, gap=1.2)

    if label:
        f = _font(54)
        text = clean(label)
        tw = min(d.textlength(text, font=f), max_w)
        d.rounded_rectangle((70, 300, 70 + tw + 56, 300 + 92), 24, fill=acc + (240,))
        d.text((98, 314), text, font=f, fill=(20, 14, 26, 255))

    if big or title or subtitle:
        parts = []
        if big:
            fb = _font(300)
            parts.append(("big", [clean(big)], fb))
        if title:
            ft, lt = _fit_lines(d, clean(title), 112 if not big else 96, max_w, 3)
            parts.append(("title", lt, ft))
        if subtitle:
            fs, ls = _fit_lines(d, clean(subtitle), 58, max_w - 60, 4, 36)
            parts.append(("sub", ls, fs))
        total = sum(len(l) * f.size * 1.18 + 40 for _, l, f in parts)
        y = max(300, 860 - total / 2)
        for kind, lines, f in parts:
            if kind == "sub":
                bh = len(lines) * f.size * 1.25 + 44
                wmax = max(d.textlength(l, font=f) for l in lines) + 80
                d.rounded_rectangle((cx - wmax / 2, y - 14, cx + wmax / 2, y - 14 + bh), 30, fill=acc + (235,))
                y = _block(d, lines, f, cx, y + 8, (20, 14, 26, 255), shadow=False, gap=1.25) + 40
            else:
                y = _block(d, lines, f, cx, y, (255, 255, 255, 255) if kind == "title" else acc + (255,)) + 40

    if caption:
        f, lines = _fit_lines(d, clean(caption), 64, max_w - 70, 3, 40)
        bh = len(lines) * f.size * 1.22 + 50
        top = 1440 - bh
        wmax = max(d.textlength(l, font=f) for l in lines) + 90
        d.rounded_rectangle((cx - wmax / 2, top, cx + wmax / 2, top + bh), 30, fill=(12, 10, 16, 190))
        _block(d, lines, f, cx, top + 22, (255, 255, 255, 255), shadow=False, gap=1.22)

    img.save(path)


# ---------------------------------------------------------------- backgrounds
def _cover(img, w, h):
    return ImageOps.fit(img, (w, h), Image.LANCZOS)


def photo_frame(src: Path, out: Path, scale=1.5, dim=False):
    """Whole photo centred on a blurred, darker copy of itself, at `scale` x 1080x1920
    (oversized so the slow zoom stays smooth)."""
    w, h = int(W * scale), int(H * scale)
    img = ImageOps.exif_transpose(Image.open(src)).convert("RGB")
    bg = _cover(img, w // 4, h // 4).filter(ImageFilter.GaussianBlur(18)).resize((w, h), Image.LANCZOS)
    bg = Image.eval(bg, lambda v: int(v * 0.55))
    ratio = img.width / img.height
    if 0.5 <= ratio <= 0.62:            # already about 9:16: fill the screen
        fg = _cover(img, w, h)
        bg.paste(fg, (0, 0))
    else:
        fg = img.copy()
        fg.thumbnail((w, h), Image.LANCZOS)
        if fg.width < w and fg.height < h:   # small photo: scale up to fit
            k = min(w / fg.width, h / fg.height)
            fg = img.resize((int(img.width * k), int(img.height * k)), Image.LANCZOS)
        bg.paste(fg, ((w - fg.width) // 2, (h - fg.height) // 2))
    if dim:
        bg = Image.eval(bg, lambda v: int(v * 0.6))
    bg.save(out, "JPEG", quality=93)


def card_frame(out: Path, accent: str, src: Path | None = None, scale=1.5):
    """Background for a title card: a heavily blurred photo, or an accent-coloured gradient."""
    w, h = int(W * scale), int(H * scale)
    if src:
        img = ImageOps.exif_transpose(Image.open(src)).convert("RGB")
        bg = _cover(img, w // 8, h // 8).filter(ImageFilter.GaussianBlur(10)).resize((w, h), Image.LANCZOS)
        bg = Image.eval(bg, lambda v: int(v * 0.42))
    else:
        a = _hex(accent)
        top, bot = tuple(int(v * 0.55) for v in a), (22, 19, 28)
        bg = Image.new("RGB", (w, h))
        px = ImageDraw.Draw(bg)
        for y in range(h):
            t = y / h
            px.line([(0, y), (w, y)], fill=tuple(int(top[i] * (1 - t) + bot[i] * t) for i in range(3)))
    bg.save(out, "JPEG", quality=93)


# ---------------------------------------------------------------- ffmpeg helpers
def _run(args: list[str]):
    p = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", *args],
                       capture_output=True, text=True)
    if p.returncode != 0:
        raise VideoError("ffmpeg failed: " + (p.stderr.strip().splitlines() or ["unknown error"])[-1][:300])


def clip_duration(src: Path) -> float:
    p = subprocess.run([FFMPEG, "-hide_banner", "-i", str(src)], capture_output=True, text=True)
    m = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", p.stderr)
    if not m:
        raise VideoError(f"Couldn't read the video {src.name}.")
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))


ENC = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
       "-r", str(FPS), "-video_track_timescale", "15360", "-an"]


def _fades(dur: float, first: bool) -> str:
    f = f"fade=t=out:st={max(0.0, dur - FADE):.3f}:d={FADE}"
    return (f"fade=t=in:st=0:d={FADE}," + f) if not first else f


def render_still(frame: Path, text_png: Path | None, dur: float, out: Path, zoom=True, first=False,
                 text_fade=True):
    frames = max(1, round(dur * FPS))
    if zoom:
        z = f"zoompan=z='1+0.07*on/{frames}':d={frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={W}x{H}:fps={FPS}"
    else:
        z = f"scale={W}:{H},fps={FPS}"
    graph = f"[0:v]{z},setsar=1,format=yuv420p[bg]"
    args = ["-loop", "1", "-framerate", str(FPS), "-t", f"{dur:.3f}", "-i", str(frame)]
    if text_png:
        args += ["-loop", "1", "-framerate", str(FPS), "-t", f"{dur:.3f}", "-i", str(text_png)]
        tf = f",fade=t=in:st=0.15:d=0.45:alpha=1" if text_fade else ""
        graph += f";[1:v]format=rgba{tf}[tx];[bg][tx]overlay=0:0:format=auto[v]"
    else:
        graph += ";[bg]null[v]"
    graph += f";[v]{_fades(dur, first)},scale=out_range=tv,format=yuv420p[out]"
    _run([*args, "-filter_complex", graph, "-map", "[out]", "-t", f"{dur:.3f}", *ENC, str(out)])


def render_clip(src: Path, text_png: Path | None, dur: float, speed: float, out: Path, first=False,
                text_fade=True):
    """Use the first `dur` seconds of the result (after speeding up). Fills 9:16 with a blurred copy."""
    graph = (f"[0:v]setpts=PTS/{speed},fps={FPS},split[a][b];"
             f"[a]scale={W // 4}:{H // 4}:force_original_aspect_ratio=increase,crop={W // 4}:{H // 4},"
             f"boxblur=10:2,scale={W}:{H},eq=brightness=-0.18[bg];"
             f"[b]scale={W}:{H}:force_original_aspect_ratio=decrease[fg];"
             f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[v0]")
    args = ["-t", f"{dur * speed:.3f}", "-i", str(src)]
    if text_png:
        args += ["-loop", "1", "-framerate", str(FPS), "-t", f"{dur:.3f}", "-i", str(text_png)]
        tf = f",fade=t=in:st=0.15:d=0.45:alpha=1" if text_fade else ""
        graph += f";[1:v]format=rgba{tf}[tx];[v0][tx]overlay=0:0:format=auto[v]"
    else:
        graph += ";[v0]null[v]"
    graph += f";[v]{_fades(dur, first)},scale=out_range=tv,format=yuv420p[out]"
    _run([*args, "-filter_complex", graph, "-map", "[out]", "-t", f"{dur:.3f}", *ENC, str(out)])


# ---------------------------------------------------------------- planning
def plan(style: str, items: list[dict], *, title="", subtitle="", end_text="", big="",
         seconds=2.5, clip_seconds=4.0, speed=1.0) -> list[dict]:
    """Turn the user's choices into a list of segments.
    items: [{"path": Path, "text": str, "video": bool}]"""
    if style not in STYLES:
        raise VideoError("Unknown style.")
    segs = []
    first_src = next((i["path"] for i in items if not i["video"]), None)

    def media(it, text, dur=None):
        s = {"type": "clip" if it["video"] else "photo", "path": it["path"], "text": text}
        if it["video"]:
            sp = speed if style == "process" else 1.0
            avail = clip_duration(it["path"]) / sp
            s.update(speed=sp, dur=max(1.0, min(dur or clip_seconds, avail)))
        else:
            s["dur"] = dur or seconds
        return s

    if style == "showcase":
        if title or subtitle:
            segs.append({"type": "card", "src": first_src, "dur": 2.5, "text": {"title": title, "subtitle": subtitle}})
        segs += [media(it, {"caption": it.get("text", "")}) for it in items]
    elif style == "announcement":
        n = max(1, len(items))
        per = max(1.8, min(4.0, 9.0 / n)) if items else 6.0
        text = {"title": title, "subtitle": subtitle}
        if items:
            segs += [dict(media(it, text, per), keep_text=i > 0) for i, it in enumerate(items)]
        else:
            segs.append({"type": "card", "src": None, "dur": per, "text": text})
    elif style == "countdown":
        segs.append({"type": "card", "src": first_src, "dur": 3.0,
                     "text": {"big": big, "title": title, "subtitle": subtitle}})
        ban = (f"{big} " if big else "") + (title or "")
        segs += [media(it, {"banner": ban, "caption": it.get("text", "")}) for it in items]
    elif style == "process":
        segs += [media(it, {"label": it.get("text") or f"Step {i + 1}"}) for i, it in enumerate(items)]
    if end_text:
        segs.append({"type": "card", "src": first_src, "dur": 2.5, "text": {"title": end_text}})
    total = sum(s["dur"] for s in segs)
    if total > MAX_TOTAL:
        raise VideoError(f"That would be {total:.0f} seconds. Keep it under {MAX_TOTAL:.0f}: use fewer items or shorter times.")
    if total < 3:
        raise VideoError("Instagram needs Reels of at least 3 seconds. Add more photos or longer times.")
    return segs


def render(segs: list[dict], out: Path, accent="#ff7a59", music: Path | None = None, progress=None):
    """Render segments to out (MP4, H.264 + AAC, 1080x1920, 30 fps). progress(fraction) is called as it goes."""
    if not available():
        raise VideoError("ffmpeg isn't installed in the container. Rebuild it with the latest Dockerfile.")
    work = Path(tempfile.mkdtemp(prefix="igvid-", dir=out.parent))
    try:
        parts = []
        steps = len(segs) + 1
        for i, s in enumerate(segs):
            frame, tpng, part = work / f"f{i}.jpg", work / f"t{i}.png", work / f"p{i:02d}.mp4"
            texts = {k: v for k, v in (s.get("text") or {}).items() if v}
            if texts:
                text_layer(tpng, accent=accent, **texts)
            tp = tpng if texts else None
            fade_text = not s.get("keep_text")
            if s["type"] == "card":
                card_frame(frame, accent, s.get("src"))
                render_still(frame, tp, s["dur"], part, first=i == 0, text_fade=fade_text)
            elif s["type"] == "photo":
                photo_frame(s["path"], frame, dim=bool(texts.get("title") or texts.get("big")))
                render_still(frame, tp, s["dur"], part, first=i == 0, text_fade=fade_text)
            else:
                render_clip(s["path"], tp, s["dur"], s.get("speed", 1.0), part, first=i == 0, text_fade=fade_text)
            parts.append(part)
            if progress:
                progress((i + 1) / steps)

        lst = work / "list.txt"
        lst.write_text("".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8")
        joined = work / "joined.mp4"
        _run(["-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(joined)])
        total = sum(s["dur"] for s in segs)
        if music:
            audio = ["-stream_loop", "-1", "-i", str(music)]
            af = f"afade=t=in:st=0:d=0.5,afade=t=out:st={max(0.0, total - 1.5):.3f}:d=1.5"
        else:
            audio = ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
            af = "anull"
        _run(["-i", str(joined), *audio, "-map", "0:v", "-map", "1:a", "-af", af,
              "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
              "-t", f"{total:.3f}", "-movflags", "+faststart", str(out)])
        if progress:
            progress(1.0)
        return {"seconds": round(total, 1), "segments": len(segs)}
    finally:
        shutil.rmtree(work, ignore_errors=True)
