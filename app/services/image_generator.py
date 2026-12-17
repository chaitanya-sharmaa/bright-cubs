from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
import hashlib
import math
import textwrap
from io import BytesIO
from pathlib import Path
from typing import Any, Callable

from google import genai
from PIL import Image, ImageDraw, ImageFont

LogFn = Callable[[str], None]


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            "C:/Windows/Fonts/segoeuib.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "C:/Windows/Fonts/comicbd.ttf",
            "C:/Windows/Fonts/verdanab.ttf",
        ]
        if bold
        else [
            "C:/Windows/Fonts/segoeui.ttf",
            "C:/Windows/Fonts/arial.ttf",
            "C:/Windows/Fonts/comic.ttf",
            "C:/Windows/Fonts/verdana.ttf",
        ]
    )
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _hex_to_rgb(hex_color: str, fallback: tuple[int, int, int] = (255, 140, 66)) -> tuple[int, int, int]:
    try:
        h = hex_color.strip().lstrip("#")
        if len(h) == 6:
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except ValueError:
        pass
    return fallback


def _blend(c1: tuple[int, int, int], c2: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return (
        int(c1[0] + (c2[0] - c1[0]) * t),
        int(c1[1] + (c2[1] - c1[1]) * t),
        int(c1[2] + (c2[2] - c1[2]) * t),
    )


def create_storybook_fallback_image(
    prompt: str,
    out_path: Path,
    accent_hex: str = "#FF8C42",
    size: tuple[int, int] = (1920, 1080),
) -> Path:
    """Create a cheerful, colorful illustrated storybook backdrop when image API is unavailable."""
    w, h = size
    seed = int(hashlib.md5(prompt.encode("utf-8")).hexdigest()[:8], 16)
    palettes = [
        ((118, 200, 255), (255, 241, 193), (123, 211, 137), (86, 179, 108)),
        ((255, 183, 197), (255, 236, 209), (144, 213, 165), (98, 179, 130)),
        ((150, 178, 255), (233, 213, 255), (126, 203, 181), (88, 165, 145)),
        ((255, 204, 128), (255, 245, 214), (156, 217, 132), (110, 180, 96)),
    ]
    sky_top, sky_bot, hill1, hill2 = palettes[seed % len(palettes)]
    accent = _hex_to_rgb(accent_hex)

    img = Image.new("RGB", (w, h), sky_top)
    draw = ImageDraw.Draw(img)

    # Vertical sky gradient
    for y in range(h):
        color = _blend(sky_top, sky_bot, y / max(1, h - 1))
        draw.line([(0, y), (w, y)], fill=color)

    # Smiling sun
    sun_x = int(w * (0.16 + ((seed % 7) * 0.1)))
    sun_y = int(h * 0.20)
    sun_r = int(min(w, h) * 0.10)
    draw.ellipse(
        [sun_x - sun_r - 22, sun_y - sun_r - 22, sun_x + sun_r + 22, sun_y + sun_r + 22],
        fill=(255, 244, 179),
    )
    draw.ellipse(
        [sun_x - sun_r, sun_y - sun_r, sun_x + sun_r, sun_y + sun_r],
        fill=(255, 214, 70),
    )

    # Soft fluffy clouds
    for i in range(4):
        cx = int(((seed * (i + 3)) % 100) / 100.0 * w)
        cy = int(h * (0.14 + (i % 3) * 0.08))
        r = int(w * 0.045)
        for dx, dy, scale in [(-r, 10, 0.8), (0, 0, 1.0), (r, 10, 0.85), (0, 18, 0.9)]:
            rr = int(r * scale)
            draw.ellipse([cx + dx - rr, cy + dy - rr, cx + dx + rr, cy + dy + rr], fill=(255, 255, 255))

    # Rolling hills
    draw.ellipse([-int(w * 0.2), int(h * 0.58), int(w * 0.7), int(h * 1.35)], fill=hill1)
    draw.ellipse([int(w * 0.35), int(h * 0.52), int(w * 1.25), int(h * 1.35)], fill=hill2)

    # Decorative floating stars / sparkles
    for i in range(14):
        sx = int(((seed * (i + 11) * 37) % 94 + 3) / 100.0 * w)
        sy = int(((seed * (i + 5) * 23) % 52 + 8) / 100.0 * h)
        sr = 8 + (i % 4) * 4
        draw.ellipse([sx - sr, sy - sr, sx + sr, sy + sr], fill=(255, 252, 224))

    # Cute storybook frame medallion in center
    cx, cy = w // 2, int(h * 0.48)
    card_w, card_h = int(w * 0.56), int(h * 0.36)
    x0, y0 = cx - card_w // 2, cy - card_h // 2
    x1, y1 = cx + card_w // 2, cy + card_h // 2
    draw.rounded_rectangle([x0 + 8, y0 + 10, x1 + 8, y1 + 10], radius=42, fill=(0, 0, 0))
    draw.rounded_rectangle([x0, y0, x1, y1], radius=42, fill=(255, 253, 247), outline=accent, width=10)

    # Render gentle scene summary inside storybook medallion
    clean = " ".join(prompt.split())
    wrapped = textwrap.wrap(clean[:140], width=36)[:4]
    font = _load_font(40, bold=True)
    total_h = len(wrapped) * 54
    ty = cy - total_h // 2
    for line in wrapped:
        bbox = draw.textbbox((0, 0), line, font=font)
        tw = bbox[2] - bbox[0]
        draw.text((cx - tw // 2, ty), line, font=font, fill=(58, 52, 74))
        ty += 54

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="JPEG", quality=92)
    return out_path


def generate_scene_image(
    prompt: str,
    out_path: Path,
    settings: dict[str, Any],
    accent_hex: str = "#FF8C42",
    aspect_ratio: str = "16:9",
    log: LogFn | None = None,
) -> Path:
    """Generate a vibrant 16:9 storybook illustration via Gemini/Imagen with graceful fallback."""
    api_key = str(settings.get("gemini_api_key", "") or "").strip()
    art_style = str(settings.get("art_style", ""))
    image_model = str(settings.get("gemini_image_model", "gemini-nano-banana-2.1"))
    if image_model.startswith(("imagen-", "gemini-2.5", "gemini-2.0")):
        image_model = "gemini-nano-banana-2.1"

    if not api_key:
        return create_storybook_fallback_image(prompt, out_path, accent_hex=accent_hex)

    full_prompt = f"{art_style}. Scene: {prompt}. Wide 16:9 composition, no text, no letters, no watermark."
    client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})

    for candidate_model in (image_model, "gemini-3.1-flash-lite-image"):
        def _invoke_img(m: str = candidate_model):
            return client.interactions.create(
                model=m,
                input=full_prompt,
                response_modalities=["image"],
                response_format={"type": "image", "aspect_ratio": aspect_ratio},
                timeout=45.0,
            )

        pool = ThreadPoolExecutor(max_workers=1)
        future = pool.submit(_invoke_img)
        try:
            interaction = future.result(timeout=48.0)
            pool.shutdown(wait=False)
            if interaction.output_image and interaction.output_image.data:
                img_bytes = base64.b64decode(interaction.output_image.data)
                img = (
                    Image.open(BytesIO(img_bytes))
                    .convert("RGB")
                    .resize((1920, 1080), Image.Resampling.LANCZOS)
                )
                out_path.parent.mkdir(parents=True, exist_ok=True)
                img.save(out_path, format="JPEG", quality=92)
                return out_path
        except FutureTimeout:
            pool.shutdown(wait=False, cancel_futures=True)
            if log:
                log(f"Image model {candidate_model} timed out after 48s; trying fallback...")
        except Exception as exc:
            pool.shutdown(wait=False, cancel_futures=True)
            if log:
                log(f"Image model {candidate_model} fallback triggered: {str(exc)[:140]}")

    return create_storybook_fallback_image(prompt, out_path, accent_hex=accent_hex)


def _draw_pill_badge(
    draw: ImageDraw.ImageDraw,
    x0: int | None,
    y0: int,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    fill: tuple[int, int, int],
    text_fill: tuple[int, int, int] = (255, 255, 255),
    pad_x: int = 32,
    pad_y: int = 16,
    radius: int = 32,
    outline: tuple[int, int, int] | None = None,
    outline_width: int = 0,
    center_in_width: int | None = None,
    align_right_x: int | None = None,
) -> tuple[int, int, int, int]:
    """Draw a rounded pill badge with pixel-centered text using full bbox bearings."""
    bb = draw.textbbox((0, 0), text, font=font)
    tw = bb[2] - bb[0]
    th = bb[3] - bb[1]
    bw = tw + pad_x * 2
    bh = th + pad_y * 2

    if center_in_width is not None:
        rx0 = (center_in_width - bw) // 2
    elif align_right_x is not None:
        rx0 = align_right_x - bw
    else:
        rx0 = x0 or 0

    draw.rounded_rectangle(
        [rx0, y0, rx0 + bw, y0 + bh],
        radius=radius,
        fill=fill,
        outline=outline,
        width=outline_width,
    )
    tx = rx0 + (bw - tw) // 2 - bb[0]
    ty = y0 + (bh - th) // 2 - bb[1]
    draw.text((tx, ty), text, font=font, fill=text_fill)
    return rx0, y0, bw, bh


def create_title_card(
    badge: str,
    title: str,
    subtitle: str,
    accent_hex: str,
    out_path: Path,
    size: tuple[int, int] = (1920, 1080),
) -> Path:
    """Create a cheerful 1080p story/poem chapter title card."""
    w, h = size
    accent = _hex_to_rgb(accent_hex)
    light_bg = _blend(accent, (255, 252, 242), 0.78)
    deep_bg = _blend(accent, (255, 240, 215), 0.55)

    img = Image.new("RGB", (w, h), light_bg)
    draw = ImageDraw.Draw(img)
    for y in range(h):
        draw.line([(0, y), (w, y)], fill=_blend(light_bg, deep_bg, y / max(1, h - 1)))

    # Playful polka bubbles around border
    for i in range(18):
        angle = (i / 18.0) * math.tau
        bx = int(w / 2 + math.cos(angle) * (w * 0.44))
        by = int(h / 2 + math.sin(angle) * (h * 0.42))
        br = 38 + (i % 3) * 22
        bubble_color = _blend(accent, (255, 255, 255), 0.45 if i % 2 == 0 else 0.7)
        draw.ellipse([bx - br, by - br, bx + br, by + br], fill=bubble_color)

    # Center white storybook plaque
    pad_x, pad_y = int(w * 0.14), int(h * 0.18)
    draw.rounded_rectangle(
        [pad_x + 12, pad_y + 14, w - pad_x + 12, h - pad_y + 14],
        radius=56,
        fill=_blend(accent, (40, 30, 50), 0.5),
    )
    draw.rounded_rectangle(
        [pad_x, pad_y, w - pad_x, h - pad_y],
        radius=56,
        fill=(255, 255, 255),
        outline=accent,
        width=14,
    )

    # Badge pill (pixel-centered)
    badge_font = _load_font(40, bold=True)
    badge_text = badge.upper()
    _, by0, _, bh = _draw_pill_badge(
        draw,
        x0=None,
        y0=pad_y + 68,
        text=badge_text,
        font=badge_font,
        fill=accent,
        text_fill=(255, 255, 255),
        pad_x=36,
        pad_y=18,
        radius=38,
        center_in_width=w,
    )

    # Title + Subtitle vertically balanced inside plaque
    title_font = _load_font(84, bold=True)
    lines = textwrap.wrap(title, width=24)[:3]
    sub_font = _load_font(44, bold=False)
    sub_lines = textwrap.wrap(subtitle, width=42)[:2] if subtitle else []

    title_block_h = len(lines) * 102
    sub_block_h = (len(sub_lines) * 56 + 44) if sub_lines else 0
    avail_top = by0 + bh + 32
    avail_bot = h - pad_y - 44
    content_h = title_block_h + sub_block_h
    ty = avail_top + max(18, (avail_bot - avail_top - content_h) // 2)

    for line in lines:
        tb = draw.textbbox((0, 0), line, font=title_font)
        tw = tb[2] - tb[0]
        draw.text(((w - tw) // 2 - tb[0], ty), line, font=title_font, fill=(45, 38, 66))
        ty += 102

    if sub_lines:
        sy = ty + 32
        for line in sub_lines:
            sb = draw.textbbox((0, 0), line, font=sub_font)
            sw = sb[2] - sb[0]
            draw.text(((w - sw) // 2 - sb[0], sy), line, font=sub_font, fill=(102, 92, 126))
            sy += 56

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="JPEG", quality=92)
    return out_path


def create_youtube_thumbnail(
    hero_image_path: Path,
    title: str,
    duration_minutes: int,
    channel_name: str,
    out_path: Path,
) -> Path:
    """Create a bright, high-contrast 1280x720 YouTube thumbnail."""
    w, h = 1280, 720
    base = Image.open(hero_image_path).convert("RGB").resize((w, h), Image.Resampling.LANCZOS)
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)

    # Bottom gradient scrim for legible bold text
    for y in range(int(h * 0.42), h):
        alpha = int(205 * ((y - h * 0.42) / (h * 0.58)))
        odraw.line([(0, y), (w, y)], fill=(20, 16, 44, alpha))

    img = Image.alpha_composite(base.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(img)

    # Top-left duration badge (pixel-centered inside white border)
    badge_font = _load_font(34, bold=True)
    badge_text = f"{duration_minutes} MIN STORIES & RHYMES"
    _draw_pill_badge(
        draw,
        x0=36,
        y0=30,
        text=badge_text,
        font=badge_font,
        fill=(255, 89, 94),
        text_fill=(255, 255, 255),
        pad_x=28,
        pad_y=16,
        radius=28,
        outline=(255, 255, 255),
        outline_width=5,
    )

    # Top-right channel pill (pixel-centered)
    ch_font = _load_font(28, bold=True)
    _draw_pill_badge(
        draw,
        x0=None,
        y0=32,
        text=channel_name,
        font=ch_font,
        fill=(255, 202, 58),
        text_fill=(40, 30, 60),
        pad_x=24,
        pad_y=14,
        radius=24,
        align_right_x=w - 36,
    )

    # Big chunky title at bottom with stroke
    title_font = _load_font(74, bold=True)
    short_title = title.split("|")[0].strip()
    lines = textwrap.wrap(short_title, width=22)[:2]
    ty = h - 40 - len(lines) * 88
    for line in lines:
        draw.text(
            (48, ty),
            line,
            font=title_font,
            fill=(255, 245, 110),
            stroke_width=6,
            stroke_fill=(30, 20, 60),
        )
        ty += 88

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="JPEG", quality=94)
    return out_path
