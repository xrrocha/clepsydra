"""Application configuration loaded from environment variables."""

from pathlib import Path
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings loaded from environment or .env file."""

    # Server
    host: str = "0.0.0.0"
    port: int = 8000
    debug: bool = False

    # Authentication (Digest Auth)
    auth_username: str = "admin"
    auth_password: str = "changeme"  # Override in .env!
    auth_realm: str = "Backup Server"

    # Database
    database_path: Path = Path("backup_server.db")

    # Restic
    restic_binary: str = "restic"
    restic_password: str = ""  # Global default, can be overridden per-repo
    restic_cache_dir: Path = Path.home() / ".cache" / "restic"

    # Rsync
    rsync_binary: str = "rsync"
    rsync_ssh_options: str = "-o StrictHostKeyChecking=accept-new"

    # Twilio (SMS notifications)
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_from_number: str = ""
    twilio_to_number: str = ""

    # Paths
    log_dir: Path = Path("logs")
    mount_base: Path = Path("/media")

    # Scheduler
    scheduler_enabled: bool = True

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


settings = Settings()
