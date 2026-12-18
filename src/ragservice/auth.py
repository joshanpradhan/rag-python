"""API-key authentication. Keys are stored only as SHA-256 hashes.

In a company you would usually put SSO (OIDC/SAML) in front and read the user's groups from the
token; `Principal` is the only thing the rest of the service needs, so that swap is local to this file.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass
from pathlib import Path

from ragservice.store import ALL_GROUPS


@dataclass(frozen=True)
class Principal:
    name: str
    groups: tuple[str, ...]
    role: str = "user"  # user | admin

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    @property
    def search_groups(self) -> list[str]:
        return [ALL_GROUPS] if self.is_admin else list(self.groups)


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


class ApiKeyAuth:
    def __init__(self, path: str):
        self.path = Path(path)
        self._keys: list[dict] = json.loads(self.path.read_text()) if self.path.exists() else []

    def authenticate(self, key: str | None) -> Principal | None:
        if not key:
            return None
        digest = hash_key(key)
        for entry in self._keys:
            if hmac.compare_digest(entry["key_sha256"], digest):
                return Principal(entry["name"], tuple(entry.get("groups", [])), entry.get("role", "user"))
        return None

    def create_key(self, name: str, groups: list[str], role: str = "user") -> str:
        key = "rag_" + secrets.token_urlsafe(32)
        self._keys = [k for k in self._keys if k["name"] != name]
        self._keys.append({"name": name, "key_sha256": hash_key(key), "groups": groups, "role": role})
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self._keys, indent=2))
        return key
