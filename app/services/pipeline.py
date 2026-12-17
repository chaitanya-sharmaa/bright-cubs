from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from app import db
from app.config import OUTPUT_DIR
from app.services.cartoon_animator import render_animated_scene_clip
from app.services.local_pixar_image_generator import render_local_pixar_multishot_clip
from app.services.local_video_generator import render_local_gpu_scene_clip
from app.services.omni_video_generator import render_omni_video_scene_clip
from app.services.image_generator import (
    create_title_card,
    create_youtube_thumbnail,
    generate_scene_image,
)
from app.services.music_generator import get_or_generate_bgm
from app.services.story_generator import generate_episode_script
from app.services.tts_engine import synthesize_narration
from app.services.video_assembler import (
    assemble_final_video,
    render_scene_clip,
    render_title_clip,
)
from app.services.youtube_uploader import get_youtube_status, upload_video_to_youtube

_pipeline_lock = threading.Lock()


def _fmt_timestamp(seconds: float) -> str:
    total = max(0, int(seconds))
    hrs = total // 3600
    mins = (total % 3600) // 60
    secs = total % 60
    if hrs > 0:
        return f"{hrs}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def _build_youtube_description(
    channel_name: str,
    channel_url: str,
    episode_subtitle: str,
    chapters: list[dict[str, Any]],
    segments: list[dict[str, Any]],
) -> str:
    lines = [
        f"Welcome to {channel_name}! {episode_subtitle}",
        "",
        "Enjoy today's collection of kid-friendly moral stories, fun poems, and early learning adventures designed for young learners.",
        "",
        "Chapters:",
    ]
    for ch in chapters:
        lines.append(f"{ch['timestamp']} - {ch['title']}")

    lines.append("")
    lines.append("Today's Lessons & Morals:")
    for seg in segments:
        if seg.get("moral"):
            lines.append(f"- {seg['title']}: {seg['moral']}")

    lines.extend(
        [
            "",
            f"Subscribe to {channel_name} for brand-new kids stories, rhymes, and learning videos every day: {channel_url}",
            "#BrightCubsLearning #KidsStories #MoralStories #NurseryRhymes #KidsLearning #BedtimeStories",
        ]
    )
    return "\n".join(lines)


def run_episode_pipeline(
    target_minutes: int | None = None,
    custom_theme: str = "",
    auto_upload: bool | None = None,
    privacy_status: str | None = None,
    episode_id: str | None = None,
) -> dict[str, Any]:
    """Run the full daily episode creation pipeline synchronously (safe to call in a worker thread)."""
    if not _pipeline_lock.acquire(blocking=False):
        raise RuntimeError("Another video generation job is already running.")

    settings = db.get_all_settings()
    channel_name = str(settings.get("channel_name", "Bright Cubs Learning"))
    minutes = int(target_minutes or settings.get("target_duration_minutes", 30))
    privacy = str(privacy_status or settings.get("youtube_privacy", "private"))
    do_upload = bool(settings.get("youtube_auto_upload", False)) if auto_upload is None else bool(auto_upload)

    ep_id = episode_id or datetime.now().strftime("ep_%Y%m%d_%H%M%S")
    ep_dir = OUTPUT_DIR / ep_id
    scenes_dir = ep_dir / "scenes"
    audio_dir = ep_dir / "audio"
    clips_dir = ep_dir / "clips"
    for d in (ep_dir, scenes_dir, audio_dir, clips_dir):
        d.mkdir(parents=True, exist_ok=True)

    if not db.get_episode(ep_id):
        db.create_episode(
            episode_id=ep_id,
            title=f"{channel_name} — Generating Episode...",
            target_minutes=minutes,
            privacy_status=privacy,
        )

    def log(msg: str, level: str = "info") -> None:
        db.add_job_log(ep_id, msg, level=level)

    def set_progress(pct: int, step: str) -> None:
        db.update_episode(ep_id, progress=pct, current_step=step)

    try:
        # 1. Script generation
        set_progress(5, "Writing stories, poems & learning segments")
        recent_titles = db.get_recent_story_titles(limit=120)
        script = generate_episode_script(
            settings=settings,
            recent_titles=recent_titles,
            target_minutes=minutes,
            custom_theme=custom_theme,
            log=log,
            on_progress=set_progress,
        )
        (ep_dir / "script.json").write_text(json.dumps(script, indent=2), encoding="utf-8")

        ep_title = script["episode_title"]
        segments = script["segments"]
        db.update_episode(
            ep_id,
            title=ep_title,
            tags_json=json.dumps(script.get("tags", [])),
        )
        log(f"Script ready: '{ep_title}' with {len(segments)} segments.")

        # 2. Intro card + narration
        set_progress(15, "Creating intro card & thumbnail")
        clip_paths: list[Path] = []
        chapters: list[dict[str, Any]] = []
        cursor_sec = 0.0

        intro_img = create_title_card(
            badge=channel_name,
            title=ep_title,
            subtitle=script.get("episode_subtitle", "Daily Stories, Poems & Learning"),
            accent_hex="#FF8C42",
            out_path=scenes_dir / "00_intro.jpg",
        )
        intro_audio, _, _ = synthesize_narration(
            script["intro_narration"],
            audio_dir / "00_intro.mp3",
            audio_dir / "00_intro.ass",
            settings,
        )
        intro_clip = clips_dir / "00_intro.mp4"
        intro_dur = render_title_clip(intro_img, intro_clip, audio_path=intro_audio)
        chapters.append({"timestamp": _fmt_timestamp(cursor_sec), "title": "Welcome & Intro"})
        clip_paths.append(intro_clip)
        cursor_sec += intro_dur

        # 3. Render every segment & scene
        total_scenes = sum(len(s.get("scenes", [])) for s in segments)
        done_scenes = 0
        hero_image_path: Path | None = None

        for seg_idx, seg in enumerate(segments, start=1):
            seg_type = seg.get("segment_type", "story")
            seg_title = seg.get("title", f"Story {seg_idx}")
            seg_moral = seg.get("moral", "")
            seg_color = seg.get("color_theme", "#FF8C42")
            badge_label = {
                "story": f"Story {seg_idx}",
                "poem": f"Poem & Rhyme",
                "learning": f"Fun Learning",
            }.get(seg_type, f"Chapter {seg_idx}")

            chapters.append({"timestamp": _fmt_timestamp(cursor_sec), "title": seg_title})

            # Segment title card
            card_img = create_title_card(
                badge=badge_label,
                title=seg_title,
                subtitle=seg_moral,
                accent_hex=seg_color,
                out_path=scenes_dir / f"seg{seg_idx:02d}_card.jpg",
            )
            card_clip = clips_dir / f"seg{seg_idx:02d}_card.mp4"
            card_dur = render_title_clip(card_img, card_clip, duration_sec=3.2)
            clip_paths.append(card_clip)
            cursor_sec += card_dur

            animation_mode = str(settings.get("animation_mode", "cartoon_2d"))
            for sc_idx, scene in enumerate(seg.get("scenes", []), start=1):
                done_scenes += 1
                pct = 18 + int((done_scenes / max(1, total_scenes)) * 62)
                set_progress(pct, f"Animating scene {done_scenes}/{total_scenes}: {seg_title}")

                aud_path, ass_path, _ = synthesize_narration(
                    text=scene.get("narration", seg_title),
                    out_audio=audio_dir / f"seg{seg_idx:02d}_sc{sc_idx:02d}.mp3",
                    out_ass=audio_dir / f"seg{seg_idx:02d}_sc{sc_idx:02d}.ass",
                    settings=settings,
                )
                sc_clip = clips_dir / f"seg{seg_idx:02d}_sc{sc_idx:02d}.mp4"

                if animation_mode == "local_gpu_pixar":
                    hero_out = (scenes_dir / "hero_pixar_hd.jpg") if hero_image_path is None else None
                    sc_dur = render_local_pixar_multishot_clip(
                        scene=scene,
                        audio_path=aud_path,
                        ass_path=ass_path,
                        out_clip=sc_clip,
                        scenes_dir=scenes_dir,
                        scene_index=done_scenes,
                        save_hero_frame=hero_out,
                        log=log,
                    )
                    if hero_out and hero_out.exists():
                        hero_image_path = hero_out
                elif animation_mode == "local_gpu_video":
                    hero_out = (scenes_dir / "hero_pixar_gpu.jpg") if hero_image_path is None else None
                    sc_dur = render_local_gpu_scene_clip(
                        scene=scene,
                        audio_path=aud_path,
                        ass_path=ass_path,
                        out_clip=sc_clip,
                        settings=settings,
                        scene_index=done_scenes,
                        save_hero_frame=hero_out,
                        log=log,
                    )
                    if hero_out and hero_out.exists():
                        hero_image_path = hero_out
                elif animation_mode == "gemini_omni_video":
                    hero_out = (scenes_dir / "hero_omni.jpg") if hero_image_path is None else None
                    sc_dur = render_omni_video_scene_clip(
                        scene=scene,
                        audio_path=aud_path,
                        ass_path=ass_path,
                        out_clip=sc_clip,
                        settings=settings,
                        save_hero_frame=hero_out,
                        log=log,
                    )
                    if hero_out and hero_out.exists():
                        hero_image_path = hero_out
                elif animation_mode == "cartoon_2d":
                    hero_out = (scenes_dir / "hero_cartoon.jpg") if hero_image_path is None else None
                    sc_dur = render_animated_scene_clip(
                        scene=scene,
                        audio_path=aud_path,
                        ass_path=ass_path,
                        out_clip=sc_clip,
                        save_hero_frame=hero_out,
                    )
                    if hero_out and hero_out.exists():
                        hero_image_path = hero_out
                else:
                    img_path = scenes_dir / f"seg{seg_idx:02d}_sc{sc_idx:02d}.jpg"
                    generate_scene_image(
                        prompt=scene.get("image_prompt", seg_title),
                        out_path=img_path,
                        settings=settings,
                        accent_hex=seg_color,
                        log=log,
                    )
                    if hero_image_path is None:
                        hero_image_path = img_path
                    sc_dur = render_scene_clip(
                        image_path=img_path,
                        audio_path=aud_path,
                        ass_path=ass_path,
                        out_clip=sc_clip,
                        scene_index=done_scenes,
                    )

                clip_paths.append(sc_clip)
                cursor_sec += sc_dur

            db.add_story_history(ep_id, seg_type, seg_title, seg_moral)

        # 4. Outro card
        set_progress(82, "Rendering outro & thumbnail")
        outro_img = create_title_card(
            badge="See You Tomorrow!",
            title=f"Thank You for Watching {channel_name}!",
            subtitle="Be kind, stay curious, and subscribe for daily stories!",
            accent_hex="#6BCB77",
            out_path=scenes_dir / "99_outro.jpg",
        )
        outro_audio, _, _ = synthesize_narration(
            script["outro_narration"],
            audio_dir / "99_outro.mp3",
            audio_dir / "99_outro.ass",
            settings,
        )
        outro_clip = clips_dir / "99_outro.mp4"
        outro_dur = render_title_clip(outro_img, outro_clip, audio_path=outro_audio)
        chapters.append({"timestamp": _fmt_timestamp(cursor_sec), "title": "Goodbye & Outro"})
        clip_paths.append(outro_clip)
        cursor_sec += outro_dur

        # 5. Thumbnail (prefer real rendered GPU/cartoon hero frame over Free-tier image API)
        thumb_source = hero_image_path or intro_img
        if animation_mode == "storybook_ai" and settings.get("gemini_api_key") and hero_image_path is None:
            thumb_source = scenes_dir / "thumb_raw.jpg"
            generate_scene_image(
                prompt=script.get("thumbnail_prompt", ep_title),
                out_path=thumb_source,
                settings=settings,
                accent_hex="#FF595E",
                log=log,
            )

        thumb_path = create_youtube_thumbnail(
            hero_image_path=thumb_source,
            title=ep_title,
            duration_minutes=max(1, round(cursor_sec / 60)),
            channel_name=channel_name,
            out_path=ep_dir / "thumbnail.jpg",
        )

        # 6. Final video assembly with gentle background music
        set_progress(86, "Assembling final 1080p MP4 with music")
        bgm_path = get_or_generate_bgm()
        final_video = ep_dir / "final_video.mp4"
        actual_dur = assemble_final_video(
            clip_paths=clip_paths,
            bgm_path=bgm_path,
            out_video=final_video,
            bgm_volume=float(settings.get("bgm_volume", 0.14)),
            log=log,
        )

        description = _build_youtube_description(
            channel_name=channel_name,
            channel_url=str(settings.get("channel_url", "https://www.youtube.com/@Bright-Cubs-Learning")),
            episode_subtitle=script.get("episode_subtitle", ""),
            chapters=chapters,
            segments=segments,
        )
        db.update_episode(
            ep_id,
            description=description,
            actual_duration_sec=actual_dur,
            video_path=str(final_video),
            thumbnail_path=str(thumb_path),
            chapters_json=json.dumps(chapters),
        )
        log(f"Final video ready: {final_video.name} ({actual_dur / 60:.1f} min).")

        # 7. Optional automatic YouTube upload
        if do_upload:
            yt_status = get_youtube_status()
            if yt_status["connected"]:
                set_progress(92, f"Uploading to YouTube ({privacy})")
                res = upload_video_to_youtube(
                    video_path=final_video,
                    title=ep_title,
                    description=description,
                    tags=script.get("tags", []),
                    privacy_status=privacy,
                    made_for_kids=bool(settings.get("youtube_made_for_kids", True)),
                    thumbnail_path=thumb_path,
                    log=log,
                )
                db.update_episode(
                    ep_id,
                    youtube_video_id=res["video_id"],
                    youtube_url=res["url"],
                    privacy_status=res["privacy_status"],
                    status="uploaded",
                    progress=100,
                    current_step=f"Uploaded ({res['privacy_status']})",
                )
                log(f"Uploaded to YouTube: {res['url']}")
            else:
                log("Auto-upload enabled, but YouTube is not connected yet. Saved locally.", level="warn")
                db.update_episode(
                    ep_id,
                    status="completed",
                    progress=100,
                    current_step="Ready to upload (connect YouTube)",
                )
        else:
            db.update_episode(
                ep_id,
                status="completed",
                progress=100,
                current_step="Completed — ready to review & upload",
            )

        return db.get_episode(ep_id) or {}

    except Exception as exc:
        log(f"Pipeline error: {exc}", level="error")
        db.update_episode(
            ep_id,
            status="failed",
            current_step="Failed",
            error_message=str(exc),
        )
        raise
    finally:
        _pipeline_lock.release()


def is_pipeline_running() -> bool:
    return _pipeline_lock.locked()
