"""APScheduler-based backup scheduling."""

import asyncio
from datetime import datetime
from typing import Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from .database import db
from .models import BackupJob, JobType, Schedule, ScheduleFrequency

# Global scheduler instance
scheduler: Optional[AsyncIOScheduler] = None


async def run_scheduled_backup(schedule_id: int) -> None:
    """Run a scheduled backup job."""
    from .routers.backups import run_machine_backup, run_disk_mirror

    schedule = await db.get_schedule(schedule_id)
    if not schedule or not schedule.is_active:
        return

    # Create job record
    job = BackupJob(
        job_type=schedule.job_type,
        source_machine_id=schedule.source_machine_id,
        source_disk_id=schedule.source_disk_id,
        target_disk_id=schedule.target_disk_id,
    )
    job = await db.create_job(job)

    # Update schedule last run time
    schedule.last_run_at = datetime.now()
    await db.update_schedule(schedule)

    # Run the appropriate backup
    if schedule.job_type == JobType.BACKUP and schedule.source_machine_id:
        await run_machine_backup(job)
    elif schedule.job_type == JobType.MIRROR and schedule.source_disk_id:
        await run_disk_mirror(job)


def get_cron_trigger(schedule: Schedule) -> CronTrigger:
    """Convert schedule to APScheduler CronTrigger."""
    if schedule.frequency == ScheduleFrequency.HOURLY:
        return CronTrigger(minute=schedule.minute)
    elif schedule.frequency == ScheduleFrequency.DAILY:
        return CronTrigger(hour=schedule.hour, minute=schedule.minute)
    elif schedule.frequency == ScheduleFrequency.WEEKLY:
        return CronTrigger(
            day_of_week=schedule.day_of_week or 0,
            hour=schedule.hour,
            minute=schedule.minute,
        )
    elif schedule.frequency == ScheduleFrequency.MONTHLY:
        return CronTrigger(
            day=schedule.day_of_month or 1,
            hour=schedule.hour,
            minute=schedule.minute,
        )
    else:
        raise ValueError(f"Unknown frequency: {schedule.frequency}")


async def load_schedules() -> None:
    """Load all active schedules into the scheduler."""
    global scheduler
    if not scheduler:
        return

    schedules = await db.get_active_schedules()
    for schedule in schedules:
        job_id = f"schedule_{schedule.id}"
        trigger = get_cron_trigger(schedule)

        # Remove existing job if any
        if scheduler.get_job(job_id):
            scheduler.remove_job(job_id)

        # Add new job
        scheduler.add_job(
            run_scheduled_backup,
            trigger=trigger,
            args=[schedule.id],
            id=job_id,
            name=schedule.name,
            replace_existing=True,
        )


async def start_scheduler() -> None:
    """Start the backup scheduler."""
    global scheduler
    scheduler = AsyncIOScheduler()
    scheduler.start()
    await load_schedules()


async def stop_scheduler() -> None:
    """Stop the backup scheduler."""
    global scheduler
    if scheduler:
        scheduler.shutdown(wait=False)
        scheduler = None


async def reload_schedules() -> None:
    """Reload schedules (call after schedule changes)."""
    await load_schedules()
