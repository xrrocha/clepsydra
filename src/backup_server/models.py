"""Core data models for the backup server."""

from datetime import datetime
from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field


class DiskRole(str, Enum):
    """Role of a disk in the backup system."""

    PRIMARY = "primary"  # Main backup destination (e.g., demetrio)
    MIRROR = "mirror"  # Mirror of primary (e.g., florida)
    ARCHIVE = "archive"  # Cold storage, removable (e.g., seagate, winchester)
    PORTABLE = "portable"  # Portable with restic repo (e.g., vademecum)


class DiskFilesystem(str, Enum):
    """Filesystem type of a disk."""

    EXT4 = "ext4"
    NTFS = "ntfs"
    EXFAT = "exfat"
    BTRFS = "btrfs"


class DiskStatus(str, Enum):
    """Current status of a disk."""

    MOUNTED = "mounted"
    UNMOUNTED = "unmounted"
    UNKNOWN = "unknown"


class Disk(BaseModel):
    """A backup destination disk."""

    id: Optional[int] = None
    name: str  # e.g., "demetrio", "florida", "vademecum"
    label: str  # Filesystem label for auto-detection
    role: DiskRole
    filesystem: DiskFilesystem
    mount_point: Optional[str] = None  # e.g., /media/ricardo/demetrio
    restic_repo_path: Optional[str] = None  # Relative path to restic repo on disk
    capacity_bytes: Optional[int] = None
    is_removable: bool = False
    is_encrypted: bool = False  # LUKS or similar
    notes: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class MachineOS(str, Enum):
    """Operating system of a machine."""

    LINUX = "linux"
    MACOS = "macos"
    WINDOWS = "windows"


class Machine(BaseModel):
    """A machine to back up."""

    id: Optional[int] = None
    hostname: str  # e.g., "demetrio", "air", "nano"
    display_name: Optional[str] = None  # Friendly name if different
    os: MachineOS
    ip_address: Optional[str] = None  # LAN IP, or None for dynamic
    ssh_user: str = "ricardo"
    ssh_port: int = 22
    ssh_key_path: Optional[str] = None  # Path to private key, None for default
    backup_paths: list[str] = Field(default_factory=list)  # Paths to back up
    exclude_patterns: list[str] = Field(default_factory=list)  # rsync/restic excludes
    is_active: bool = True
    notes: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class JobType(str, Enum):
    """Type of backup job."""

    BACKUP = "backup"  # Machine -> Disk (restic)
    SYNC = "sync"  # Machine <-> Machine (unison) or Disk -> Disk
    ARCHIVE = "archive"  # rsync to archive disk
    MIRROR = "mirror"  # Disk -> Disk mirror (restic copy or rsync)


class JobStatus(str, Enum):
    """Status of a backup job."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class BackupJob(BaseModel):
    """A backup job (scheduled or triggered)."""

    id: Optional[int] = None
    job_type: JobType
    source_machine_id: Optional[int] = None  # For machine -> disk
    source_disk_id: Optional[int] = None  # For disk -> disk
    target_disk_id: int
    status: JobStatus = JobStatus.PENDING
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    bytes_transferred: Optional[int] = None
    files_processed: Optional[int] = None
    error_message: Optional[str] = None
    log_path: Optional[str] = None
    created_at: Optional[datetime] = None


class Snapshot(BaseModel):
    """A restic snapshot."""

    id: Optional[int] = None
    disk_id: int
    machine_id: Optional[int] = None
    restic_id: str  # Short ID from restic
    restic_long_id: str  # Full ID
    timestamp: datetime
    hostname: str
    paths: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    size_bytes: Optional[int] = None
    created_at: Optional[datetime] = None


class ScheduleFrequency(str, Enum):
    """Frequency of scheduled backups."""

    HOURLY = "hourly"
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"


class Schedule(BaseModel):
    """A scheduled backup job."""

    id: Optional[int] = None
    name: str
    job_type: JobType
    source_machine_id: Optional[int] = None
    source_disk_id: Optional[int] = None
    target_disk_id: int
    frequency: ScheduleFrequency
    hour: int = 3  # Hour of day (0-23) for daily/weekly/monthly
    minute: int = 0  # Minute (0-59)
    day_of_week: Optional[int] = None  # 0=Monday, 6=Sunday (for weekly)
    day_of_month: Optional[int] = None  # 1-31 (for monthly)
    is_active: bool = True
    last_run_at: Optional[datetime] = None
    next_run_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class NotificationEvent(str, Enum):
    """Events that can trigger notifications."""

    JOB_STARTED = "job_started"
    JOB_COMPLETED = "job_completed"
    JOB_FAILED = "job_failed"
    DISK_CONNECTED = "disk_connected"
    DISK_DISCONNECTED = "disk_disconnected"
    DISK_SPACE_LOW = "disk_space_low"


class Notification(BaseModel):
    """A notification sent to the user."""

    id: Optional[int] = None
    event: NotificationEvent
    message: str
    sent_at: Optional[datetime] = None
    delivered: bool = False
    error_message: Optional[str] = None
