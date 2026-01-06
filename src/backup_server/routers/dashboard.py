"""Dashboard routes for the web UI."""

import os
import shutil
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from ..auth import digest_auth
from ..config import settings
from ..database import db
from ..models import DiskStatus

router = APIRouter()
templates = Jinja2Templates(directory=Path(__file__).parent.parent / "templates")


def get_disk_status(mount_point: Optional[str]) -> tuple[DiskStatus, Optional[dict]]:
    """Check if a disk is mounted and get its space info."""
    if not mount_point:
        return DiskStatus.UNKNOWN, None

    if not os.path.ismount(mount_point):
        return DiskStatus.UNMOUNTED, None

    try:
        usage = shutil.disk_usage(mount_point)
        return DiskStatus.MOUNTED, {
            "total": usage.total,
            "used": usage.used,
            "free": usage.free,
            "percent_used": (usage.used / usage.total) * 100,
        }
    except OSError:
        return DiskStatus.UNKNOWN, None


def format_bytes(num_bytes: Optional[int]) -> str:
    """Format bytes as human-readable string."""
    if num_bytes is None:
        return "N/A"
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if abs(num_bytes) < 1024.0:
            return f"{num_bytes:.1f} {unit}"
        num_bytes /= 1024.0
    return f"{num_bytes:.1f} PB"


def format_duration(seconds: Optional[int]) -> str:
    """Format seconds as human-readable duration."""
    if seconds is None:
        return "N/A"
    if seconds < 60:
        return f"{seconds}s"
    elif seconds < 3600:
        return f"{seconds // 60}m {seconds % 60}s"
    else:
        hours = seconds // 3600
        minutes = (seconds % 3600) // 60
        return f"{hours}h {minutes}m"


def format_ago(dt: Optional[datetime]) -> str:
    """Format datetime as 'X ago' string."""
    if dt is None:
        return "Never"
    delta = datetime.now() - dt
    seconds = int(delta.total_seconds())
    if seconds < 60:
        return "Just now"
    elif seconds < 3600:
        return f"{seconds // 60}m ago"
    elif seconds < 86400:
        return f"{seconds // 3600}h ago"
    else:
        return f"{seconds // 86400}d ago"


@router.get("/", response_class=HTMLResponse)
async def dashboard(request: Request, username: str = Depends(digest_auth.verify)):
    """Main dashboard page."""
    # Get all data
    disks = await db.get_all_disks()
    machines = await db.get_all_machines()
    recent_jobs = await db.get_recent_jobs(limit=10)
    running_jobs = await db.get_running_jobs()
    schedules = await db.get_active_schedules()

    # Enrich disk data with status
    disk_data = []
    for disk in disks:
        status, space = get_disk_status(disk.mount_point)
        disk_data.append({
            "disk": disk,
            "status": status,
            "space": space,
        })

    # Get last backup time for each machine
    machine_data = []
    for machine in machines:
        # Find most recent completed job for this machine
        last_job = None
        for job in recent_jobs:
            if job.source_machine_id == machine.id and job.completed_at:
                last_job = job
                break
        machine_data.append({
            "machine": machine,
            "last_backup": last_job.completed_at if last_job else None,
        })

    return templates.TemplateResponse(
        "dashboard.html",
        {
            "request": request,
            "username": username,
            "disks": disk_data,
            "machines": machine_data,
            "recent_jobs": recent_jobs,
            "running_jobs": running_jobs,
            "schedules": schedules,
            "format_bytes": format_bytes,
            "format_ago": format_ago,
            "format_duration": format_duration,
            "now": datetime.now(),
        },
    )


@router.get("/disks", response_class=HTMLResponse)
async def disks_fragment(request: Request, username: str = Depends(digest_auth.verify)):
    """HTMX fragment: disk status cards."""
    disks = await db.get_all_disks()
    disk_data = []
    for disk in disks:
        status, space = get_disk_status(disk.mount_point)
        disk_data.append({
            "disk": disk,
            "status": status,
            "space": space,
        })

    return templates.TemplateResponse(
        "fragments/disks.html",
        {
            "request": request,
            "disks": disk_data,
            "format_bytes": format_bytes,
        },
    )


@router.get("/jobs/recent", response_class=HTMLResponse)
async def jobs_fragment(request: Request, username: str = Depends(digest_auth.verify)):
    """HTMX fragment: recent jobs list."""
    recent_jobs = await db.get_recent_jobs(limit=10)
    machines = {m.id: m for m in await db.get_all_machines()}
    disks = {d.id: d for d in await db.get_all_disks()}

    return templates.TemplateResponse(
        "fragments/jobs.html",
        {
            "request": request,
            "jobs": recent_jobs,
            "machines": machines,
            "disks": disks,
            "format_bytes": format_bytes,
            "format_ago": format_ago,
            "format_duration": format_duration,
        },
    )
