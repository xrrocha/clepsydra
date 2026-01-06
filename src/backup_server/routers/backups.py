"""Backup operation routes."""

import asyncio
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from ..auth import digest_auth
from ..config import settings
from ..database import db
from ..models import BackupJob, JobStatus, JobType
from ..notifications import notifications
from ..restic import Restic, ResticError
from ..rsync import Rsync, RsyncError

router = APIRouter(prefix="/backups")
templates = Jinja2Templates(directory=Path(__file__).parent.parent / "templates")

# Track running jobs
running_jobs: dict[int, asyncio.Task] = {}


class BackupRequest(BaseModel):
    """Request to start a backup."""

    source_machine_id: Optional[int] = None
    source_disk_id: Optional[int] = None
    target_disk_id: int
    job_type: JobType = JobType.BACKUP


async def run_machine_backup(job: BackupJob) -> None:
    """Run a backup from a machine to a disk."""
    machine = await db.get_machine(job.source_machine_id)
    disk = await db.get_disk(job.target_disk_id)

    if not machine or not disk:
        job.status = JobStatus.FAILED
        job.error_message = "Machine or disk not found"
        job.completed_at = datetime.now()
        await db.update_job(job)
        return

    if not disk.mount_point or not disk.restic_repo_path:
        job.status = JobStatus.FAILED
        job.error_message = "Disk not configured for restic"
        job.completed_at = datetime.now()
        await db.update_job(job)
        return

    # Mark as running
    job.status = JobStatus.RUNNING
    job.started_at = datetime.now()
    await db.update_job(job)

    # Initialize restic
    repo_path = Path(disk.mount_point) / disk.restic_repo_path
    restic = Restic(repo=str(repo_path))

    # Create log file
    settings.log_dir.mkdir(parents=True, exist_ok=True)
    log_path = settings.log_dir / f"job_{job.id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
    job.log_path = str(log_path)
    await db.update_job(job)

    try:
        with open(log_path, "w") as log_file:
            # Run backup
            async for line in restic.backup_remote(
                ssh_host=machine.ip_address or machine.hostname,
                paths=machine.backup_paths,
                ssh_user=machine.ssh_user,
                ssh_port=machine.ssh_port,
                host=machine.hostname,
                exclude=machine.exclude_patterns,
            ):
                log_file.write(line + "\n")
                log_file.flush()

        # Success
        job.status = JobStatus.COMPLETED
        job.completed_at = datetime.now()
        await db.update_job(job)

        # Send notification
        duration = int((job.completed_at - job.started_at).total_seconds())
        await notifications.notify_job_completed(
            job_type=job.job_type.value,
            source=machine.hostname,
            target=disk.name,
            duration_seconds=duration,
            bytes_transferred=job.bytes_transferred,
        )

    except (ResticError, Exception) as e:
        job.status = JobStatus.FAILED
        job.error_message = str(e)
        job.completed_at = datetime.now()
        await db.update_job(job)

        # Send failure notification
        await notifications.notify_job_failed(
            job_type=job.job_type.value,
            source=machine.hostname,
            target=disk.name,
            error=str(e),
        )


async def run_disk_mirror(job: BackupJob) -> None:
    """Mirror one disk to another using rsync or restic copy."""
    source_disk = await db.get_disk(job.source_disk_id)
    target_disk = await db.get_disk(job.target_disk_id)

    if not source_disk or not target_disk:
        job.status = JobStatus.FAILED
        job.error_message = "Source or target disk not found"
        job.completed_at = datetime.now()
        await db.update_job(job)
        return

    if not source_disk.mount_point or not target_disk.mount_point:
        job.status = JobStatus.FAILED
        job.error_message = "Disks not mounted"
        job.completed_at = datetime.now()
        await db.update_job(job)
        return

    # Mark as running
    job.status = JobStatus.RUNNING
    job.started_at = datetime.now()
    await db.update_job(job)

    # Create log file
    settings.log_dir.mkdir(parents=True, exist_ok=True)
    log_path = settings.log_dir / f"job_{job.id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
    job.log_path = str(log_path)
    await db.update_job(job)

    rsync = Rsync()

    try:
        with open(log_path, "w") as log_file:
            async for line in rsync.sync_local(
                source=Path(source_disk.mount_point),
                dest=Path(target_disk.mount_point),
                delete=True,
                filesystem=target_disk.filesystem,
            ):
                log_file.write(line + "\n")
                log_file.flush()

        # Success
        job.status = JobStatus.COMPLETED
        job.completed_at = datetime.now()
        await db.update_job(job)

        duration = int((job.completed_at - job.started_at).total_seconds())
        await notifications.notify_job_completed(
            job_type="mirror",
            source=source_disk.name,
            target=target_disk.name,
            duration_seconds=duration,
        )

    except (RsyncError, Exception) as e:
        job.status = JobStatus.FAILED
        job.error_message = str(e)
        job.completed_at = datetime.now()
        await db.update_job(job)

        await notifications.notify_job_failed(
            job_type="mirror",
            source=source_disk.name,
            target=target_disk.name,
            error=str(e),
        )


@router.post("/start")
async def start_backup(
    req: BackupRequest,
    username: str = Depends(digest_auth.verify),
):
    """Start a new backup job."""
    # Create job record
    job = BackupJob(
        job_type=req.job_type,
        source_machine_id=req.source_machine_id,
        source_disk_id=req.source_disk_id,
        target_disk_id=req.target_disk_id,
    )
    job = await db.create_job(job)

    # Start the appropriate backup task
    if req.job_type == JobType.BACKUP and req.source_machine_id:
        task = asyncio.create_task(run_machine_backup(job))
    elif req.job_type == JobType.MIRROR and req.source_disk_id:
        task = asyncio.create_task(run_disk_mirror(job))
    else:
        raise HTTPException(status_code=400, detail="Invalid job configuration")

    running_jobs[job.id] = task

    return {"job_id": job.id, "status": "started"}


@router.get("/job/{job_id}")
async def get_job(
    job_id: int,
    username: str = Depends(digest_auth.verify),
):
    """Get job status."""
    job = await db.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@router.get("/job/{job_id}/log")
async def get_job_log(
    job_id: int,
    username: str = Depends(digest_auth.verify),
):
    """Get job log contents."""
    job = await db.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if not job.log_path:
        return {"log": ""}

    try:
        with open(job.log_path) as f:
            return {"log": f.read()}
    except FileNotFoundError:
        return {"log": "Log file not found"}


@router.get("/job/{job_id}/stream")
async def stream_job_log(
    job_id: int,
    username: str = Depends(digest_auth.verify),
):
    """Stream job log as Server-Sent Events."""
    job = await db.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    async def generate():
        last_pos = 0
        while True:
            # Refresh job status
            job_current = await db.get_job(job_id)
            if not job_current or not job_current.log_path:
                await asyncio.sleep(1)
                continue

            try:
                with open(job_current.log_path) as f:
                    f.seek(last_pos)
                    new_content = f.read()
                    if new_content:
                        last_pos = f.tell()
                        yield f"data: {new_content}\n\n"
            except FileNotFoundError:
                pass

            # Check if job is done
            if job_current.status in (JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED):
                yield f"event: done\ndata: {job_current.status.value}\n\n"
                break

            await asyncio.sleep(1)

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
    )


@router.post("/job/{job_id}/cancel")
async def cancel_job(
    job_id: int,
    username: str = Depends(digest_auth.verify),
):
    """Cancel a running job."""
    job = await db.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    if job.status != JobStatus.RUNNING:
        raise HTTPException(status_code=400, detail="Job is not running")

    # Cancel the task
    if job_id in running_jobs:
        running_jobs[job_id].cancel()
        del running_jobs[job_id]

    job.status = JobStatus.CANCELLED
    job.completed_at = datetime.now()
    await db.update_job(job)

    return {"status": "cancelled"}


@router.get("/trigger", response_class=HTMLResponse)
async def backup_trigger_form(
    request: Request,
    username: str = Depends(digest_auth.verify),
):
    """Render backup trigger form."""
    machines = await db.get_all_machines()
    disks = await db.get_all_disks()

    return templates.TemplateResponse(
        "backup_form.html",
        {
            "request": request,
            "machines": machines,
            "disks": disks,
        },
    )
