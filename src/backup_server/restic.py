"""Wrapper for restic backup tool."""

import asyncio
import json
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import AsyncIterator, Optional

from .config import settings


@dataclass
class ResticSnapshot:
    """A restic snapshot."""

    id: str
    short_id: str
    time: datetime
    hostname: str
    username: str
    paths: list[str]
    tags: list[str]


@dataclass
class ResticStats:
    """Statistics from a restic backup."""

    files_new: int
    files_changed: int
    files_unmodified: int
    dirs_new: int
    dirs_changed: int
    dirs_unmodified: int
    data_added: int  # bytes
    total_files_processed: int
    total_bytes_processed: int
    snapshot_id: str


class ResticError(Exception):
    """Error from restic command."""

    def __init__(self, message: str, returncode: int, stderr: str):
        super().__init__(message)
        self.returncode = returncode
        self.stderr = stderr


class Restic:
    """Wrapper for restic backup tool."""

    def __init__(
        self,
        repo: str,
        password: Optional[str] = None,
        password_file: Optional[Path] = None,
        cache_dir: Optional[Path] = None,
    ):
        """Initialize restic wrapper.

        Args:
            repo: Repository path (local or remote)
            password: Repository password (or use password_file)
            password_file: Path to file containing password
            cache_dir: Path to cache directory
        """
        self.repo = repo
        self.password = password or settings.restic_password
        self.password_file = password_file
        self.cache_dir = cache_dir or settings.restic_cache_dir
        self.binary = settings.restic_binary

    def _base_env(self) -> dict[str, str]:
        """Get base environment for restic commands."""
        env = os.environ.copy()
        env["RESTIC_REPOSITORY"] = self.repo
        if self.password:
            env["RESTIC_PASSWORD"] = self.password
        if self.password_file:
            env["RESTIC_PASSWORD_FILE"] = str(self.password_file)
        if self.cache_dir:
            env["RESTIC_CACHE_DIR"] = str(self.cache_dir)
        return env

    async def _run(
        self,
        *args: str,
        check: bool = True,
        capture_output: bool = True,
    ) -> tuple[int, str, str]:
        """Run a restic command.

        Returns:
            Tuple of (returncode, stdout, stderr)
        """
        cmd = [self.binary, *args]
        env = self._base_env()

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            env=env,
            stdout=asyncio.subprocess.PIPE if capture_output else None,
            stderr=asyncio.subprocess.PIPE if capture_output else None,
        )
        stdout, stderr = await proc.communicate()
        stdout_str = stdout.decode() if stdout else ""
        stderr_str = stderr.decode() if stderr else ""

        if check and proc.returncode != 0:
            raise ResticError(
                f"restic {args[0]} failed with code {proc.returncode}",
                proc.returncode,
                stderr_str,
            )

        return proc.returncode, stdout_str, stderr_str

    async def _run_streaming(
        self,
        *args: str,
    ) -> AsyncIterator[str]:
        """Run a restic command and stream output line by line."""
        cmd = [self.binary, *args]
        env = self._base_env()

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )

        async for line in proc.stdout:
            yield line.decode().rstrip()

        await proc.wait()

    async def init(self) -> None:
        """Initialize a new repository."""
        await self._run("init")

    async def check(self) -> bool:
        """Check repository integrity.

        Returns:
            True if repository is healthy
        """
        returncode, _, _ = await self._run("check", check=False)
        return returncode == 0

    async def snapshots(
        self,
        host: Optional[str] = None,
        paths: Optional[list[str]] = None,
        tags: Optional[list[str]] = None,
    ) -> list[ResticSnapshot]:
        """List snapshots in the repository.

        Args:
            host: Filter by hostname
            paths: Filter by paths
            tags: Filter by tags

        Returns:
            List of snapshots
        """
        args = ["snapshots", "--json"]
        if host:
            args.extend(["--host", host])
        if paths:
            for path in paths:
                args.extend(["--path", path])
        if tags:
            for tag in tags:
                args.extend(["--tag", tag])

        _, stdout, _ = await self._run(*args)
        data = json.loads(stdout) if stdout.strip() else []

        return [
            ResticSnapshot(
                id=s["id"],
                short_id=s["short_id"],
                time=datetime.fromisoformat(s["time"].replace("Z", "+00:00")),
                hostname=s["hostname"],
                username=s.get("username", ""),
                paths=s.get("paths", []),
                tags=s.get("tags", []),
            )
            for s in data
        ]

    async def backup(
        self,
        paths: list[str],
        host: Optional[str] = None,
        tags: Optional[list[str]] = None,
        exclude: Optional[list[str]] = None,
        exclude_file: Optional[Path] = None,
        dry_run: bool = False,
    ) -> AsyncIterator[str]:
        """Run a backup and stream progress.

        Args:
            paths: Paths to back up
            host: Override hostname
            tags: Tags to add to snapshot
            exclude: Patterns to exclude
            exclude_file: File containing exclude patterns
            dry_run: If True, don't actually create snapshot

        Yields:
            Lines of output from restic
        """
        args = ["backup", "--json"]
        if host:
            args.extend(["--host", host])
        if tags:
            for tag in tags:
                args.extend(["--tag", tag])
        if exclude:
            for pattern in exclude:
                args.extend(["--exclude", pattern])
        if exclude_file:
            args.extend(["--exclude-file", str(exclude_file)])
        if dry_run:
            args.append("--dry-run")
        args.extend(paths)

        async for line in self._run_streaming(*args):
            yield line

    async def backup_remote(
        self,
        ssh_host: str,
        paths: list[str],
        ssh_user: str = "ricardo",
        ssh_port: int = 22,
        ssh_key: Optional[Path] = None,
        host: Optional[str] = None,
        tags: Optional[list[str]] = None,
        exclude: Optional[list[str]] = None,
    ) -> AsyncIterator[str]:
        """Backup from a remote machine via SSH/sftp.

        This uses restic's sftp backend to read from remote.

        Args:
            ssh_host: Remote hostname or IP
            paths: Paths on remote to back up
            ssh_user: SSH username
            ssh_port: SSH port
            ssh_key: Path to SSH private key
            host: Override hostname in snapshot
            tags: Tags to add
            exclude: Patterns to exclude

        Yields:
            Lines of output
        """
        # Build SSH command for restic's stdin backup
        ssh_cmd_parts = ["ssh"]
        if ssh_key:
            ssh_cmd_parts.extend(["-i", str(ssh_key)])
        ssh_cmd_parts.extend(["-p", str(ssh_port)])
        ssh_cmd_parts.extend(["-o", "StrictHostKeyChecking=accept-new"])
        ssh_cmd_parts.append(f"{ssh_user}@{ssh_host}")

        # We'll use tar over SSH to stream files to restic
        # This is more efficient than sftp for backup
        tar_paths = " ".join(f"'{p}'" for p in paths)
        exclude_args = ""
        if exclude:
            exclude_args = " ".join(f"--exclude='{e}'" for e in exclude)

        remote_cmd = f"tar -cf - {exclude_args} -C / {tar_paths}"
        ssh_cmd_parts.append(remote_cmd)

        args = ["backup", "--stdin", "--stdin-filename", f"{ssh_host}.tar"]
        if host:
            args.extend(["--host", host])
        else:
            args.extend(["--host", ssh_host])
        if tags:
            for tag in tags:
                args.extend(["--tag", tag])

        # Run SSH piped to restic
        env = self._base_env()
        ssh_proc = await asyncio.create_subprocess_exec(
            *ssh_cmd_parts,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        restic_proc = await asyncio.create_subprocess_exec(
            self.binary,
            *args,
            env=env,
            stdin=ssh_proc.stdout,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )

        async for line in restic_proc.stdout:
            yield line.decode().rstrip()

        await restic_proc.wait()
        await ssh_proc.wait()

    async def restore(
        self,
        snapshot_id: str,
        target: Path,
        include: Optional[list[str]] = None,
        exclude: Optional[list[str]] = None,
    ) -> AsyncIterator[str]:
        """Restore a snapshot.

        Args:
            snapshot_id: Snapshot ID to restore
            target: Target directory
            include: Only restore these paths
            exclude: Exclude these patterns

        Yields:
            Lines of output
        """
        args = ["restore", snapshot_id, "--target", str(target)]
        if include:
            for pattern in include:
                args.extend(["--include", pattern])
        if exclude:
            for pattern in exclude:
                args.extend(["--exclude", pattern])

        async for line in self._run_streaming(*args):
            yield line

    async def forget(
        self,
        keep_last: Optional[int] = None,
        keep_daily: Optional[int] = None,
        keep_weekly: Optional[int] = None,
        keep_monthly: Optional[int] = None,
        keep_yearly: Optional[int] = None,
        prune: bool = True,
        dry_run: bool = False,
    ) -> AsyncIterator[str]:
        """Prune old snapshots.

        Args:
            keep_last: Keep last N snapshots
            keep_daily: Keep N daily snapshots
            keep_weekly: Keep N weekly snapshots
            keep_monthly: Keep N monthly snapshots
            keep_yearly: Keep N yearly snapshots
            prune: Actually remove data (not just forget)
            dry_run: Don't actually delete

        Yields:
            Lines of output
        """
        args = ["forget"]
        if keep_last:
            args.extend(["--keep-last", str(keep_last)])
        if keep_daily:
            args.extend(["--keep-daily", str(keep_daily)])
        if keep_weekly:
            args.extend(["--keep-weekly", str(keep_weekly)])
        if keep_monthly:
            args.extend(["--keep-monthly", str(keep_monthly)])
        if keep_yearly:
            args.extend(["--keep-yearly", str(keep_yearly)])
        if prune:
            args.append("--prune")
        if dry_run:
            args.append("--dry-run")

        async for line in self._run_streaming(*args):
            yield line

    async def stats(self) -> dict:
        """Get repository statistics.

        Returns:
            Dictionary with stats
        """
        _, stdout, _ = await self._run("stats", "--json")
        return json.loads(stdout)

    async def mount(self, mountpoint: Path) -> asyncio.subprocess.Process:
        """Mount repository for browsing.

        Args:
            mountpoint: Directory to mount at

        Returns:
            The mount process (kill to unmount)
        """
        mountpoint.mkdir(parents=True, exist_ok=True)
        env = self._base_env()

        proc = await asyncio.create_subprocess_exec(
            self.binary,
            "mount",
            str(mountpoint),
            env=env,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        return proc

    async def copy_to(
        self,
        dest_repo: str,
        dest_password: Optional[str] = None,
    ) -> AsyncIterator[str]:
        """Copy all snapshots to another repository.

        Args:
            dest_repo: Destination repository path
            dest_password: Destination repository password

        Yields:
            Lines of output
        """
        env = self._base_env()
        env["RESTIC_REPOSITORY2"] = dest_repo
        if dest_password:
            env["RESTIC_PASSWORD2"] = dest_password

        cmd = [self.binary, "copy", "--from-repo", self.repo]
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )

        async for line in proc.stdout:
            yield line.decode().rstrip()

        await proc.wait()
