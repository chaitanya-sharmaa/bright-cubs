from __future__ import annotations

import math
import re
import threading
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageDraw

from app.services.image_generator import _draw_pill_badge, _load_font
from app.services.video_assembler import _escape_ffmpeg_path, _run_ffmpeg, probe_duration

LogFn = Callable[[str], None]

PIXAR_MODEL_ID = "Lykon/dreamshaper-xl-v2-turbo"
_pipe_lock = threading.Lock()
_sdxl_pipe = None

BASE_NEGATIVE_PROMPT = (
    "crowd, bystanders, fused limbs, duplicate person, twins, clone, extra limbs, "
    "detached shoes, barefoot, blurry, muddy colors, deformed hands, extra fingers, "
    "ugly, creepy, cross-eyed, dark, 2d flat, watermark, text, letters, logo"
)

CAST_SPECS: dict[str, str] = {
    "ruby": "little girl Ruby with wavy golden-blonde hair and white cherry dress",
    "milo": "little boy Milo with curly ginger hair and orange shirt",
    "dad": "bearded father with short brown hair and navy polo",
    "mom": "mother with wavy chestnut hair and cream cardigan",
    "duck": "cute yellow duckling",
    "squirrel": "cute brown squirrel",
    "bunny": "cute white bunny",
    "bear": "cute brown bear cub",
    "fox": "cute orange fox",
    "owl": "cute brown owl",
}

SOLO_SPECS: dict[str, str] = {
    "ruby": "solo 1girl, 3yo toddler girl, wavy golden-blonde hair, yellow clip, white cherry dress",
    "milo": "solo 1boy, 3yo toddler boy, curly ginger hair, teal eyes, orange shirt",
    "dad": "solo 1man, young father, short brown hair, neat beard, navy polo",
    "mom": "solo 1woman, young mother, wavy chestnut hair, cream cardigan",
}

CHARACTER_ALIASES = {
    "leo": "milo",
    "lola": "ruby",
}


def _get_pixar_pipeline(log: LogFn | None = None):
    global _sdxl_pipe
    if _sdxl_pipe is not None:
        return _sdxl_pipe

    with _pipe_lock:
        if _sdxl_pipe is not None:
            return _sdxl_pipe

        import torch
        from diffusers import AutoPipelineForText2Image, DPMSolverMultistepScheduler

        if not torch.cuda.is_available():
            raise RuntimeError("CUDA GPU not available for local Pixar SDXL generation.")

        if log:
            gpu = torch.cuda.get_device_name(0)
            log(f"Loading crisp 3D Pixar SDXL model ({PIXAR_MODEL_ID}) on {gpu}...")

        pipe = AutoPipelineForText2Image.from_pretrained(
            PIXAR_MODEL_ID,
            torch_dtype=torch.float16,
            variant="fp16",
            use_safetensors=True,
        )
        pipe.scheduler = DPMSolverMultistepScheduler.from_config(
            pipe.scheduler.config,
            use_karras_sigmas=True,
        )
        pipe.to("cuda")
        _sdxl_pipe = pipe
        if log:
            log("Local RTX 4080 3D Pixar Cinema engine ready!")
        return _sdxl_pipe


def _detect_scene_cast(scene: dict[str, Any]) -> list[str]:
    """Identify the exact characters present in a scene from metadata, prompt, and narration."""
    ordered: list[str] = []
    for raw in scene.get("characters") or []:
        c = CHARACTER_ALIASES.get(str(raw).lower().strip(), str(raw).lower().strip())
        if c in CAST_SPECS and c not in ordered:
            ordered.append(c)

    text = f"{scene.get('image_prompt', '')} {scene.get('narration', '')}".lower()
    for name in CAST_SPECS:
        if re.search(rf"\b{re.escape(name)}\b", text) and name not in ordered:
            ordered.append(name)

    return ordered[:3]


def _build_locked_pixar_prompt(
    scene: dict[str, Any],
    angle: str,
    shot_idx: int = 0,
) -> tuple[str, str]:
    """Build a CLIP-safe (<75 tokens) character-locked prompt, alternating solo close-ups in multi-character scenes."""
    cast = _detect_scene_cast(scene)
    raw_action = " ".join(str(scene.get("image_prompt") or scene.get("narration") or "").split())

    # Strip verbose style boilerplate and generic character adjectives so locked cast traits dominate
    for noise in (
        "Theatrical Disney Pixar 3D animated movie still",
        "3D Disney Pixar animated movie still",
        "3D Pixar-style",
        "3D Pixar style",
        "ultra-detailed subsurface skin shading",
        "soft individual hair strands",
        "chubby-cheeked toddler proportions",
        "oversized glossy sparkling eyes",
        "thick expressive eyebrows",
        "rich cinematic warm sunlight",
        "shallow depth of field",
        "consistent Bright Cubs family cast",
        "warm lighting, vibrant colors",
        "cozy indoor lighting, soft pastel tones",
        "no text in image",
    ):
        raw_action = re.sub(re.escape(noise), "", raw_action, flags=re.IGNORECASE)
    raw_action = re.sub(r"\s*,\s*,+", ", ", raw_action).strip(" ,.")

    # Cycle shots: shot 0 = crisp solo lead (clean hero thumbnail), shot 1 = two-character interaction, shot 2+ = solo reaction
    active_cast = cast[:1]
    shot_focus = ""
    if len(cast) >= 2:
        cycle = shot_idx % 3
        if cycle == 0:
            active_cast = [cast[0]]
            shot_focus = "close-up cheerful shot, " if shot_idx > 0 else ""
        elif cycle == 1:
            active_cast = cast[:2]
        else:
            target_idx = 2 if (len(cast) >= 3 and shot_idx >= 3) else 1
            active_cast = [cast[target_idx]]
            shot_focus = "close-up warm reaction shot, "

    cast_desc = ""
    extra_neg: list[str] = []
    if len(active_cast) == 1:
        c = active_cast[0]
        cast_desc = f"{SOLO_SPECS.get(c, 'solo ' + CAST_SPECS[c])}, "
        if c in ("ruby", "milo"):
            extra_neg.extend(["two girls", "two boys", "two children", "adult", "sibling"])
        elif c in ("dad", "mom"):
            extra_neg.extend(["child", "toddler", "two people"])
    elif len(active_cast) >= 2:
        c1, c2 = active_cast[0], active_cast[1]
        cast_desc = f"two characters only, {CAST_SPECS[c1]} and {CAST_SPECS[c2]}, "

    if "dad" in active_cast and "mom" not in active_cast:
        extra_neg.extend(["woman", "mother", "mom", "female adult", "lady"])
    if "mom" in active_cast and "dad" not in active_cast:
        extra_neg.extend(["man", "father", "dad", "beard"])
    if "ruby" in active_cast and "milo" not in active_cast:
        extra_neg.extend(["two girls", "pink hair", "boy"])
    if "milo" in active_cast and "ruby" not in active_cast:
        extra_neg.extend(["two boys", "girl", "dress", "skirt"])

    prefix = f"3D Pixar film still, daylight, {shot_focus or angle}{cast_desc}"
    # Hard-cap total words at 34 (~52-68 CLIP tokens) so SDXL never truncates past 77 tokens
    prefix_words = prefix.split()
    max_action_words = max(6, 34 - len(prefix_words))
    action_words = raw_action.split()[:max_action_words]
    full_prompt = f"{prefix}{' '.join(action_words)}"

    neg = BASE_NEGATIVE_PROMPT
    if extra_neg:
        neg = f"{', '.join(dict.fromkeys(extra_neg))}, {neg}"
    return full_prompt, neg


def _create_vocab_flashcard_overlay(
    text: str,
    out_png: Path,
    size: tuple[int, int] = (1920, 1080),
) -> Path | None:
    """Create a transparent 1080p overlay with a bright yellow vocabulary flashcard pill."""
    clean = " ".join(str(text or "").split()).strip()
    if not clean:
        return None
    w, h = size
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    font = _load_font(34, bold=True)
    _draw_pill_badge(
        draw,
        x0=None,
        y0=42,
        text=clean.upper(),
        font=font,
        fill=(255, 206, 58, 242),
        text_fill=(36, 26, 56, 255),
        pad_x=30,
        pad_y=16,
        radius=26,
        outline=(255, 255, 255, 255),
        outline_width=5,
        align_right_x=w - 48,
    )
    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png, format="PNG")
    return out_png


def generate_local_pixar_frame(
    prompt: str,
    out_path: Path,
    seed: int | None = None,
    negative_prompt: str = BASE_NEGATIVE_PROMPT,
    log: LogFn | None = None,
) -> Path:
    """Generate a razor-sharp 1920x1080 (native 1344x768) bright daylight 3D Pixar movie still on RTX GPU."""
    import torch

    pipe = _get_pixar_pipeline(log=log)
    generator = None
    if seed is not None:
        generator = torch.Generator(device="cuda").manual_seed(seed)

    result = pipe(
        prompt=prompt,
        negative_prompt=negative_prompt,
        width=1344,
        height=768,
        num_inference_steps=10,
        guidance_scale=2.4,
        generator=generator,
    )
    img: Image.Image = result.images[0].convert("RGB").resize((1920, 1080), Image.Resampling.LANCZOS)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="JPEG", quality=94)
    return out_path


def render_local_pixar_multishot_clip(
    scene: dict[str, Any],
    audio_path: Path,
    ass_path: Path,
    out_clip: Path,
    scenes_dir: Path,
    scene_index: int = 0,
    save_hero_frame: Path | None = None,
    log: LogFn | None = None,
) -> float:
    """Render a dynamic 2.8s/shot multi-angle 3D Pixar scene with camera motion, crossfades, flashcards & subtitles."""
    out_clip.parent.mkdir(parents=True, exist_ok=True)
    dur = probe_duration(audio_path) + 0.45
    fps = 30
    fade_d = 0.25

    # Dynamic 2.5s–3.2s pacing per shot (matches sample style & UI promise)
    num_shots = max(2, min(6, round(dur / 2.8)))
    raw_sub_dur = (dur + fade_d * (num_shots - 1)) / num_shots
    frames = max(30, int(math.ceil(raw_sub_dur * fps)))
    sub_dur = frames / fps

    camera_angles = [
        "medium shot, cheerful expression, ",
        "close-up expressive reaction, smiling warmly, ",
        "wide establishing shot, sunny background, ",
        "eye-level three-quarter shot, joyful expression, ",
    ]

    sub_clips: list[Path] = []
    for i in range(num_shots):
        angle = camera_angles[(scene_index + i) % len(camera_angles)]
        locked_prompt, neg_prompt = _build_locked_pixar_prompt(scene, angle, shot_idx=i)
        shot_img = scenes_dir / f"{out_clip.stem}_shot{i + 1}.jpg"
        generate_local_pixar_frame(
            prompt=locked_prompt,
            out_path=shot_img,
            seed=4200 + scene_index * 100 + i,
            negative_prompt=neg_prompt,
            log=log if (scene_index == 1 and i == 0) else None,
        )
        if save_hero_frame and i == 0:
            save_hero_frame.parent.mkdir(parents=True, exist_ok=True)
            Image.open(shot_img).save(save_hero_frame, format="JPEG", quality=94)

        sub_mp4 = out_clip.with_name(f"{out_clip.stem}_sub{i + 1}.mp4")
        motion_mode = (scene_index + i) % 4
        if motion_mode == 0:
            z_expr = f"1.0+0.08*(on/{frames})"
            x_expr = "iw/2-(iw/zoom/2)"
            y_expr = "ih/2-(ih/zoom/2)"
        elif motion_mode == 1:
            z_expr = "1.08"
            x_expr = f"(iw-iw/zoom)*(on/{frames})"
            y_expr = "ih/2-(ih/zoom/2)"
        elif motion_mode == 2:
            z_expr = f"1.08-0.08*(on/{frames})"
            x_expr = "iw/2-(iw/zoom/2)"
            y_expr = "ih/2-(ih/zoom/2)"
        else:
            z_expr = "1.08"
            x_expr = f"(iw-iw/zoom)*(1-on/{frames})"
            y_expr = "ih/2-(ih/zoom/2)"

        vf = (
            f"scale=2112:1188:force_original_aspect_ratio=increase,crop=2112:1188,"
            f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={frames}:s=1920x1080:fps={fps},"
            f"setsar=1"
        )
        _run_ffmpeg(
            [
                "-i", str(shot_img),
                "-t", f"{sub_dur:.3f}",
                "-vf", vf,
                "-c:v", "libx264",
                "-preset", "veryfast",
                "-crf", "21",
                "-pix_fmt", "yuv420p",
                "-an",
                str(sub_mp4),
            ],
            f"pixar sub-shot {sub_mp4.name}",
        )
        sub_clips.append(sub_mp4)

    # Chain sub-clips with smooth 0.25s xfade dissolves
    ffmpeg_inputs: list[str] = []
    for p in sub_clips:
        ffmpeg_inputs.extend(["-i", str(p)])
    audio_idx = len(sub_clips)
    ffmpeg_inputs.extend(["-i", str(audio_path)])

    flashcard_png = out_clip.with_name(f"{out_clip.stem}_card.png")
    card_path = _create_vocab_flashcard_overlay(str(scene.get("highlight_text", "")), flashcard_png)
    card_idx: int | None = None
    if card_path and card_path.exists():
        card_idx = audio_idx + 1
        ffmpeg_inputs.extend(["-loop", "1", "-t", f"{dur:.3f}", "-i", str(card_path)])

    filter_parts: list[str] = []
    prev_label = "0:v"
    for idx in range(1, len(sub_clips)):
        offset = max(0.1, idx * (sub_dur - fade_d))
        out_label = f"xf{idx}"
        filter_parts.append(
            f"[{prev_label}][{idx}:v]xfade=transition=fade:duration={fade_d:.2f}:offset={offset:.3f}[{out_label}]"
        )
        prev_label = out_label

    ass_escaped = _escape_ffmpeg_path(ass_path)
    if card_idx is not None:
        card_end = max(1.2, dur - 0.4)
        filter_parts.append(
            f"[{card_idx}:v]format=rgba,fade=t=in:st=0.45:d=0.25:alpha=1,"
            f"fade=t=out:st={max(0.8, card_end - 0.25):.2f}:d=0.25:alpha=1[card]"
        )
        filter_parts.append(
            f"[{prev_label}][card]overlay=0:0:enable='between(t,0.45,{card_end:.2f})'[withcard]"
        )
        prev_label = "withcard"

    filter_parts.append(
        f"[{prev_label}]fade=t=in:st=0:d=0.3,fade=t=out:st={max(0.2, dur - 0.3):.2f}:d=0.3,"
        f"ass='{ass_escaped}'[vout]"
    )
    filter_parts.append(f"[{audio_idx}:a]apad=whole_dur={dur:.3f}[aout]")

    _run_ffmpeg(
        [
            *ffmpeg_inputs,
            "-filter_complex", ";".join(filter_parts),
            "-map", "[vout]",
            "-map", "[aout]",
            "-t", f"{dur:.3f}",
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "21",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-ar", "44100",
            "-ac", "2",
            "-b:a", "128k",
            str(out_clip),
        ],
        f"pixar multishot composite {out_clip.name}",
    )

    cleanup_files = list(sub_clips)
    if card_path:
        cleanup_files.append(card_path)
    for p in cleanup_files:
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass

    return probe_duration(out_clip)
