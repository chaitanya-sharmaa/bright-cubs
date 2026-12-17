from __future__ import annotations

import json
import threading
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import db
from app.config import AVAILABLE_VOICES, OUTPUT_DIR, resolve_client_secrets_path
from app.scheduler import get_next_run_iso, refresh_schedule, start_scheduler, stop_scheduler
from app.services.pipeline import is_pipeline_running, run_episode_pipeline
from app.services.youtube_uploader import (
    authenticate_youtube,
    disconnect_youtube,
    get_youtube_status,
    update_video_privacy,
    upload_video_to_youtube,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init_db()
    start_scheduler()
    yield
    stop_scheduler()


app = FastAPI(title="Bright Cubs Learning Studio", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.mount("/media", StaticFiles(directory=str(OUTPUT_DIR)), name="media")


class GenerateRequest(BaseModel):
    target_minutes: int | None = None
    custom_theme: str = ""
    auto_upload: bool | None = None
    privacy_status: str | None = None


class UploadRequest(BaseModel):
    privacy_status: str = "private"


class PrivacyRequest(BaseModel):
    privacy_status: str


class SecretsUploadRequest(BaseModel):
    json_content: str


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/status")
def api_status() -> dict[str, Any]:
    settings = db.get_all_settings()
    return {
        "pipeline_running": is_pipeline_running(),
        "next_daily_run": get_next_run_iso(),
        "youtube": get_youtube_status(),
        "voices": AVAILABLE_VOICES,
        "settings": settings,
        "recent_stories_count": len(db.get_recent_story_titles(limit=500)),
    }


@app.post("/api/settings")
def api_save_settings(payload: dict[str, Any]) -> dict[str, Any]:
    updated = db.save_settings(payload)
    refresh_schedule()
    return {
        "settings": updated,
        "next_daily_run": get_next_run_iso(),
    }


@app.get("/api/episodes")
def api_list_episodes() -> list[dict[str, Any]]:
    episodes = db.list_episodes(limit=30)
    for ep in episodes:
        ep["video_url_local"] = (
            f"/media/{ep['id']}/final_video.mp4"
            if ep.get("video_path") and Path(ep["video_path"]).exists()
            else None
        )
        ep["thumbnail_url_local"] = (
            f"/media/{ep['id']}/thumbnail.jpg"
            if ep.get("thumbnail_path") and Path(ep["thumbnail_path"]).exists()
            else None
        )
    return episodes


@app.get("/api/episodes/{episode_id}/logs")
def api_episode_logs(episode_id: str) -> list[dict[str, Any]]:
    return db.get_job_logs(episode_id, limit=120)


@app.post("/api/episodes/generate")
def api_generate_episode(req: GenerateRequest) -> dict[str, Any]:
    if is_pipeline_running():
        raise HTTPException(status_code=409, detail="An episode is already being generated.")

    settings = db.get_all_settings()
    minutes = int(req.target_minutes or settings.get("target_duration_minutes", 30))
    privacy = str(req.privacy_status or settings.get("youtube_privacy", "private"))
    ep_id = datetime.now().strftime("ep_%Y%m%d_%H%M%S")
    ep = db.create_episode(
        episode_id=ep_id,
        title=f"{settings.get('channel_name', 'Bright Cubs Learning')} — Generating...",
        target_minutes=minutes,
        privacy_status=privacy,
    )

    def _worker() -> None:
        try:
            run_episode_pipeline(
                target_minutes=minutes,
                custom_theme=req.custom_theme.strip(),
                auto_upload=req.auto_upload,
                privacy_status=privacy,
                episode_id=ep_id,
            )
        except Exception:
            pass

    threading.Thread(target=_worker, daemon=True).start()
    return ep


@app.post("/api/episodes/{episode_id}/upload")
def api_upload_episode(episode_id: str, req: UploadRequest) -> dict[str, Any]:
    ep = db.get_episode(episode_id)
    if not ep:
        raise HTTPException(status_code=404, detail="Episode not found.")
    if not ep.get("video_path") or not Path(ep["video_path"]).exists():
        raise HTTPException(status_code=400, detail="Video file not found on disk.")

    settings = db.get_all_settings()
    try:
        db.add_job_log(episode_id, f"Manual upload started ({req.privacy_status})...")
        res = upload_video_to_youtube(
            video_path=Path(ep["video_path"]),
            title=ep["title"],
            description=ep.get("description", ""),
            tags=ep.get("tags", []),
            privacy_status=req.privacy_status,
            made_for_kids=bool(settings.get("youtube_made_for_kids", True)),
            thumbnail_path=Path(ep["thumbnail_path"]) if ep.get("thumbnail_path") else None,
            log=lambda m: db.add_job_log(episode_id, m),
        )
        db.update_episode(
            episode_id,
            youtube_video_id=res["video_id"],
            youtube_url=res["url"],
            privacy_status=res["privacy_status"],
            status="uploaded",
            current_step=f"Uploaded ({res['privacy_status']})",
        )
        return db.get_episode(episode_id) or res
    except Exception as exc:
        db.add_job_log(episode_id, f"Upload failed: {exc}", level="error")
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/episodes/{episode_id}/privacy")
def api_update_privacy(episode_id: str, req: PrivacyRequest) -> dict[str, Any]:
    ep = db.get_episode(episode_id)
    if not ep or not ep.get("youtube_video_id"):
        raise HTTPException(status_code=404, detail="Uploaded YouTube video not found.")
    try:
        res = update_video_privacy(ep["youtube_video_id"], req.privacy_status)
        db.update_episode(
            episode_id,
            privacy_status=res["privacy_status"],
            current_step=f"Uploaded ({res['privacy_status']})",
        )
        return db.get_episode(episode_id) or res
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/youtube/secrets")
def api_save_youtube_secrets(req: SecretsUploadRequest) -> dict[str, Any]:
    try:
        parsed = json.loads(req.json_content)
        if "installed" not in parsed and "web" not in parsed:
            raise ValueError("JSON does not look like a Google OAuth client_secrets.json file.")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid JSON: {exc}") from exc

    secrets_path = resolve_client_secrets_path()
    secrets_path.parent.mkdir(parents=True, exist_ok=True)
    secrets_path.write_text(json.dumps(parsed, indent=2), encoding="utf-8")
    return get_youtube_status()


@app.post("/api/youtube/connect")
def api_connect_youtube() -> dict[str, Any]:
    try:
        return authenticate_youtube()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/youtube/disconnect")
def api_disconnect_youtube() -> dict[str, Any]:
    disconnect_youtube()
    return get_youtube_status()
