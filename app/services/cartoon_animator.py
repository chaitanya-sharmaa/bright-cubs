from __future__ import annotations

import math
import struct
import subprocess
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from app.services.video_assembler import _escape_ffmpeg_path, probe_duration

RENDER_W = 1280
RENDER_H = 720
FPS = 30


def _load_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    paths = (
        [
            "C:/Windows/Fonts/comicbd.ttf",
            "C:/Windows/Fonts/segoeuib.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
        ]
        if bold
        else [
            "C:/Windows/Fonts/comic.ttf",
            "C:/Windows/Fonts/segoeui.ttf",
            "C:/Windows/Fonts/arial.ttf",
        ]
    )
    for p in paths:
        if Path(p).exists():
            try:
                return ImageFont.truetype(p, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _extract_audio_envelope(audio_path: Path, total_frames: int, fps: int = FPS) -> list[float]:
    """Compute per-frame normalized audio loudness (0.0..1.0) for cartoon lip-sync."""
    sample_rate = 3000
    cmd = [
        "ffmpeg",
        "-v", "error",
        "-i", str(audio_path),
        "-ac", "1",
        "-ar", str(sample_rate),
        "-f", "s16le",
        "pipe:1",
    ]
    proc = subprocess.run(cmd, capture_output=True, check=False)
    raw = proc.stdout
    if not raw or len(raw) < 4:
        return [0.0] * total_frames

    n_samples = len(raw) // 2
    samples = struct.unpack(f"<{n_samples}h", raw[: n_samples * 2])
    spf = max(1, sample_rate // fps)
    env: list[float] = []
    peak = 1.0

    for f in range(total_frames):
        start = f * spf
        chunk = samples[start : start + spf]
        if not chunk:
            env.append(0.0)
            continue
        rms = math.sqrt(sum(s * s for s in chunk) / len(chunk))
        peak = max(peak, rms)
        env.append(rms)

    norm = [min(1.0, (v / max(1200.0, peak * 0.72))) for v in env]
    # Smooth slightly so mouth movement looks natural, not jittery
    smoothed: list[float] = []
    for i, val in enumerate(norm):
        prev = norm[i - 1] if i > 0 else val
        nxt = norm[i + 1] if i + 1 < len(norm) else val
        smoothed.append(0.25 * prev + 0.5 * val + 0.25 * nxt)
    return smoothed


def _blend(c1: tuple[int, int, int], c2: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return (
        int(c1[0] + (c2[0] - c1[0]) * t),
        int(c1[1] + (c2[1] - c1[1]) * t),
        int(c1[2] + (c2[2] - c1[2]) * t),
    )


def _draw_sky_gradient(draw: ImageDraw.ImageDraw, top: tuple[int, int, int], bot: tuple[int, int, int]) -> None:
    step = 6
    for y in range(0, RENDER_H, step):
        col = _blend(top, bot, y / max(1, RENDER_H - 1))
        draw.rectangle([0, y, RENDER_W, y + step], fill=col)


def _draw_cloud(draw: ImageDraw.ImageDraw, cx: float, cy: float, scale: float = 1.0) -> None:
    r = int(34 * scale)
    offsets = [(-r, 8, 0.8), (0, 0, 1.05), (r, 8, 0.85), (int(r * 0.45), 14, 0.78), (-int(r * 0.45), 14, 0.78)]
    for dx, dy, s in offsets:
        rr = int(r * s)
        draw.ellipse([cx + dx - rr, cy + dy - rr, cx + dx + rr, cy + dy + rr], fill=(255, 255, 255))


def _draw_smiling_sun(draw: ImageDraw.ImageDraw, cx: float, cy: float, t: float) -> None:
    # Rotating sunbeams
    for i in range(12):
        ang = t * 0.45 + (i / 12.0) * math.tau
        x1 = cx + math.cos(ang) * 66
        y1 = cy + math.sin(ang) * 66
        x2 = cx + math.cos(ang) * 96
        y2 = cy + math.sin(ang) * 96
        draw.line([(x1, y1), (x2, y2)], fill=(255, 224, 90), width=10)
    draw.ellipse([cx - 60, cy - 60, cx + 60, cy + 60], fill=(255, 212, 59), outline=(255, 178, 36), width=5)
    # Cute face on sun
    draw.ellipse([cx - 22, cy - 14, cx - 10, cy - 2], fill=(80, 50, 20))
    draw.ellipse([cx + 10, cy - 14, cx + 22, cy - 2], fill=(80, 50, 20))
    draw.ellipse([cx - 32, cy + 2, cx - 18, cy + 12], fill=(255, 150, 130))
    draw.ellipse([cx + 18, cy + 2, cx + 32, cy + 12], fill=(255, 150, 130))
    draw.arc([cx - 18, cy - 2, cx + 18, cy + 24], start=15, end=165, fill=(80, 50, 20), width=4)


def _draw_rainbow(draw: ImageDraw.ImageDraw, t: float) -> None:
    colors = [
        (255, 99, 108),
        (255, 165, 76),
        (255, 225, 92),
        (114, 216, 130),
        (92, 184, 255),
        (168, 130, 255),
    ]
    pulse = math.sin(t * 1.4) * 6
    cx, cy = RENDER_W // 2, int(RENDER_H * 0.78)
    for idx, col in enumerate(colors):
        rad = 470 - idx * 24 + pulse
        draw.arc([cx - rad, cy - rad, cx + rad, cy + rad], start=190, end=350, fill=col, width=22)


def _draw_tree(draw: ImageDraw.ImageDraw, x: float, ground_y: float, scale: float, t: float, phase: float) -> None:
    sway = math.sin(t * 1.6 + phase) * 8 * scale
    trunk_w = int(28 * scale)
    trunk_h = int(125 * scale)
    draw.rounded_rectangle(
        [x - trunk_w // 2, ground_y - trunk_h, x + trunk_w // 2, ground_y + 12],
        radius=10,
        fill=(145, 92, 54),
    )
    canopy_y = ground_y - trunk_h - int(20 * scale)
    for dx, dy, r, col in [
        (-45, 10, 58, (74, 178, 92)),
        (45, 12, 56, (66, 168, 84)),
        (0, -30, 68, (94, 198, 108)),
    ]:
        rr = int(r * scale)
        cx = x + dx * scale + sway
        cy = canopy_y + dy * scale
        draw.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], fill=col)


def _draw_flower(draw: ImageDraw.ImageDraw, x: float, y: float, color: tuple[int, int, int], t: float, phase: float) -> None:
    sway = math.sin(t * 2.4 + phase) * 5
    draw.line([(x, y + 28), (x + sway, y)], fill=(65, 165, 78), width=5)
    fx, fy = x + sway, y
    for i in range(5):
        a = (i / 5.0) * math.tau + t * 0.3
        px = fx + math.cos(a) * 11
        py = fy + math.sin(a) * 11
        draw.ellipse([px - 8, py - 8, px + 8, py + 8], fill=color)
    draw.ellipse([fx - 7, fy - 7, fx + 7, fy + 7], fill=(255, 220, 70))


def _draw_background(draw: ImageDraw.ImageDraw, setting: str, t: float) -> None:
    setting = (setting or "meadow").lower()

    if setting == "starry_night":
        _draw_sky_gradient(draw, (28, 34, 82), (76, 68, 138))
        # Twinkling stars
        for i in range(24):
            sx = (i * 137 + 45) % (RENDER_W - 80) + 40
            sy = (i * 67 + 25) % 310 + 20
            twinkle = 0.5 + 0.5 * math.sin(t * 3.5 + i)
            r = int(4 + twinkle * 6)
            draw.ellipse([sx - r, sy - r, sx + r, sy + r], fill=(255, 246, 175))
        # Smiling crescent moon
        mx, my = 1080, 125 + math.sin(t * 1.2) * 8
        draw.ellipse([mx - 58, my - 58, mx + 58, my + 58], fill=(255, 240, 150))
        draw.ellipse([mx - 30, my - 66, mx + 72, my + 38], fill=(42, 46, 98))
        # Soft night hills
        draw.ellipse([-220, 440, 880, 920], fill=(58, 92, 118))
        draw.ellipse([420, 420, 1520, 940], fill=(44, 74, 102))
        return

    if setting == "living_room":
        _draw_sky_gradient(draw, (255, 248, 232), (250, 234, 206))
        # Sunny window with drifting clouds
        wx0, wy0, wx1, wy1 = 440, 62, 840, 290
        draw.rounded_rectangle([wx0, wy0, wx1, wy1], radius=22, fill=(138, 212, 255), outline=(255, 255, 255), width=12)
        cx = wx0 + ((t * 24) % (wx1 - wx0 - 40)) + 20
        _draw_cloud(draw, cx, wy0 + 82, scale=0.6)
        draw.line([(640, wy0), (640, wy1)], fill=(255, 255, 255), width=9)
        draw.line([(wx0, 176), (wx1, 176)], fill=(255, 255, 255), width=9)
        # Cozy couch behind characters
        draw.rounded_rectangle([240, 355, 1040, 505], radius=34, fill=(106, 174, 214), outline=(66, 126, 166), width=5)
        draw.rounded_rectangle([210, 410, 285, 515], radius=24, fill=(92, 160, 200), outline=(66, 126, 166), width=5)
        draw.rounded_rectangle([995, 410, 1070, 515], radius=24, fill=(92, 160, 200), outline=(66, 126, 166), width=5)
        # Warm wooden floor + cozy rug
        draw.rectangle([0, 495, RENDER_W, RENDER_H], fill=(224, 184, 138))
        draw.ellipse([140, 520, 1140, 755], fill=(255, 214, 153), outline=(255, 255, 255), width=8)
        return

    if setting == "kitchen":
        _draw_sky_gradient(draw, (242, 252, 255), (222, 244, 248))
        # Sunny window
        wx0, wy0, wx1, wy1 = 460, 58, 820, 260
        draw.rounded_rectangle([wx0, wy0, wx1, wy1], radius=20, fill=(142, 214, 255), outline=(255, 255, 255), width=10)
        _draw_cloud(draw, wx0 + ((t * 20) % 280) + 40, wy0 + 70, scale=0.55)
        # Cabinets & counter
        draw.rectangle([0, 350, RENDER_W, 495], fill=(255, 224, 178))
        draw.rectangle([0, 340, RENDER_W, 365], fill=(255, 255, 255))
        # Fruit bowl + rising gentle steam puffs
        draw.chord([140, 285, 270, 355], start=0, end=180, fill=(255, 118, 92), outline=(180, 66, 48), width=4)
        draw.ellipse([162, 284, 204, 324], fill=(238, 66, 76))
        draw.ellipse([204, 280, 246, 322], fill=(255, 204, 62))
        for i in range(3):
            sy = 310 - ((t * 28 + i * 24) % 75)
            sx = 1080 + math.sin(t * 2.5 + i) * 10
            draw.ellipse([sx - 10, sy - 10, sx + 10, sy + 10], fill=(255, 255, 255))
        draw.rounded_rectangle([1045, 295, 1115, 344], radius=12, fill=(255, 152, 92), outline=(160, 82, 42), width=4)
        # Tiled floor
        draw.rectangle([0, 495, RENDER_W, RENDER_H], fill=(246, 236, 218))
        return

    if setting == "car_ride":
        # Scrolling outside scenery through car window
        _draw_sky_gradient(draw, (118, 208, 255), (218, 244, 255))
        for i in range(4):
            cx = (RENDER_W - ((t * 95 + i * 360) % (RENDER_W + 260))) + 80
            _draw_cloud(draw, cx, 95 + (i % 2) * 35, scale=0.9)
        for i in range(5):
            tx = (RENDER_W - ((t * 170 + i * 300) % (RENDER_W + 200))) + 60
            _draw_tree(draw, tx, 415, 0.85, t, i)
        # Car interior frame + orange safety seat backing
        draw.rectangle([0, 0, RENDER_W, 44], fill=(74, 82, 102))
        draw.rectangle([0, 0, 56, RENDER_H], fill=(74, 82, 102))
        draw.rectangle([RENDER_W - 56, 0, RENDER_W, RENDER_H], fill=(74, 82, 102))
        draw.rectangle([0, 420, RENDER_W, RENDER_H], fill=(104, 114, 138))
        draw.rounded_rectangle([420, 320, 860, 680], radius=46, fill=(255, 146, 54), outline=(196, 94, 22), width=6)
        return

    if setting == "library":
        _draw_sky_gradient(draw, (254, 246, 228), (244, 230, 200))
        # Colorful bookshelves in background
        book_cols = [(238, 96, 106), (78, 168, 222), (108, 204, 126), (255, 196, 61), (176, 132, 238)]
        draw.rounded_rectangle([90, 90, 1190, 485], radius=16, fill=(186, 136, 88), outline=(132, 88, 52), width=6)
        for shelf_y in (210, 340, 470):
            draw.rectangle([102, shelf_y, 1178, shelf_y + 14], fill=(142, 96, 56))
            for bx in range(118, 1140, 42):
                col = book_cols[((bx // 42) + shelf_y) % len(book_cols)]
                bh = 76 + ((bx * 7) % 28)
                draw.rounded_rectangle([bx, shelf_y - bh, bx + 32, shelf_y], radius=4, fill=col)
        draw.rectangle([0, 495, RENDER_W, RENDER_H], fill=(224, 190, 148))
        draw.ellipse([180, 525, 1100, 750], fill=(176, 218, 186), outline=(255, 255, 255), width=7)
        return

    if setting == "playroom":
        _draw_sky_gradient(draw, (255, 244, 224), (255, 232, 200))
        # Sunny window
        wx0, wy0, wx1, wy1 = 440, 70, 840, 320
        draw.rounded_rectangle([wx0, wy0, wx1, wy1], radius=24, fill=(140, 214, 255), outline=(255, 255, 255), width=12)
        cx = wx0 + ((t * 28) % (wx1 - wx0 - 40)) + 20
        _draw_cloud(draw, cx, wy0 + 95, scale=0.65)
        draw.line([(640, wy0), (640, wy1)], fill=(255, 255, 255), width=10)
        draw.line([(wx0, 195), (wx1, 195)], fill=(255, 255, 255), width=10)
        # Bunting banner flags
        flag_cols = [(255, 107, 107), (255, 209, 102), (6, 214, 160), (78, 168, 222), (181, 131, 255)]
        for i in range(12):
            fx = i * 112
            sway = math.sin(t * 2.5 + i * 0.6) * 5
            draw.polygon([(fx, 0), (fx + 100, 0), (fx + 50 + sway, 62)], fill=flag_cols[i % len(flag_cols)])
        # Cozy playroom rug & floor
        draw.rectangle([0, 480, RENDER_W, RENDER_H], fill=(242, 206, 162))
        draw.ellipse([120, 500, 1160, 760], fill=(255, 190, 152), outline=(255, 255, 255), width=8)
        return

    # Outdoor sunny worlds: meadow, forest, rainbow_garden
    _draw_sky_gradient(draw, (112, 202, 255), (222, 245, 255))
    if setting == "rainbow_garden":
        _draw_rainbow(draw, t)

    _draw_smiling_sun(draw, 145, 120, t)

    # Drifting clouds
    for i, (base_x, y, sc, spd) in enumerate([(260, 110, 1.0, 22), (760, 88, 1.15, 16), (1120, 140, 0.85, 26)]):
        cx = (base_x + t * spd) % (RENDER_W + 240) - 120
        _draw_cloud(draw, cx, y, scale=sc)

    # Rolling green hills
    draw.ellipse([-240, 430, 860, 920], fill=(124, 214, 118))
    draw.ellipse([420, 410, 1520, 940], fill=(96, 196, 102))

    if setting == "forest":
        _draw_tree(draw, 135, 515, 1.15, t, 0.0)
        _draw_tree(draw, 1140, 520, 1.2, t, 1.5)
        _draw_tree(draw, 300, 470, 0.78, t, 2.7)
        _draw_tree(draw, 975, 472, 0.82, t, 0.8)
    else:
        _draw_tree(draw, 110, 505, 0.95, t, 0.3)
        _draw_tree(draw, 1165, 510, 1.0, t, 1.7)

    # Swaying flowers along foreground
    flower_colors = [(255, 110, 135), (255, 196, 61), (168, 128, 255), (255, 148, 86)]
    for idx, fx in enumerate([160, 270, 420, 860, 1010, 1120]):
        _draw_flower(draw, fx, 595 + (idx % 2) * 18, flower_colors[idx % len(flower_colors)], t, idx * 0.9)


def _draw_human_character(
    draw: ImageDraw.ImageDraw,
    role: str,
    cx: float,
    base_y: float,
    t: float,
    mouth_open: float,
    phase: float = 0.0,
    scale: float = 1.0,
) -> None:
    """Draw adorable animated 2D Pixar-inspired human family characters (Leo, Lola, Dad, Mom)."""
    is_adult = role in ("dad", "mom")
    s = scale * (1.16 if is_adult else 0.92)
    bounce = abs(math.sin(t * (2.2 if is_adult else 3.3) + phase)) * (10 if is_adult else 18) * s
    cy = base_y - bounce - (32 if is_adult else 0)
    outline = (62, 44, 38)

    # Ground shadow
    sh_rx = int((74 - bounce * 0.4) * s)
    draw.ellipse([cx - sh_rx, base_y + 82 * scale, cx + sh_rx, base_y + 106 * scale], fill=(0, 0, 0) if False else (128, 140, 128))

    skin = (255, 216, 186) if role in ("leo", "lola", "mom") else (246, 202, 168)
    styles = {
        "leo": {"hair": (214, 96, 36), "shirt": (255, 255, 255), "overalls": (255, 134, 42), "eye": (46, 136, 216)},
        "lola": {"hair": (236, 178, 72), "shirt": (255, 250, 248), "overalls": (255, 94, 114), "eye": (52, 132, 208)},
        "dad": {"hair": (76, 48, 34), "shirt": (42, 148, 86), "overalls": (46, 84, 146), "eye": (68, 46, 34)},
        "mom": {"hair": (118, 66, 42), "shirt": (236, 152, 182), "overalls": (122, 108, 172), "eye": (78, 52, 38)},
    }
    st = styles[role]

    # Waving arms
    wave_l = math.sin(t * 4.5 + phase) * 24 * s
    wave_r = math.cos(t * 4.0 + phase) * 20 * s
    draw.line([(cx - 48 * s, cy + 12 * s), (cx - 94 * s, cy - 12 * s + wave_l)], fill=st["shirt"], width=int(22 * s))
    draw.ellipse([cx - 108 * s, cy - 26 * s + wave_l, cx - 80 * s, cy + 2 * s + wave_l], fill=skin, outline=outline, width=3)
    draw.line([(cx + 48 * s, cy + 12 * s), (cx + 94 * s, cy - 10 * s + wave_r)], fill=st["shirt"], width=int(22 * s))
    draw.ellipse([cx + 80 * s, cy - 24 * s + wave_r, cx + 108 * s, cy + 4 * s + wave_r], fill=skin, outline=outline, width=3)

    # Legs / Shoes
    draw.rounded_rectangle([cx - 42 * s, cy + 58 * s, cx - 10 * s, cy + 102 * s], radius=10, fill=st["overalls"], outline=outline, width=3)
    draw.rounded_rectangle([cx + 10 * s, cy + 58 * s, cx + 42 * s, cy + 102 * s], radius=10, fill=st["overalls"], outline=outline, width=3)
    draw.ellipse([cx - 50 * s, cy + 88 * s, cx - 6 * s, cy + 114 * s], fill=(255, 134, 42) if role == "leo" else (255, 255, 255), outline=outline, width=3)
    draw.ellipse([cx + 6 * s, cy + 88 * s, cx + 50 * s, cy + 114 * s], fill=(255, 134, 42) if role == "leo" else (255, 255, 255), outline=outline, width=3)

    # Torso / Outfit
    if role == "lola":
        # Cute A-line white cherry-print dress
        draw.polygon(
            [(cx - 46 * s, cy - 12 * s), (cx + 46 * s, cy - 12 * s), (cx + 68 * s, cy + 84 * s), (cx - 68 * s, cy + 84 * s)],
            fill=st["shirt"],
            outline=outline,
        )
        # Cute little red cherries on dress
        for dx, dy in [(-24, 24), (16, 18), (-8, 52), (28, 56), (-36, 62)]:
            draw.ellipse([cx + dx * s - 7 * s, cy + dy * s - 7 * s, cx + dx * s + 7 * s, cy + dy * s + 7 * s], fill=(235, 62, 82))
    else:
        draw.rounded_rectangle([cx - 54 * s, cy - 16 * s, cx + 54 * s, cy + 78 * s], radius=28, fill=st["shirt"], outline=outline, width=4)
        if role == "leo":
            # Orange overalls + buttons
            draw.rounded_rectangle([cx - 46 * s, cy + 12 * s, cx + 46 * s, cy + 78 * s], radius=18, fill=st["overalls"], outline=outline, width=3)
            draw.rectangle([cx - 34 * s, cy - 14 * s, cx - 18 * s, cy + 18 * s], fill=st["overalls"])
            draw.rectangle([cx + 18 * s, cy - 14 * s, cx + 34 * s, cy + 18 * s], fill=st["overalls"])
            draw.ellipse([cx - 30 * s, cy + 12 * s, cx - 20 * s, cy + 22 * s], fill=(255, 224, 82))
            draw.ellipse([cx + 20 * s, cy + 12 * s, cx + 30 * s, cy + 22 * s], fill=(255, 224, 82))

    # Head
    hy = cy - 68 * s
    # Back hair for Lola / Mom
    if role == "lola":
        draw.ellipse([cx - 72 * s, hy - 54 * s, cx + 72 * s, hy + 64 * s], fill=st["hair"], outline=outline, width=4)
    elif role == "mom":
        draw.ellipse([cx + 38 * s, hy - 44 * s, cx + 92 * s, hy + 28 * s], fill=st["hair"], outline=outline, width=4)
        draw.ellipse([cx - 66 * s, hy - 56 * s, cx + 66 * s, hy + 44 * s], fill=st["hair"], outline=outline, width=4)

    # Ears
    draw.ellipse([cx - 70 * s, hy - 8 * s, cx - 48 * s, hy + 18 * s], fill=skin, outline=outline, width=3)
    draw.ellipse([cx + 48 * s, hy - 8 * s, cx + 70 * s, hy + 18 * s], fill=skin, outline=outline, width=3)

    # Face circle
    draw.ellipse([cx - 60 * s, hy - 52 * s, cx + 60 * s, hy + 56 * s], fill=skin, outline=outline, width=4)

    # Front Hair / Curls / Hair Clip
    if role == "leo":
        for dx, dy, r in [(-40, -44, 24), (-14, -56, 26), (18, -54, 26), (42, -40, 22), (0, -64, 20)]:
            draw.ellipse([cx + (dx - r) * s, hy + (dy - r) * s, cx + (dx + r) * s, hy + (dy + r) * s], fill=st["hair"], outline=outline, width=3)
    elif role == "lola":
        draw.chord([cx - 64 * s, hy - 58 * s, cx + 64 * s, hy + 10 * s], start=180, end=360, fill=st["hair"], outline=outline, width=3)
        # Signature yellow hair clip
        draw.rounded_rectangle([cx - 48 * s, hy - 34 * s, cx - 22 * s, hy - 22 * s], radius=6, fill=(255, 214, 52), outline=outline, width=2)
    else:
        draw.chord([cx - 62 * s, hy - 58 * s, cx + 62 * s, hy + 4 * s], start=185, end=355, fill=st["hair"], outline=outline, width=3)

    # Dad's friendly neat beard
    if role == "dad":
        draw.chord([cx - 52 * s, hy + 4 * s, cx + 52 * s, hy + 58 * s], start=10, end=170, fill=st["hair"])

    # Rosy cheeks
    draw.ellipse([cx - 46 * s, hy + 6 * s, cx - 26 * s, hy + 20 * s], fill=(255, 152, 162))
    draw.ellipse([cx + 26 * s, hy + 6 * s, cx + 46 * s, hy + 20 * s], fill=(255, 152, 162))

    # Big expressive blinking eyes
    blink_cycle = (t + phase * 0.7) % 3.5
    is_blinking = blink_cycle > 3.32
    for ex in (cx - 24 * s, cx + 24 * s):
        ey = hy - 8 * s
        if is_blinking:
            draw.arc([ex - 12 * s, ey - 6 * s, ex + 12 * s, ey + 8 * s], start=180, end=360, fill=outline, width=4)
        else:
            draw.ellipse([ex - 13 * s, ey - 14 * s, ex + 13 * s, ey + 14 * s], fill=(255, 255, 255), outline=outline, width=2)
            draw.ellipse([ex - 9 * s, ey - 10 * s, ex + 9 * s, ey + 10 * s], fill=st["eye"])
            draw.ellipse([ex - 5 * s, ey - 6 * s, ex + 5 * s, ey + 6 * s], fill=(30, 24, 38))
            draw.ellipse([ex - 5 * s, ey - 9 * s, ex + 1 * s, ey - 3 * s], fill=(255, 255, 255))

    # Audio-reactive lip-synced talking mouth
    if mouth_open > 0.16:
        mh = int((6 + mouth_open * 22) * s)
        draw.ellipse(
            [cx - 17 * s, hy + 18 * s, cx + 17 * s, hy + 18 * s + mh],
            fill=(214, 72, 92),
            outline=outline,
            width=3,
        )
        draw.ellipse(
            [cx - 9 * s, hy + 18 * s + mh // 2, cx + 9 * s, hy + 18 * s + mh - 2],
            fill=(255, 146, 162),
        )
    else:
        draw.arc([cx - 16 * s, hy + 12 * s, cx + 16 * s, hy + 34 * s], start=15, end=165, fill=outline, width=4)


def _draw_character(
    draw: ImageDraw.ImageDraw,
    species: str,
    cx: float,
    base_y: float,
    t: float,
    mouth_open: float,
    phase: float = 0.0,
    scale: float = 1.0,
) -> None:
    """Draw an adorable 2D cartoon toddler character with bounce, blink, wave, and lip-sync."""
    species = (species or "leo").lower()
    if species == "milo":
        species = "leo"
    elif species == "ruby":
        species = "lola"
    if species in ("leo", "lola", "dad", "mom"):
        _draw_human_character(draw, species, cx, base_y, t, mouth_open, phase=phase, scale=scale)
        return
    # Cheerful rhythmic bounce
    bounce = abs(math.sin(t * 3.1 + phase)) * 18 * scale
    cy = base_y - bounce
    s = scale

    # Ground shadow shrinks when bouncing
    sh_rx = int((76 - bounce * 0.5) * s)
    draw.ellipse([cx - sh_rx, base_y + 78 * s, cx + sh_rx, base_y + 104 * s], fill=(70, 148, 76))

    palette = {
        "bear": ((168, 110, 68), (236, 198, 158), (92, 54, 34)),
        "bunny": ((248, 244, 240), (255, 194, 208), (226, 130, 152)),
        "squirrel": ((214, 118, 52), (255, 224, 184), (112, 58, 28)),
        "duck": ((255, 214, 64), (255, 238, 148), (255, 134, 42)),
        "fox": ((236, 114, 48), (255, 246, 236), (62, 42, 36)),
        "owl": ((118, 146, 226), (218, 228, 255), (255, 178, 58)),
    }
    body_col, belly_col, accent_col = palette.get(species, palette["bear"])
    outline = (62, 46, 40)

    # Fluffy tail for squirrel / fox
    if species in ("squirrel", "fox"):
        tail_sway = math.sin(t * 4.0 + phase) * 14 * s
        draw.ellipse(
            [cx + 42 * s, cy - 35 * s + tail_sway, cx + 132 * s, cy + 72 * s + tail_sway],
            fill=body_col,
            outline=outline,
            width=4,
        )

    # Waving arms / wings
    wave_l = math.sin(t * 5.2 + phase) * 26 * s
    wave_r = math.cos(t * 4.6 + phase) * 22 * s
    draw.line([(cx - 56 * s, cy + 12 * s), (cx - 102 * s, cy - 18 * s + wave_l)], fill=body_col, width=int(24 * s))
    draw.ellipse([cx - 116 * s, cy - 32 * s + wave_l, cx - 88 * s, cy - 4 * s + wave_l], fill=body_col, outline=outline, width=3)
    draw.line([(cx + 56 * s, cy + 12 * s), (cx + 102 * s, cy - 14 * s + wave_r)], fill=body_col, width=int(24 * s))
    draw.ellipse([cx + 88 * s, cy - 28 * s + wave_r, cx + 116 * s, cy + 0 * s + wave_r], fill=body_col, outline=outline, width=3)

    # Chubby torso + belly
    draw.ellipse([cx - 72 * s, cy - 22 * s, cx + 72 * s, cy + 90 * s], fill=body_col, outline=outline, width=4)
    draw.ellipse([cx - 44 * s, cy + 2 * s, cx + 44 * s, cy + 74 * s], fill=belly_col)

    # Cute little feet
    draw.ellipse([cx - 52 * s, cy + 68 * s, cx - 12 * s, cy + 96 * s], fill=body_col, outline=outline, width=4)
    draw.ellipse([cx + 12 * s, cy + 68 * s, cx + 52 * s, cy + 96 * s], fill=body_col, outline=outline, width=4)

    # Head + Ears
    hy = cy - 72 * s
    ear_bob = math.sin(t * 3.5 + phase) * 5 * s
    if species == "bunny":
        draw.ellipse([cx - 46 * s, hy - 118 * s + ear_bob, cx - 12 * s, hy - 22 * s], fill=body_col, outline=outline, width=4)
        draw.ellipse([cx - 38 * s, hy - 102 * s + ear_bob, cx - 20 * s, hy - 34 * s], fill=belly_col)
        draw.ellipse([cx + 12 * s, hy - 118 * s - ear_bob, cx + 46 * s, hy - 22 * s], fill=body_col, outline=outline, width=4)
        draw.ellipse([cx + 20 * s, hy - 102 * s - ear_bob, cx + 38 * s, hy - 34 * s], fill=belly_col)
    elif species == "fox":
        draw.polygon([(cx - 58 * s, hy - 24 * s), (cx - 42 * s, hy - 86 * s), (cx - 10 * s, hy - 44 * s)], fill=body_col, outline=outline)
        draw.polygon([(cx + 58 * s, hy - 24 * s), (cx + 42 * s, hy - 86 * s), (cx + 10 * s, hy - 44 * s)], fill=body_col, outline=outline)
    elif species not in ("duck", "owl"):
        # Round bear / squirrel ears
        draw.ellipse([cx - 66 * s, hy - 68 * s, cx - 24 * s, hy - 26 * s], fill=body_col, outline=outline, width=4)
        draw.ellipse([cx - 56 * s, hy - 58 * s, cx - 34 * s, hy - 36 * s], fill=belly_col)
        draw.ellipse([cx + 24 * s, hy - 68 * s, cx + 66 * s, hy - 26 * s], fill=body_col, outline=outline, width=4)
        draw.ellipse([cx + 34 * s, hy - 58 * s, cx + 56 * s, hy - 36 * s], fill=belly_col)

    # Head circle
    draw.ellipse([cx - 68 * s, hy - 58 * s, cx + 68 * s, hy + 56 * s], fill=body_col, outline=outline, width=4)

    # Snout patch
    if species not in ("duck", "owl"):
        draw.ellipse([cx - 34 * s, hy - 6 * s, cx + 34 * s, hy + 44 * s], fill=belly_col)

    # Rosy cheeks
    draw.ellipse([cx - 54 * s, hy + 4 * s, cx - 32 * s, hy + 20 * s], fill=(255, 152, 162))
    draw.ellipse([cx + 32 * s, hy + 4 * s, cx + 54 * s, hy + 20 * s], fill=(255, 152, 162))

    # Periodic blinking eyes
    blink_cycle = (t + phase * 0.7) % 3.4
    is_blinking = blink_cycle > 3.24
    for ex in (cx - 26 * s, cx + 26 * s):
        ey = hy - 14 * s
        if is_blinking:
            draw.arc([ex - 11 * s, ey - 6 * s, ex + 11 * s, ey + 8 * s], start=180, end=360, fill=outline, width=4)
        else:
            draw.ellipse([ex - 11 * s, ey - 12 * s, ex + 11 * s, ey + 12 * s], fill=(42, 34, 48))
            draw.ellipse([ex - 5 * s, ey - 8 * s, ex + 1 * s, ey - 2 * s], fill=(255, 255, 255))

    # Nose / Beak + Audio-Reactive Lip-Synced Mouth
    if species in ("duck", "owl"):
        beak_open = int(mouth_open * 16 * s)
        draw.polygon(
            [(cx - 18 * s, hy + 4 * s), (cx + 18 * s, hy + 4 * s), (cx, hy + 18 * s - beak_open // 3)],
            fill=accent_col,
            outline=outline,
        )
        draw.polygon(
            [(cx - 14 * s, hy + 8 * s + beak_open), (cx + 14 * s, hy + 8 * s + beak_open), (cx, hy + 24 * s + beak_open)],
            fill=accent_col,
            outline=outline,
        )
    else:
        draw.ellipse([cx - 10 * s, hy - 2 * s, cx + 10 * s, hy + 12 * s], fill=accent_col)
        if mouth_open > 0.16:
            mh = int((6 + mouth_open * 22) * s)
            draw.ellipse(
                [cx - 18 * s, hy + 14 * s, cx + 18 * s, hy + 14 * s + mh],
                fill=(214, 72, 92),
                outline=outline,
                width=3,
            )
            # Cute tongue
            draw.ellipse(
                [cx - 10 * s, hy + 14 * s + mh // 2, cx + 10 * s, hy + 14 * s + mh - 2],
                fill=(255, 146, 162),
            )
        else:
            draw.arc([cx - 18 * s, hy + 8 * s, cx + 18 * s, hy + 30 * s], start=15, end=165, fill=outline, width=4)


def _draw_prop(draw: ImageDraw.ImageDraw, prop: str, t: float) -> None:
    prop = (prop or "sparkles").lower()
    cx, cy = RENDER_W // 2, 360 + math.sin(t * 2.8) * 16

    if prop == "acorn":
        draw.ellipse([cx - 28, cy - 16, cx + 28, cy + 40], fill=(255, 200, 62), outline=(145, 92, 30), width=4)
        draw.chord([cx - 34, cy - 34, cx + 34, cy + 12], start=180, end=360, fill=(148, 86, 42), outline=(92, 52, 24), width=4)
    elif prop == "apple":
        draw.ellipse([cx - 32, cy - 22, cx + 32, cy + 36], fill=(238, 66, 76), outline=(140, 28, 36), width=4)
        draw.line([(cx, cy - 22), (cx + 6, cy - 42)], fill=(112, 68, 36), width=6)
        draw.ellipse([cx + 4, cy - 40, cx + 28, cy - 22], fill=(82, 194, 96))
    elif prop == "heart":
        for i, ox in enumerate([-60, 0, 60]):
            hy = cy - ((t * 40 + i * 35) % 120)
            hx = cx + ox + math.sin(t * 3 + i) * 10
            draw.ellipse([hx - 18, hy - 14, hx + 2, hy + 6], fill=(255, 94, 134))
            draw.ellipse([hx - 2, hy - 14, hx + 18, hy + 6], fill=(255, 94, 134))
            draw.polygon([(hx - 18, hy), (hx + 18, hy), (hx, hy + 24)], fill=(255, 94, 134))
    elif prop == "music_notes":
        note_cols = [(255, 94, 134), (78, 168, 222), (255, 190, 50)]
        for i in range(4):
            nx = 320 + i * 210 + math.sin(t * 2.5 + i) * 18
            ny = 270 - ((t * 32 + i * 40) % 110)
            col = note_cols[i % len(note_cols)]
            draw.ellipse([nx - 14, ny, nx + 14, ny + 22], fill=col)
            draw.line([(nx + 12, ny + 10), (nx + 12, ny - 36)], fill=col, width=7)
            draw.line([(nx + 12, ny - 36), (nx + 32, ny - 26)], fill=col, width=7)
    else:
        # Floating cheerful sparkles/stars
        for i in range(6):
            sx = 260 + i * 150 + math.sin(t * 2.2 + i) * 14
            sy = 240 + math.cos(t * 2.6 + i * 1.1) * 26
            r = 10 + (i % 3) * 4
            draw.ellipse([sx - r, sy - r, sx + r, sy + r], fill=(255, 240, 120))


def _draw_highlight_badge(draw: ImageDraw.ImageDraw, text: str, t: float) -> None:
    if not text or not text.strip():
        return
    # Elastic pop-in bounce
    pop = min(1.0, t / 0.45)
    scale = 1.0 + math.sin(pop * math.pi) * 0.14 + math.sin(t * 2.4) * 0.03
    font = _load_font(int(44 * scale), bold=True)
    label = text.strip().upper()[:32]
    bb = draw.textbbox((0, 0), label, font=font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    pad_x, pad_y = 38, 18
    x0 = (RENDER_W - tw) // 2 - pad_x
    y0 = 42
    x1 = (RENDER_W + tw) // 2 + pad_x
    y1 = y0 + th + pad_y * 2
    draw.rounded_rectangle([x0 + 5, y0 + 6, x1 + 5, y1 + 6], radius=32, fill=(45, 32, 72))
    draw.rounded_rectangle([x0, y0, x1, y1], radius=32, fill=(255, 244, 118), outline=(255, 118, 64), width=6)
    draw.text(((RENDER_W - tw) // 2, y0 + pad_y - 4), label, font=font, fill=(52, 32, 76))


def render_animated_scene_clip(
    scene: dict[str, Any],
    audio_path: Path,
    ass_path: Path,
    out_clip: Path,
    save_hero_frame: Path | None = None,
) -> float:
    """Render a true 30fps 2D animated toddler cartoon scene piped directly to FFmpeg (1080p)."""
    out_clip.parent.mkdir(parents=True, exist_ok=True)
    dur = probe_duration(audio_path) + 0.45
    total_frames = max(FPS, int(round(dur * FPS)))
    envelope = _extract_audio_envelope(audio_path, total_frames, fps=FPS)

    setting = str(scene.get("setting", "meadow"))
    characters = scene.get("characters") or ["bear", "bunny"]
    if isinstance(characters, str):
        characters = [characters]
    characters = [str(c).lower() for c in characters[:3]] or ["bear"]
    prop = str(scene.get("prop", "sparkles"))
    highlight_text = str(scene.get("highlight_text", "") or "")

    ass_escaped = _escape_ffmpeg_path(ass_path)
    vf = (
        f"scale=1920:1080:flags=lanczos,"
        f"fade=t=in:st=0:d=0.3,fade=t=out:st={max(0.2, dur - 0.3):.2f}:d=0.3,"
        f"ass='{ass_escaped}'"
    )

    cmd = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel", "error",
        "-f", "rawvideo",
        "-pix_fmt", "rgb24",
        "-s", f"{RENDER_W}x{RENDER_H}",
        "-r", str(FPS),
        "-i", "pipe:0",
        "-i", str(audio_path),
        "-t", f"{dur:.2f}",
        "-vf", vf,
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "22",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-ar", "44100",
        "-ac", "2",
        "-b:a", "128k",
        str(out_clip),
    ]

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None

    # Character horizontal layout
    if len(characters) == 1:
        positions = [(RENDER_W * 0.50, 485, 1.15)]
    elif len(characters) == 2:
        positions = [(RENDER_W * 0.32, 495, 1.05), (RENDER_W * 0.68, 495, 1.05)]
    else:
        positions = [
            (RENDER_W * 0.24, 505, 0.92),
            (RENDER_W * 0.50, 485, 1.0),
            (RENDER_W * 0.76, 505, 0.92),
        ]

    hero_frame_idx = total_frames // 2

    try:
        for f in range(total_frames):
            t = f / FPS
            mouth = envelope[f] if f < len(envelope) else 0.0
            img = Image.new("RGB", (RENDER_W, RENDER_H), (135, 206, 250))
            draw = ImageDraw.Draw(img)

            _draw_background(draw, setting, t)
            _draw_prop(draw, prop, t)

            for idx, (sp, (cx, by, sc)) in enumerate(zip(characters, positions)):
                # Primary speaker (index 0) lip-syncs fully; friends chime in lightly
                char_mouth = mouth if idx == 0 else (mouth * 0.45 if f % 90 > 55 else 0.0)
                _draw_character(draw, sp, cx, by, t, mouth_open=char_mouth, phase=idx * 1.3, scale=sc)

            if save_hero_frame and f == hero_frame_idx:
                save_hero_frame.parent.mkdir(parents=True, exist_ok=True)
                img.resize((1920, 1080), Image.Resampling.LANCZOS).save(save_hero_frame, format="JPEG", quality=92)

            if highlight_text:
                _draw_highlight_badge(draw, highlight_text, t)

            proc.stdin.write(img.tobytes())
    finally:
        proc.stdin.close()
        stderr_bytes = proc.stderr.read() if proc.stderr else b""
        ret = proc.wait()

    if ret != 0:
        raise RuntimeError(f"FFmpeg 2D cartoon render failed: {stderr_bytes.decode('utf-8', 'ignore')[:500]}")

    return probe_duration(out_clip)
