"""HTTP Digest Authentication for FastAPI."""

import hashlib
import secrets
import time
from typing import Optional

from fastapi import HTTPException, Request, status
from fastapi.security import HTTPBasic

from .config import settings


class DigestAuth:
    """HTTP Digest Authentication handler.

    Implements RFC 7616 (HTTP Digest Access Authentication).
    """

    def __init__(
        self,
        realm: str = "Backup Server",
        algorithm: str = "MD5",
        nonce_timeout: int = 300,  # 5 minutes
    ):
        self.realm = realm
        self.algorithm = algorithm
        self.nonce_timeout = nonce_timeout
        self._nonces: dict[str, float] = {}  # nonce -> timestamp

    def _hash(self, data: str) -> str:
        """Hash data using configured algorithm."""
        if self.algorithm == "MD5":
            return hashlib.md5(data.encode()).hexdigest()
        elif self.algorithm == "SHA-256":
            return hashlib.sha256(data.encode()).hexdigest()
        else:
            raise ValueError(f"Unsupported algorithm: {self.algorithm}")

    def _generate_nonce(self) -> str:
        """Generate a new nonce."""
        nonce = secrets.token_hex(16)
        self._nonces[nonce] = time.time()
        # Clean up old nonces
        self._cleanup_nonces()
        return nonce

    def _cleanup_nonces(self) -> None:
        """Remove expired nonces."""
        now = time.time()
        expired = [
            nonce
            for nonce, timestamp in self._nonces.items()
            if now - timestamp > self.nonce_timeout
        ]
        for nonce in expired:
            del self._nonces[nonce]

    def _validate_nonce(self, nonce: str) -> bool:
        """Check if nonce is valid."""
        if nonce not in self._nonces:
            return False
        if time.time() - self._nonces[nonce] > self.nonce_timeout:
            del self._nonces[nonce]
            return False
        return True

    def _compute_ha1(self, username: str, password: str) -> str:
        """Compute HA1 = H(username:realm:password)."""
        return self._hash(f"{username}:{self.realm}:{password}")

    def _compute_ha2(self, method: str, uri: str) -> str:
        """Compute HA2 = H(method:uri)."""
        return self._hash(f"{method}:{uri}")

    def _compute_response(
        self,
        ha1: str,
        nonce: str,
        nc: str,
        cnonce: str,
        qop: str,
        ha2: str,
    ) -> str:
        """Compute response hash."""
        if qop:
            return self._hash(f"{ha1}:{nonce}:{nc}:{cnonce}:{qop}:{ha2}")
        else:
            return self._hash(f"{ha1}:{nonce}:{ha2}")

    def _parse_authorization(self, auth_header: str) -> Optional[dict[str, str]]:
        """Parse Authorization header."""
        if not auth_header.startswith("Digest "):
            return None

        params = {}
        parts = auth_header[7:].split(",")
        for part in parts:
            part = part.strip()
            if "=" in part:
                key, value = part.split("=", 1)
                key = key.strip()
                value = value.strip().strip('"')
                params[key] = value
        return params

    def get_challenge_header(self) -> str:
        """Generate WWW-Authenticate header for 401 response."""
        nonce = self._generate_nonce()
        return (
            f'Digest realm="{self.realm}", '
            f'nonce="{nonce}", '
            f'algorithm={self.algorithm}, '
            f'qop="auth"'
        )

    async def verify(self, request: Request) -> str:
        """Verify digest authentication.

        Args:
            request: FastAPI request

        Returns:
            Username if authenticated

        Raises:
            HTTPException: 401 if not authenticated
        """
        auth_header = request.headers.get("Authorization")

        if not auth_header:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required",
                headers={"WWW-Authenticate": self.get_challenge_header()},
            )

        params = self._parse_authorization(auth_header)
        if not params:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid authorization header",
                headers={"WWW-Authenticate": self.get_challenge_header()},
            )

        # Extract parameters
        username = params.get("username")
        nonce = params.get("nonce")
        uri = params.get("uri")
        nc = params.get("nc", "")
        cnonce = params.get("cnonce", "")
        qop = params.get("qop", "")
        response = params.get("response")

        if not all([username, nonce, uri, response]):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing authentication parameters",
                headers={"WWW-Authenticate": self.get_challenge_header()},
            )

        # Validate nonce
        if not self._validate_nonce(nonce):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Nonce expired",
                headers={"WWW-Authenticate": self.get_challenge_header()},
            )

        # Check username
        if username != settings.auth_username:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid credentials",
                headers={"WWW-Authenticate": self.get_challenge_header()},
            )

        # Compute expected response
        ha1 = self._compute_ha1(username, settings.auth_password)
        ha2 = self._compute_ha2(request.method, uri)
        expected_response = self._compute_response(ha1, nonce, nc, cnonce, qop, ha2)

        if response != expected_response:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid credentials",
                headers={"WWW-Authenticate": self.get_challenge_header()},
            )

        return username


# Global auth instance
digest_auth = DigestAuth(realm=settings.auth_realm)
