"""Wrapper for rsync file synchronization."""

import asyncio
import re
from dataclasses import dataclass
from pathlib import Path
from typing import AsyncIterator, Optional

from .config import settings
from .models import DiskFilesystem


@dataclass
class RsyncProgress:
    """Progress update from rsync."""

    bytes_transferred: int
    bytes_total: int
    percent: float
    speed: str
    eta: str
    current_file: str


@dataclass
class RsyncStats:
    """Statistics from rsync run."""

    files_transferred: int
    files_total: int
    bytes_transferred: int
    bytes_total: int
    speedup: float


class RsyncError(Exception):
    """Error from rsync command."""

    def __init__(self, message: str, returncode: int, stderr: str):
        super().__init__(message)
        self.returncode = returncode
        self.stderr = stderr


class Rsync:
    """Wrapper for rsync file synchronization."""

    def __init__(self):
        self.binary = settings.rsync_binary
        self.ssh_options = settings.rsync_ssh_options

    def _build_ssh_cmd(
        self,
        ssh_key: Optional[Path] = None,
        ssh_port: int = 22,
    ) -> str:
        """Build SSH command for rsync -e option."""
        parts = ["ssh"]
        if ssh_key:
            parts.append(f"-i {ssh_key}")
        parts.append(f"-p {ssh_port}")
        parts.append(self.ssh_options)
        return " ".join(parts)

    def _flags_for_filesystem(self, filesystem: DiskFilesystem) -> list[str]:
        """Get appropriate rsync flags for target filesystem.

        NTFS/exFAT don't support Unix permissions, so we adjust flags.
        """
        if filesystem in (DiskFilesystem.NTFS, DiskFilesystem.EXFAT):
            # No permissions, no owner, no group, no symlinks (convert to copy)
            return [
                "-rltvz",  # recursive, links-as-copies, times, verbose, compress
                "--modify-window=1",  # FAT timestamp precision is 2 seconds
                "--no-perms",
                "--no-owner",
                "--no-group",
            ]
        else:
            # Full archive mode for ext4/btrfs
            return ["-avz"]

    async def sync(
        self,
        source: str,
        dest: str,
        delete: bool = False,
        delete_excluded: bool = False,
        exclude: Optional[list[str]] = None,
        exclude_file: Optional[Path] = None,
        include: Optional[list[str]] = None,
        include_file: Optional[Path] = None,
        dry_run: bool = False,
        filesystem: DiskFilesystem = DiskFilesystem.EXT4,
        ssh_key: Optional[Path] = None,
        ssh_port: int = 22,
        progress: bool = True,
    ) -> AsyncIterator[str]:
        """Run rsync and stream output.

        Args:
            source: Source path (local or remote user@host:path)
            dest: Destination path
            delete: Delete extraneous files from dest
            delete_excluded: Also delete excluded files from dest
            exclude: Patterns to exclude
            exclude_file: File containing exclude patterns
            include: Patterns to include
            include_file: File containing include patterns
            dry_run: Show what would be done
            filesystem: Target filesystem (affects flags)
            ssh_key: Path to SSH private key
            ssh_port: SSH port
            progress: Show progress

        Yields:
            Lines of output
        """
        args = self._flags_for_filesystem(filesystem)

        if progress:
            args.append("--progress")
        if delete:
            args.append("--delete")
        if delete_excluded:
            args.append("--delete-excluded")
        if dry_run:
            args.append("--dry-run")

        # Include before exclude (rsync processes in order)
        if include:
            for pattern in include:
                args.extend(["--include", pattern])
        if include_file:
            args.extend(["--include-from", str(include_file)])
        if exclude:
            for pattern in exclude:
                args.extend(["--exclude", pattern])
        if exclude_file:
            args.extend(["--exclude-from", str(exclude_file)])

        # SSH options for remote sources/destinations
        if ":" in source or ":" in dest:
            ssh_cmd = self._build_ssh_cmd(ssh_key, ssh_port)
            args.extend(["-e", ssh_cmd])

        args.extend([source, dest])

        proc = await asyncio.create_subprocess_exec(
            self.binary,
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )

        async for line in proc.stdout:
            yield line.decode().rstrip()

        await proc.wait()
        if proc.returncode not in (0, 24):  # 24 = vanished source files (ok)
            raise RsyncError(
                f"rsync failed with code {proc.returncode}",
                proc.returncode,
                "",
            )

    async def sync_local(
        self,
        source: Path,
        dest: Path,
        delete: bool = True,
        exclude: Optional[list[str]] = None,
        filesystem: DiskFilesystem = DiskFilesystem.EXT4,
        dry_run: bool = False,
    ) -> AsyncIterator[str]:
        """Sync local directories.

        Convenience method for disk-to-disk sync.
        """
        # Ensure trailing slash on source for rsync semantics
        source_str = str(source).rstrip("/") + "/"
        dest_str = str(dest)

        async for line in self.sync(
            source=source_str,
            dest=dest_str,
            delete=delete,
            exclude=exclude,
            filesystem=filesystem,
            dry_run=dry_run,
        ):
            yield line

    async def sync_from_remote(
        self,
        ssh_host: str,
        remote_path: str,
        local_path: Path,
        ssh_user: str = "ricardo",
        ssh_port: int = 22,
        ssh_key: Optional[Path] = None,
        delete: bool = False,
        exclude: Optional[list[str]] = None,
        exclude_file: Optional[Path] = None,
        filesystem: DiskFilesystem = DiskFilesystem.EXT4,
        dry_run: bool = False,
    ) -> AsyncIterator[str]:
        """Pull files from remote machine.

        Args:
            ssh_host: Remote hostname or IP
            remote_path: Path on remote
            local_path: Local destination
            ssh_user: SSH username
            ssh_port: SSH port
            ssh_key: Path to SSH private key
            delete: Delete extraneous files
            exclude: Patterns to exclude
            exclude_file: File containing exclude patterns
            filesystem: Target filesystem
            dry_run: Show what would be done

        Yields:
            Lines of output
        """
        # Ensure trailing slash on source
        remote = f"{ssh_user}@{ssh_host}:{remote_path.rstrip('/')}/"
        local = str(local_path)

        async for line in self.sync(
            source=remote,
            dest=local,
            delete=delete,
            exclude=exclude,
            exclude_file=exclude_file,
            ssh_key=ssh_key,
            ssh_port=ssh_port,
            filesystem=filesystem,
            dry_run=dry_run,
        ):
            yield line

    async def sync_to_remote(
        self,
        local_path: Path,
        ssh_host: str,
        remote_path: str,
        ssh_user: str = "ricardo",
        ssh_port: int = 22,
        ssh_key: Optional[Path] = None,
        delete: bool = False,
        exclude: Optional[list[str]] = None,
        dry_run: bool = False,
    ) -> AsyncIterator[str]:
        """Push files to remote machine.

        Args:
            local_path: Local source
            ssh_host: Remote hostname or IP
            remote_path: Path on remote
            ssh_user: SSH username
            ssh_port: SSH port
            ssh_key: Path to SSH private key
            delete: Delete extraneous files
            exclude: Patterns to exclude
            dry_run: Show what would be done

        Yields:
            Lines of output
        """
        # Ensure trailing slash on source
        local = str(local_path).rstrip("/") + "/"
        remote = f"{ssh_user}@{ssh_host}:{remote_path}"

        async for line in self.sync(
            source=local,
            dest=remote,
            delete=delete,
            exclude=exclude,
            ssh_key=ssh_key,
            ssh_port=ssh_port,
            dry_run=dry_run,
        ):
            yield line

    def parse_progress(self, line: str) -> Optional[RsyncProgress]:
        """Parse rsync progress line.

        Args:
            line: Line of rsync output

        Returns:
            RsyncProgress if line contains progress info, None otherwise
        """
        # Progress line format:
        # 1,234,567  45%  123.45MB/s    0:01:23
        progress_re = re.compile(
            r"^\s*([\d,]+)\s+(\d+)%\s+([\d.]+\w+/s)\s+([\d:]+)"
        )
        match = progress_re.search(line)
        if match:
            bytes_transferred = int(match.group(1).replace(",", ""))
            percent = float(match.group(2))
            speed = match.group(3)
            eta = match.group(4)
            return RsyncProgress(
                bytes_transferred=bytes_transferred,
                bytes_total=int(bytes_transferred / (percent / 100)) if percent > 0 else 0,
                percent=percent,
                speed=speed,
                eta=eta,
                current_file="",
            )
        return None
