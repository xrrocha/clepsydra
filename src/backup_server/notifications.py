"""Notification service using Twilio SMS."""

from datetime import datetime
from typing import Optional

from twilio.rest import Client
from twilio.base.exceptions import TwilioRestException

from .config import settings
from .database import db
from .models import Notification, NotificationEvent


class NotificationService:
    """Service for sending SMS notifications via Twilio."""

    def __init__(self):
        self._client: Optional[Client] = None

    @property
    def client(self) -> Optional[Client]:
        """Get Twilio client (lazy initialization)."""
        if self._client is None and settings.twilio_account_sid:
            self._client = Client(
                settings.twilio_account_sid,
                settings.twilio_auth_token,
            )
        return self._client

    @property
    def is_configured(self) -> bool:
        """Check if Twilio is configured."""
        return bool(
            settings.twilio_account_sid
            and settings.twilio_auth_token
            and settings.twilio_from_number
            and settings.twilio_to_number
        )

    async def send(
        self,
        event: NotificationEvent,
        message: str,
    ) -> Notification:
        """Send a notification.

        Args:
            event: Type of event
            message: Message to send

        Returns:
            Notification record
        """
        notification = Notification(
            event=event,
            message=message,
            sent_at=datetime.now(),
        )

        if not self.is_configured:
            notification.delivered = False
            notification.error_message = "Twilio not configured"
        else:
            try:
                self.client.messages.create(
                    body=f"[Backup Server] {message}",
                    from_=settings.twilio_from_number,
                    to=settings.twilio_to_number,
                )
                notification.delivered = True
            except TwilioRestException as e:
                notification.delivered = False
                notification.error_message = str(e)

        # Save to database
        await db.create_notification(notification)
        return notification

    async def notify_job_started(
        self,
        job_type: str,
        source: str,
        target: str,
    ) -> Notification:
        """Notify that a backup job has started."""
        message = f"Backup started: {source} -> {target} ({job_type})"
        return await self.send(NotificationEvent.JOB_STARTED, message)

    async def notify_job_completed(
        self,
        job_type: str,
        source: str,
        target: str,
        duration_seconds: int,
        bytes_transferred: Optional[int] = None,
    ) -> Notification:
        """Notify that a backup job has completed."""
        duration_str = f"{duration_seconds // 60}m {duration_seconds % 60}s"
        size_str = ""
        if bytes_transferred:
            mb = bytes_transferred / (1024 * 1024)
            size_str = f", {mb:.1f} MB"
        message = f"Backup completed: {source} -> {target} ({duration_str}{size_str})"
        return await self.send(NotificationEvent.JOB_COMPLETED, message)

    async def notify_job_failed(
        self,
        job_type: str,
        source: str,
        target: str,
        error: str,
    ) -> Notification:
        """Notify that a backup job has failed."""
        # Truncate error for SMS
        error_short = error[:100] + "..." if len(error) > 100 else error
        message = f"BACKUP FAILED: {source} -> {target}. Error: {error_short}"
        return await self.send(NotificationEvent.JOB_FAILED, message)

    async def notify_disk_connected(self, disk_name: str) -> Notification:
        """Notify that a disk has been connected."""
        message = f"Disk connected: {disk_name}"
        return await self.send(NotificationEvent.DISK_CONNECTED, message)

    async def notify_disk_disconnected(self, disk_name: str) -> Notification:
        """Notify that a disk has been disconnected."""
        message = f"Disk disconnected: {disk_name}"
        return await self.send(NotificationEvent.DISK_DISCONNECTED, message)

    async def notify_disk_space_low(
        self,
        disk_name: str,
        free_gb: float,
        percent_free: float,
    ) -> Notification:
        """Notify that a disk is running low on space."""
        message = f"Low disk space on {disk_name}: {free_gb:.1f} GB free ({percent_free:.0f}%)"
        return await self.send(NotificationEvent.DISK_SPACE_LOW, message)


# Global notification service instance
notifications = NotificationService()
