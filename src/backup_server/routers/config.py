"""Configuration routes for machines, disks, and schedules."""

from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from ..auth import digest_auth
from ..database import db
from ..models import (
    Disk,
    DiskFilesystem,
    DiskRole,
    Machine,
    MachineOS,
    Schedule,
    ScheduleFrequency,
    JobType,
)

router = APIRouter(prefix="/config")
templates = Jinja2Templates(directory=Path(__file__).parent.parent / "templates")


# -------------------------------------------------------------------------
# Machines
# -------------------------------------------------------------------------


class MachineForm(BaseModel):
    """Form data for creating/updating a machine."""

    hostname: str
    display_name: Optional[str] = None
    os: MachineOS
    ip_address: Optional[str] = None
    ssh_user: str = "ricardo"
    ssh_port: int = 22
    ssh_key_path: Optional[str] = None
    backup_paths: str = ""  # Newline-separated
    exclude_patterns: str = ""  # Newline-separated
    is_active: bool = True
    notes: Optional[str] = None


@router.get("/machines", response_class=HTMLResponse)
async def list_machines(
    request: Request,
    username: str = Depends(digest_auth.verify),
):
    """List all machines."""
    machines = await db.get_all_machines()
    return templates.TemplateResponse(
        "config/machines.html",
        {"request": request, "machines": machines},
    )


@router.get("/machines/new", response_class=HTMLResponse)
async def new_machine_form(
    request: Request,
    username: str = Depends(digest_auth.verify),
):
    """Form to create a new machine."""
    return templates.TemplateResponse(
        "config/machine_form.html",
        {
            "request": request,
            "machine": None,
            "os_options": list(MachineOS),
        },
    )


@router.post("/machines/new")
async def create_machine(
    request: Request,
    hostname: str = Form(...),
    display_name: str = Form(None),
    os: str = Form(...),
    ip_address: str = Form(None),
    ssh_user: str = Form("ricardo"),
    ssh_port: int = Form(22),
    ssh_key_path: str = Form(None),
    backup_paths: str = Form(""),
    exclude_patterns: str = Form(""),
    is_active: bool = Form(True),
    notes: str = Form(None),
    username: str = Depends(digest_auth.verify),
):
    """Create a new machine."""
    machine = Machine(
        hostname=hostname,
        display_name=display_name or None,
        os=MachineOS(os),
        ip_address=ip_address or None,
        ssh_user=ssh_user,
        ssh_port=ssh_port,
        ssh_key_path=ssh_key_path or None,
        backup_paths=[p.strip() for p in backup_paths.split("\n") if p.strip()],
        exclude_patterns=[p.strip() for p in exclude_patterns.split("\n") if p.strip()],
        is_active=is_active,
        notes=notes or None,
    )
    await db.create_machine(machine)
    return RedirectResponse(url="/config/machines", status_code=303)


@router.get("/machines/{machine_id}", response_class=HTMLResponse)
async def edit_machine_form(
    request: Request,
    machine_id: int,
    username: str = Depends(digest_auth.verify),
):
    """Form to edit a machine."""
    machine = await db.get_machine(machine_id)
    if not machine:
        raise HTTPException(status_code=404, detail="Machine not found")

    return templates.TemplateResponse(
        "config/machine_form.html",
        {
            "request": request,
            "machine": machine,
            "os_options": list(MachineOS),
        },
    )


@router.post("/machines/{machine_id}")
async def update_machine(
    request: Request,
    machine_id: int,
    hostname: str = Form(...),
    display_name: str = Form(None),
    os: str = Form(...),
    ip_address: str = Form(None),
    ssh_user: str = Form("ricardo"),
    ssh_port: int = Form(22),
    ssh_key_path: str = Form(None),
    backup_paths: str = Form(""),
    exclude_patterns: str = Form(""),
    is_active: bool = Form(False),
    notes: str = Form(None),
    username: str = Depends(digest_auth.verify),
):
    """Update a machine."""
    machine = await db.get_machine(machine_id)
    if not machine:
        raise HTTPException(status_code=404, detail="Machine not found")

    machine.hostname = hostname
    machine.display_name = display_name or None
    machine.os = MachineOS(os)
    machine.ip_address = ip_address or None
    machine.ssh_user = ssh_user
    machine.ssh_port = ssh_port
    machine.ssh_key_path = ssh_key_path or None
    machine.backup_paths = [p.strip() for p in backup_paths.split("\n") if p.strip()]
    machine.exclude_patterns = [p.strip() for p in exclude_patterns.split("\n") if p.strip()]
    machine.is_active = is_active
    machine.notes = notes or None

    await db.update_machine(machine)
    return RedirectResponse(url="/config/machines", status_code=303)


@router.post("/machines/{machine_id}/delete")
async def delete_machine(
    machine_id: int,
    username: str = Depends(digest_auth.verify),
):
    """Delete a machine."""
    await db.delete_machine(machine_id)
    return RedirectResponse(url="/config/machines", status_code=303)


# -------------------------------------------------------------------------
# Disks
# -------------------------------------------------------------------------


@router.get("/disks", response_class=HTMLResponse)
async def list_disks(
    request: Request,
    username: str = Depends(digest_auth.verify),
):
    """List all disks."""
    disks = await db.get_all_disks()
    return templates.TemplateResponse(
        "config/disks.html",
        {"request": request, "disks": disks},
    )


@router.get("/disks/new", response_class=HTMLResponse)
async def new_disk_form(
    request: Request,
    username: str = Depends(digest_auth.verify),
):
    """Form to create a new disk."""
    return templates.TemplateResponse(
        "config/disk_form.html",
        {
            "request": request,
            "disk": None,
            "role_options": list(DiskRole),
            "filesystem_options": list(DiskFilesystem),
        },
    )


@router.post("/disks/new")
async def create_disk(
    request: Request,
    name: str = Form(...),
    label: str = Form(...),
    role: str = Form(...),
    filesystem: str = Form(...),
    mount_point: str = Form(None),
    restic_repo_path: str = Form(None),
    is_removable: bool = Form(False),
    is_encrypted: bool = Form(False),
    notes: str = Form(None),
    username: str = Depends(digest_auth.verify),
):
    """Create a new disk."""
    disk = Disk(
        name=name,
        label=label,
        role=DiskRole(role),
        filesystem=DiskFilesystem(filesystem),
        mount_point=mount_point or None,
        restic_repo_path=restic_repo_path or None,
        is_removable=is_removable,
        is_encrypted=is_encrypted,
        notes=notes or None,
    )
    await db.create_disk(disk)
    return RedirectResponse(url="/config/disks", status_code=303)


@router.get("/disks/{disk_id}", response_class=HTMLResponse)
async def edit_disk_form(
    request: Request,
    disk_id: int,
    username: str = Depends(digest_auth.verify),
):
    """Form to edit a disk."""
    disk = await db.get_disk(disk_id)
    if not disk:
        raise HTTPException(status_code=404, detail="Disk not found")

    return templates.TemplateResponse(
        "config/disk_form.html",
        {
            "request": request,
            "disk": disk,
            "role_options": list(DiskRole),
            "filesystem_options": list(DiskFilesystem),
        },
    )


@router.post("/disks/{disk_id}")
async def update_disk(
    request: Request,
    disk_id: int,
    name: str = Form(...),
    label: str = Form(...),
    role: str = Form(...),
    filesystem: str = Form(...),
    mount_point: str = Form(None),
    restic_repo_path: str = Form(None),
    is_removable: bool = Form(False),
    is_encrypted: bool = Form(False),
    notes: str = Form(None),
    username: str = Depends(digest_auth.verify),
):
    """Update a disk."""
    disk = await db.get_disk(disk_id)
    if not disk:
        raise HTTPException(status_code=404, detail="Disk not found")

    disk.name = name
    disk.label = label
    disk.role = DiskRole(role)
    disk.filesystem = DiskFilesystem(filesystem)
    disk.mount_point = mount_point or None
    disk.restic_repo_path = restic_repo_path or None
    disk.is_removable = is_removable
    disk.is_encrypted = is_encrypted
    disk.notes = notes or None

    await db.update_disk(disk)
    return RedirectResponse(url="/config/disks", status_code=303)


@router.post("/disks/{disk_id}/delete")
async def delete_disk(
    disk_id: int,
    username: str = Depends(digest_auth.verify),
):
    """Delete a disk."""
    await db.delete_disk(disk_id)
    return RedirectResponse(url="/config/disks", status_code=303)


# -------------------------------------------------------------------------
# Schedules
# -------------------------------------------------------------------------


@router.get("/schedules", response_class=HTMLResponse)
async def list_schedules(
    request: Request,
    username: str = Depends(digest_auth.verify),
):
    """List all schedules."""
    schedules = await db.get_all_schedules()
    machines = {m.id: m for m in await db.get_all_machines()}
    disks = {d.id: d for d in await db.get_all_disks()}

    return templates.TemplateResponse(
        "config/schedules.html",
        {
            "request": request,
            "schedules": schedules,
            "machines": machines,
            "disks": disks,
        },
    )


@router.get("/schedules/new", response_class=HTMLResponse)
async def new_schedule_form(
    request: Request,
    username: str = Depends(digest_auth.verify),
):
    """Form to create a new schedule."""
    machines = await db.get_all_machines()
    disks = await db.get_all_disks()

    return templates.TemplateResponse(
        "config/schedule_form.html",
        {
            "request": request,
            "schedule": None,
            "machines": machines,
            "disks": disks,
            "job_type_options": list(JobType),
            "frequency_options": list(ScheduleFrequency),
        },
    )


@router.post("/schedules/new")
async def create_schedule(
    request: Request,
    name: str = Form(...),
    job_type: str = Form(...),
    source_machine_id: int = Form(None),
    source_disk_id: int = Form(None),
    target_disk_id: int = Form(...),
    frequency: str = Form(...),
    hour: int = Form(3),
    minute: int = Form(0),
    day_of_week: int = Form(None),
    day_of_month: int = Form(None),
    is_active: bool = Form(True),
    username: str = Depends(digest_auth.verify),
):
    """Create a new schedule."""
    schedule = Schedule(
        name=name,
        job_type=JobType(job_type),
        source_machine_id=source_machine_id,
        source_disk_id=source_disk_id,
        target_disk_id=target_disk_id,
        frequency=ScheduleFrequency(frequency),
        hour=hour,
        minute=minute,
        day_of_week=day_of_week,
        day_of_month=day_of_month,
        is_active=is_active,
    )
    await db.create_schedule(schedule)
    return RedirectResponse(url="/config/schedules", status_code=303)


@router.post("/schedules/{schedule_id}/toggle")
async def toggle_schedule(
    schedule_id: int,
    username: str = Depends(digest_auth.verify),
):
    """Toggle a schedule's active status."""
    schedule = await db.get_schedule(schedule_id)
    if not schedule:
        raise HTTPException(status_code=404, detail="Schedule not found")

    schedule.is_active = not schedule.is_active
    await db.update_schedule(schedule)
    return RedirectResponse(url="/config/schedules", status_code=303)


@router.post("/schedules/{schedule_id}/delete")
async def delete_schedule(
    schedule_id: int,
    username: str = Depends(digest_auth.verify),
):
    """Delete a schedule."""
    await db.delete_schedule(schedule_id)
    return RedirectResponse(url="/config/schedules", status_code=303)
