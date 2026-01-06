#!/usr/bin/env python3
"""Run the backup server."""

import uvicorn
from src.backup_server.config import settings


def main():
    """Start the server."""
    uvicorn.run(
        "src.backup_server.app:app",
        host=settings.host,
        port=settings.port,
        reload=settings.debug,
    )


if __name__ == "__main__":
    main()
