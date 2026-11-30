"""Расписание (МСК): API — ежечасно 08:05–20:05, БД — 07:40, опрос папок — раз в N минут, чистка — ночью.

APScheduler работает внутри процесса приложения; одновременно идёт одно обновление (advisory lock).
Расписание берётся из параметра `schedule` таблицы `setting`.
"""

from __future__ import annotations

import logging
from typing import Any

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from app.config import get_settings
from app.connectors.registry import SOURCES
from app.db.session import get_engine
from app.db.store import read_settings
from app.pipeline.config import source_config
from app.pipeline.refresh import (
    RefreshBusyError,
    RefreshOptions,
    changed_file_sources,
    cleanup_snapshots,
    moscow_now,
    refresh,
)
from app.settings_schema import defaults

log = logging.getLogger("ecom.jobs")


def _values() -> dict[str, Any]:
    with get_engine().connect() as conn:
        return defaults() | read_settings(conn)


def _run(sources: list[str] | None, trigger: str = "schedule") -> None:
    values = _values()
    try:
        sid = refresh(
            get_engine(), source_config(get_settings(), values), RefreshOptions(trigger=trigger, sources=sources)
        )
        log.info("refresh done", extra={"snapshot_id": sid, "sources": sources})
    except RefreshBusyError:
        log.info("refresh skipped: busy", extra={"sources": sources})


def job_api() -> None:
    _run([s.code for s in SOURCES if s.group == "api"])


def job_db() -> None:
    cfg = source_config(get_settings(), _values())
    _run([s.code for s in cfg.enabled() if s.group == "db" or s.code in cfg.db_variants])


def job_files() -> None:
    cfg = source_config(get_settings(), _values())
    changed = changed_file_sources(get_engine(), cfg)
    if changed:
        _run(changed, trigger="file")


def job_cleanup() -> None:
    r = _values()["retention"]
    with get_engine().begin() as conn:
        n = cleanup_snapshots(conn, moscow_now(), int(r["keep_days"]), bool(r["keep_daily"]))
    log.info("cleanup done", extra={"deleted": n})


def start_scheduler() -> BackgroundScheduler:
    tz = get_settings().app_tz
    sch = _values()["schedule"]
    s = BackgroundScheduler(timezone=tz, job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 600})
    s.add_job(job_api, CronTrigger.from_crontab(sch["api"], timezone=tz), id="api")
    s.add_job(job_db, CronTrigger.from_crontab(sch["db"], timezone=tz), id="db")
    s.add_job(job_files, IntervalTrigger(minutes=int(sch["file_poll_minutes"])), id="files")
    s.add_job(job_cleanup, CronTrigger.from_crontab(sch["cleanup"], timezone=tz), id="cleanup")
    s.start()
    return s
