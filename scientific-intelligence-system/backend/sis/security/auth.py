"""API-key authentication (Phase 0). Fails closed when no keys are configured.

Limitation: static API keys are a development-grade mechanism. OIDC/session auth and
per-project role management are scheduled for Phase 1/7 (see SECURITY.md).
"""

import hashlib
import hmac
from dataclasses import dataclass

VALID_ROLES = frozenset({"admin", "researcher"})


@dataclass(frozen=True)
class Principal:
    user_id: str
    role: str

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


class AuthNotConfiguredError(RuntimeError):
    pass


def _digest(key: str) -> bytes:
    return hashlib.sha256(key.encode()).digest()


class ApiKeyAuthenticator:
    def __init__(self, raw: str) -> None:
        self._entries: list[tuple[bytes, Principal]] = []
        for item in (part.strip() for part in raw.split(",") if part.strip()):
            pieces = item.split(":")
            if len(pieces) != 3 or not all(pieces):
                raise ValueError("SIS_API_KEYS entries must look like 'key:user_id:role'")
            key, user_id, role = pieces
            if role not in VALID_ROLES:
                raise ValueError(f"unknown role '{role}'")
            if len(key) < 16:
                raise ValueError("API keys must be at least 16 characters long")
            self._entries.append((_digest(key), Principal(user_id, role)))

    @property
    def configured(self) -> bool:
        return bool(self._entries)

    def authenticate(self, presented: str | None) -> Principal | None:
        if not self.configured:
            raise AuthNotConfiguredError("no API keys configured")
        if not presented:
            return None
        digest = _digest(presented)
        found: Principal | None = None
        for stored, principal in self._entries:  # constant-time compare, no early exit
            if hmac.compare_digest(stored, digest):
                found = principal
        return found
