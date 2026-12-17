from __future__ import annotations

import argparse
import sys

import uvicorn

from app import db
from app.config import env_settings
from app.services.pipeline import run_episode_pipeline


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Bright Cubs Learning — Automated Daily Kids Video Studio"
    )
    parser.add_argument(
        "--generate-now",
        action="store_true",
        help="Run a daily episode immediately (headless, ideal for Windows Task Scheduler).",
    )
    parser.add_argument(
        "--test-short",
        action="store_true",
        help="Generate a quick 1-minute preview episode to verify the full pipeline.",
    )
    parser.add_argument(
        "--minutes",
        type=int,
        default=None,
        help="Override target episode duration in minutes.",
    )
    parser.add_argument(
        "--theme",
        type=str,
        default="",
        help="Optional theme for today's episode (e.g. 'Kindness & Woodland Friends').",
    )
    parser.add_argument(
        "--upload",
        action="store_true",
        help="Force YouTube upload after generation completes.",
    )
    parser.add_argument("--host", type=str, default=env_settings.host)
    parser.add_argument("--port", type=int, default=env_settings.port)
    args = parser.parse_args()

    db.init_db()

    if args.generate_now or args.test_short:
        minutes = 1 if args.test_short else args.minutes
        ep = run_episode_pipeline(
            target_minutes=minutes,
            custom_theme=args.theme,
            auto_upload=True if args.upload else None,
        )
        print(f"Episode complete: {ep.get('id')} | {ep.get('title')}")
        print(f"Video: {ep.get('video_path')}")
        if ep.get("youtube_url"):
            print(f"YouTube: {ep.get('youtube_url')} ({ep.get('privacy_status')})")
        sys.exit(0)

    print(f"Starting Bright Cubs Learning Studio at http://{args.host}:{args.port}")
    uvicorn.run("app.main:app", host=args.host, port=args.port, reload=False)


if __name__ == "__main__":
    main()
