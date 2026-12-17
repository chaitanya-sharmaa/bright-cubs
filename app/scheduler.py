from __future__ import annotations

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from app import db
from app.services.pipeline import is_pipeline_running, run_episode_pipeline

_scheduler: BackgroundScheduler | None = None
JOB_ID = "daily_kids_video_job"


def _daily_job() -> None:
    if is_pipeline_running():
        return
    settings = db.get_all_settings()
    try:
        run_episode_pipeline(
            target_minutes=int(settings.get("target_duration_minutes", 30)),
            auto_upload=bool(settings.get("youtube_auto_upload", False)),
            privacy_status=str(settings.get("youtube_privacy", "private")),
        )
    except Exception:
        # Errors are already logged to SQLite by run_episode_pipeline
        pass


def start_scheduler() -> None:
    global _scheduler
    if _scheduler is None:
        _scheduler = BackgroundScheduler()
        _scheduler.start()
    refresh_schedule()


def refresh_schedule() -> None:
    global _scheduler
    if _scheduler is None:
        return
    if _scheduler.get_job(JOB_ID):
        _scheduler.remove_job(JOB_ID)

    settings = db.get_all_settings()
    if not settings.get("daily_schedule_enabled", True):
        return

    hour = int(settings.get("daily_schedule_hour", 8)) % 24
    minute = int(settings.get("daily_schedule_minute", 0)) % 60
    _scheduler.add_job(
        _daily_job,
        trigger=CronTrigger(hour=hour, minute=minute),
        id=JOB_ID,
        replace_existing=True,
    )


def get_next_run_iso() -> str | None:
    if _scheduler is None:
        return None
    job = _scheduler.get_job(JOB_ID)
    if not job or not job.next_run_time:
        return None
    return job.next_run_time.isoformat()


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
