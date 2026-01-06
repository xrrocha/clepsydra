"""SQLite database layer using aiosqlite."""

import aiosqlite
from datetime import datetime
from pathlib import Path
from typing import Optional

from .config import settings
from .models import (
    BackupJob,
    Disk,
    DiskFilesystem,
    DiskRole,
    DiskStatus,
    JobStatus,
    JobType,
    Machine,
    MachineOS,
    Notification,
    NotificationEvent,
    Schedule,
    ScheduleFrequency,
    Snapshot,
)

# SQL schema
SCHEMA = """
CREATE TABLE IF NOT EXISTS disks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    label TEXT NOT NULL,
    role TEXT NOT NULL,
    filesystem TEXT NOT NULL,
    mount_point TEXT,
    restic_repo_path TEXT,
    capacity_bytes INTEGER,
    is_removable INTEGER DEFAULT 0,
    is_encrypted INTEGER DEFAULT 0,
    notes TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS machines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hostname TEXT UNIQUE NOT NULL,
    display_name TEXT,
    os TEXT NOT NULL,
    ip_address TEXT,
    ssh_user TEXT DEFAULT 'ricardo',
    ssh_port INTEGER DEFAULT 22,
    ssh_key_path TEXT,
    backup_paths TEXT,  -- JSON array
    exclude_patterns TEXT,  -- JSON array
    is_active INTEGER DEFAULT 1,
    notes TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS backup_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_type TEXT NOT NULL,
    source_machine_id INTEGER REFERENCES machines(id),
    source_disk_id INTEGER REFERENCES disks(id),
    target_disk_id INTEGER NOT NULL REFERENCES disks(id),
    status TEXT DEFAULT 'pending',
    started_at TEXT,
    completed_at TEXT,
    bytes_transferred INTEGER,
    files_processed INTEGER,
    error_message TEXT,
    log_path TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    disk_id INTEGER NOT NULL REFERENCES disks(id),
    machine_id INTEGER REFERENCES machines(id),
    restic_id TEXT NOT NULL,
    restic_long_id TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    hostname TEXT NOT NULL,
    paths TEXT,  -- JSON array
    tags TEXT,  -- JSON array
    size_bytes INTEGER,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS schedules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    job_type TEXT NOT NULL,
    source_machine_id INTEGER REFERENCES machines(id),
    source_disk_id INTEGER REFERENCES disks(id),
    target_disk_id INTEGER NOT NULL REFERENCES disks(id),
    frequency TEXT NOT NULL,
    hour INTEGER DEFAULT 3,
    minute INTEGER DEFAULT 0,
    day_of_week INTEGER,
    day_of_month INTEGER,
    is_active INTEGER DEFAULT 1,
    last_run_at TEXT,
    next_run_at TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event TEXT NOT NULL,
    message TEXT NOT NULL,
    sent_at TEXT,
    delivered INTEGER DEFAULT 0,
    error_message TEXT
);

CREATE INDEX IF NOT EXISTS idx_jobs_status ON backup_jobs(status);
CREATE INDEX IF NOT EXISTS idx_jobs_created ON backup_jobs(created_at);
CREATE INDEX IF NOT EXISTS idx_snapshots_disk ON snapshots(disk_id);
CREATE INDEX IF NOT EXISTS idx_snapshots_timestamp ON snapshots(timestamp);
"""


class Database:
    """Async SQLite database wrapper."""

    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = db_path or settings.database_path
        self._db: Optional[aiosqlite.Connection] = None

    async def connect(self) -> None:
        """Connect to database and create schema."""
        self._db = await aiosqlite.connect(self.db_path)
        self._db.row_factory = aiosqlite.Row
        await self._db.executescript(SCHEMA)
        await self._db.commit()

    async def close(self) -> None:
        """Close database connection."""
        if self._db:
            await self._db.close()
            self._db = None

    @property
    def db(self) -> aiosqlite.Connection:
        if not self._db:
            raise RuntimeError("Database not connected")
        return self._db

    # -------------------------------------------------------------------------
    # Disks
    # -------------------------------------------------------------------------

    async def create_disk(self, disk: Disk) -> Disk:
        """Create a new disk."""
        cursor = await self.db.execute(
            """
            INSERT INTO disks (name, label, role, filesystem, mount_point,
                               restic_repo_path, capacity_bytes, is_removable,
                               is_encrypted, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                disk.name,
                disk.label,
                disk.role.value,
                disk.filesystem.value,
                disk.mount_point,
                disk.restic_repo_path,
                disk.capacity_bytes,
                int(disk.is_removable),
                int(disk.is_encrypted),
                disk.notes,
            ),
        )
        await self.db.commit()
        disk.id = cursor.lastrowid
        return disk

    async def get_disk(self, disk_id: int) -> Optional[Disk]:
        """Get disk by ID."""
        cursor = await self.db.execute(
            "SELECT * FROM disks WHERE id = ?", (disk_id,)
        )
        row = await cursor.fetchone()
        return self._row_to_disk(row) if row else None

    async def get_disk_by_name(self, name: str) -> Optional[Disk]:
        """Get disk by name."""
        cursor = await self.db.execute(
            "SELECT * FROM disks WHERE name = ?", (name,)
        )
        row = await cursor.fetchone()
        return self._row_to_disk(row) if row else None

    async def get_all_disks(self) -> list[Disk]:
        """Get all disks."""
        cursor = await self.db.execute("SELECT * FROM disks ORDER BY name")
        rows = await cursor.fetchall()
        return [self._row_to_disk(row) for row in rows]

    async def update_disk(self, disk: Disk) -> None:
        """Update a disk."""
        await self.db.execute(
            """
            UPDATE disks SET
                name = ?, label = ?, role = ?, filesystem = ?, mount_point = ?,
                restic_repo_path = ?, capacity_bytes = ?, is_removable = ?,
                is_encrypted = ?, notes = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (
                disk.name,
                disk.label,
                disk.role.value,
                disk.filesystem.value,
                disk.mount_point,
                disk.restic_repo_path,
                disk.capacity_bytes,
                int(disk.is_removable),
                int(disk.is_encrypted),
                disk.notes,
                disk.id,
            ),
        )
        await self.db.commit()

    async def delete_disk(self, disk_id: int) -> None:
        """Delete a disk."""
        await self.db.execute("DELETE FROM disks WHERE id = ?", (disk_id,))
        await self.db.commit()

    def _row_to_disk(self, row: aiosqlite.Row) -> Disk:
        """Convert database row to Disk model."""
        return Disk(
            id=row["id"],
            name=row["name"],
            label=row["label"],
            role=DiskRole(row["role"]),
            filesystem=DiskFilesystem(row["filesystem"]),
            mount_point=row["mount_point"],
            restic_repo_path=row["restic_repo_path"],
            capacity_bytes=row["capacity_bytes"],
            is_removable=bool(row["is_removable"]),
            is_encrypted=bool(row["is_encrypted"]),
            notes=row["notes"],
            created_at=datetime.fromisoformat(row["created_at"]) if row["created_at"] else None,
            updated_at=datetime.fromisoformat(row["updated_at"]) if row["updated_at"] else None,
        )

    # -------------------------------------------------------------------------
    # Machines
    # -------------------------------------------------------------------------

    async def create_machine(self, machine: Machine) -> Machine:
        """Create a new machine."""
        import json

        cursor = await self.db.execute(
            """
            INSERT INTO machines (hostname, display_name, os, ip_address,
                                  ssh_user, ssh_port, ssh_key_path,
                                  backup_paths, exclude_patterns, is_active, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                machine.hostname,
                machine.display_name,
                machine.os.value,
                machine.ip_address,
                machine.ssh_user,
                machine.ssh_port,
                machine.ssh_key_path,
                json.dumps(machine.backup_paths),
                json.dumps(machine.exclude_patterns),
                int(machine.is_active),
                machine.notes,
            ),
        )
        await self.db.commit()
        machine.id = cursor.lastrowid
        return machine

    async def get_machine(self, machine_id: int) -> Optional[Machine]:
        """Get machine by ID."""
        cursor = await self.db.execute(
            "SELECT * FROM machines WHERE id = ?", (machine_id,)
        )
        row = await cursor.fetchone()
        return self._row_to_machine(row) if row else None

    async def get_machine_by_hostname(self, hostname: str) -> Optional[Machine]:
        """Get machine by hostname."""
        cursor = await self.db.execute(
            "SELECT * FROM machines WHERE hostname = ?", (hostname,)
        )
        row = await cursor.fetchone()
        return self._row_to_machine(row) if row else None

    async def get_all_machines(self) -> list[Machine]:
        """Get all machines."""
        cursor = await self.db.execute("SELECT * FROM machines ORDER BY hostname")
        rows = await cursor.fetchall()
        return [self._row_to_machine(row) for row in rows]

    async def update_machine(self, machine: Machine) -> None:
        """Update a machine."""
        import json

        await self.db.execute(
            """
            UPDATE machines SET
                hostname = ?, display_name = ?, os = ?, ip_address = ?,
                ssh_user = ?, ssh_port = ?, ssh_key_path = ?,
                backup_paths = ?, exclude_patterns = ?, is_active = ?,
                notes = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (
                machine.hostname,
                machine.display_name,
                machine.os.value,
                machine.ip_address,
                machine.ssh_user,
                machine.ssh_port,
                machine.ssh_key_path,
                json.dumps(machine.backup_paths),
                json.dumps(machine.exclude_patterns),
                int(machine.is_active),
                machine.notes,
                machine.id,
            ),
        )
        await self.db.commit()

    async def delete_machine(self, machine_id: int) -> None:
        """Delete a machine."""
        await self.db.execute("DELETE FROM machines WHERE id = ?", (machine_id,))
        await self.db.commit()

    def _row_to_machine(self, row: aiosqlite.Row) -> Machine:
        """Convert database row to Machine model."""
        import json

        return Machine(
            id=row["id"],
            hostname=row["hostname"],
            display_name=row["display_name"],
            os=MachineOS(row["os"]),
            ip_address=row["ip_address"],
            ssh_user=row["ssh_user"],
            ssh_port=row["ssh_port"],
            ssh_key_path=row["ssh_key_path"],
            backup_paths=json.loads(row["backup_paths"]) if row["backup_paths"] else [],
            exclude_patterns=json.loads(row["exclude_patterns"]) if row["exclude_patterns"] else [],
            is_active=bool(row["is_active"]),
            notes=row["notes"],
            created_at=datetime.fromisoformat(row["created_at"]) if row["created_at"] else None,
            updated_at=datetime.fromisoformat(row["updated_at"]) if row["updated_at"] else None,
        )

    # -------------------------------------------------------------------------
    # Backup Jobs
    # -------------------------------------------------------------------------

    async def create_job(self, job: BackupJob) -> BackupJob:
        """Create a new backup job."""
        cursor = await self.db.execute(
            """
            INSERT INTO backup_jobs (job_type, source_machine_id, source_disk_id,
                                     target_disk_id, status, log_path)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                job.job_type.value,
                job.source_machine_id,
                job.source_disk_id,
                job.target_disk_id,
                job.status.value,
                job.log_path,
            ),
        )
        await self.db.commit()
        job.id = cursor.lastrowid
        return job

    async def get_job(self, job_id: int) -> Optional[BackupJob]:
        """Get job by ID."""
        cursor = await self.db.execute(
            "SELECT * FROM backup_jobs WHERE id = ?", (job_id,)
        )
        row = await cursor.fetchone()
        return self._row_to_job(row) if row else None

    async def get_recent_jobs(self, limit: int = 50) -> list[BackupJob]:
        """Get recent backup jobs."""
        cursor = await self.db.execute(
            "SELECT * FROM backup_jobs ORDER BY created_at DESC LIMIT ?",
            (limit,),
        )
        rows = await cursor.fetchall()
        return [self._row_to_job(row) for row in rows]

    async def get_running_jobs(self) -> list[BackupJob]:
        """Get currently running jobs."""
        cursor = await self.db.execute(
            "SELECT * FROM backup_jobs WHERE status = 'running'"
        )
        rows = await cursor.fetchall()
        return [self._row_to_job(row) for row in rows]

    async def update_job(self, job: BackupJob) -> None:
        """Update a backup job."""
        await self.db.execute(
            """
            UPDATE backup_jobs SET
                status = ?, started_at = ?, completed_at = ?,
                bytes_transferred = ?, files_processed = ?,
                error_message = ?, log_path = ?
            WHERE id = ?
            """,
            (
                job.status.value,
                job.started_at.isoformat() if job.started_at else None,
                job.completed_at.isoformat() if job.completed_at else None,
                job.bytes_transferred,
                job.files_processed,
                job.error_message,
                job.log_path,
                job.id,
            ),
        )
        await self.db.commit()

    def _row_to_job(self, row: aiosqlite.Row) -> BackupJob:
        """Convert database row to BackupJob model."""
        return BackupJob(
            id=row["id"],
            job_type=JobType(row["job_type"]),
            source_machine_id=row["source_machine_id"],
            source_disk_id=row["source_disk_id"],
            target_disk_id=row["target_disk_id"],
            status=JobStatus(row["status"]),
            started_at=datetime.fromisoformat(row["started_at"]) if row["started_at"] else None,
            completed_at=datetime.fromisoformat(row["completed_at"]) if row["completed_at"] else None,
            bytes_transferred=row["bytes_transferred"],
            files_processed=row["files_processed"],
            error_message=row["error_message"],
            log_path=row["log_path"],
            created_at=datetime.fromisoformat(row["created_at"]) if row["created_at"] else None,
        )

    # -------------------------------------------------------------------------
    # Snapshots
    # -------------------------------------------------------------------------

    async def create_snapshot(self, snapshot: Snapshot) -> Snapshot:
        """Create a new snapshot record."""
        import json

        cursor = await self.db.execute(
            """
            INSERT INTO snapshots (disk_id, machine_id, restic_id, restic_long_id,
                                   timestamp, hostname, paths, tags, size_bytes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                snapshot.disk_id,
                snapshot.machine_id,
                snapshot.restic_id,
                snapshot.restic_long_id,
                snapshot.timestamp.isoformat(),
                snapshot.hostname,
                json.dumps(snapshot.paths),
                json.dumps(snapshot.tags),
                snapshot.size_bytes,
            ),
        )
        await self.db.commit()
        snapshot.id = cursor.lastrowid
        return snapshot

    async def get_snapshots_for_disk(self, disk_id: int) -> list[Snapshot]:
        """Get all snapshots for a disk."""
        cursor = await self.db.execute(
            "SELECT * FROM snapshots WHERE disk_id = ? ORDER BY timestamp DESC",
            (disk_id,),
        )
        rows = await cursor.fetchall()
        return [self._row_to_snapshot(row) for row in rows]

    async def get_snapshots_for_machine(self, machine_id: int) -> list[Snapshot]:
        """Get all snapshots for a machine."""
        cursor = await self.db.execute(
            "SELECT * FROM snapshots WHERE machine_id = ? ORDER BY timestamp DESC",
            (machine_id,),
        )
        rows = await cursor.fetchall()
        return [self._row_to_snapshot(row) for row in rows]

    def _row_to_snapshot(self, row: aiosqlite.Row) -> Snapshot:
        """Convert database row to Snapshot model."""
        import json

        return Snapshot(
            id=row["id"],
            disk_id=row["disk_id"],
            machine_id=row["machine_id"],
            restic_id=row["restic_id"],
            restic_long_id=row["restic_long_id"],
            timestamp=datetime.fromisoformat(row["timestamp"]),
            hostname=row["hostname"],
            paths=json.loads(row["paths"]) if row["paths"] else [],
            tags=json.loads(row["tags"]) if row["tags"] else [],
            size_bytes=row["size_bytes"],
            created_at=datetime.fromisoformat(row["created_at"]) if row["created_at"] else None,
        )

    # -------------------------------------------------------------------------
    # Schedules
    # -------------------------------------------------------------------------

    async def create_schedule(self, schedule: Schedule) -> Schedule:
        """Create a new schedule."""
        cursor = await self.db.execute(
            """
            INSERT INTO schedules (name, job_type, source_machine_id, source_disk_id,
                                   target_disk_id, frequency, hour, minute,
                                   day_of_week, day_of_month, is_active, next_run_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                schedule.name,
                schedule.job_type.value,
                schedule.source_machine_id,
                schedule.source_disk_id,
                schedule.target_disk_id,
                schedule.frequency.value,
                schedule.hour,
                schedule.minute,
                schedule.day_of_week,
                schedule.day_of_month,
                int(schedule.is_active),
                schedule.next_run_at.isoformat() if schedule.next_run_at else None,
            ),
        )
        await self.db.commit()
        schedule.id = cursor.lastrowid
        return schedule

    async def get_schedule(self, schedule_id: int) -> Optional[Schedule]:
        """Get schedule by ID."""
        cursor = await self.db.execute(
            "SELECT * FROM schedules WHERE id = ?", (schedule_id,)
        )
        row = await cursor.fetchone()
        return self._row_to_schedule(row) if row else None

    async def get_all_schedules(self) -> list[Schedule]:
        """Get all schedules."""
        cursor = await self.db.execute("SELECT * FROM schedules ORDER BY name")
        rows = await cursor.fetchall()
        return [self._row_to_schedule(row) for row in rows]

    async def get_active_schedules(self) -> list[Schedule]:
        """Get active schedules."""
        cursor = await self.db.execute(
            "SELECT * FROM schedules WHERE is_active = 1 ORDER BY name"
        )
        rows = await cursor.fetchall()
        return [self._row_to_schedule(row) for row in rows]

    async def update_schedule(self, schedule: Schedule) -> None:
        """Update a schedule."""
        await self.db.execute(
            """
            UPDATE schedules SET
                name = ?, job_type = ?, source_machine_id = ?, source_disk_id = ?,
                target_disk_id = ?, frequency = ?, hour = ?, minute = ?,
                day_of_week = ?, day_of_month = ?, is_active = ?,
                last_run_at = ?, next_run_at = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (
                schedule.name,
                schedule.job_type.value,
                schedule.source_machine_id,
                schedule.source_disk_id,
                schedule.target_disk_id,
                schedule.frequency.value,
                schedule.hour,
                schedule.minute,
                schedule.day_of_week,
                schedule.day_of_month,
                int(schedule.is_active),
                schedule.last_run_at.isoformat() if schedule.last_run_at else None,
                schedule.next_run_at.isoformat() if schedule.next_run_at else None,
                schedule.id,
            ),
        )
        await self.db.commit()

    async def delete_schedule(self, schedule_id: int) -> None:
        """Delete a schedule."""
        await self.db.execute("DELETE FROM schedules WHERE id = ?", (schedule_id,))
        await self.db.commit()

    def _row_to_schedule(self, row: aiosqlite.Row) -> Schedule:
        """Convert database row to Schedule model."""
        return Schedule(
            id=row["id"],
            name=row["name"],
            job_type=JobType(row["job_type"]),
            source_machine_id=row["source_machine_id"],
            source_disk_id=row["source_disk_id"],
            target_disk_id=row["target_disk_id"],
            frequency=ScheduleFrequency(row["frequency"]),
            hour=row["hour"],
            minute=row["minute"],
            day_of_week=row["day_of_week"],
            day_of_month=row["day_of_month"],
            is_active=bool(row["is_active"]),
            last_run_at=datetime.fromisoformat(row["last_run_at"]) if row["last_run_at"] else None,
            next_run_at=datetime.fromisoformat(row["next_run_at"]) if row["next_run_at"] else None,
            created_at=datetime.fromisoformat(row["created_at"]) if row["created_at"] else None,
            updated_at=datetime.fromisoformat(row["updated_at"]) if row["updated_at"] else None,
        )

    # -------------------------------------------------------------------------
    # Notifications
    # -------------------------------------------------------------------------

    async def create_notification(self, notification: Notification) -> Notification:
        """Create a new notification."""
        cursor = await self.db.execute(
            """
            INSERT INTO notifications (event, message, sent_at, delivered, error_message)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                notification.event.value,
                notification.message,
                notification.sent_at.isoformat() if notification.sent_at else None,
                int(notification.delivered),
                notification.error_message,
            ),
        )
        await self.db.commit()
        notification.id = cursor.lastrowid
        return notification

    async def get_recent_notifications(self, limit: int = 50) -> list[Notification]:
        """Get recent notifications."""
        cursor = await self.db.execute(
            "SELECT * FROM notifications ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        rows = await cursor.fetchall()
        return [self._row_to_notification(row) for row in rows]

    def _row_to_notification(self, row: aiosqlite.Row) -> Notification:
        """Convert database row to Notification model."""
        return Notification(
            id=row["id"],
            event=NotificationEvent(row["event"]),
            message=row["message"],
            sent_at=datetime.fromisoformat(row["sent_at"]) if row["sent_at"] else None,
            delivered=bool(row["delivered"]),
            error_message=row["error_message"],
        )


# Global database instance
db = Database()
