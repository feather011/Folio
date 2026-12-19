from dataclasses import dataclass, field
from os import getenv
from secrets import compare_digest
from typing import Annotated
from uuid import UUID

from fastapi import HTTPException, Request, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class LocalWorkspaceAuth:
    owner_id: UUID
    token: str = field(repr=False)

    @classmethod
    def from_environment(cls) -> "LocalWorkspaceAuth | None":
        if getenv("FOLIO_AUTH_MODE") != "local-development":
            return None

        token = getenv("FOLIO_LOCAL_ACCESS_TOKEN", "")
        if not token or any(character.isspace() for character in token):
            raise ValueError("Local development requires a nonempty FOLIO_LOCAL_ACCESS_TOKEN without whitespace")
        try:
            owner_id = UUID(getenv("FOLIO_LOCAL_OWNER_ID", ""))
        except ValueError:
            raise ValueError("Local development requires a UUID in FOLIO_LOCAL_OWNER_ID") from None
        return cls(owner_id, token)


def workspace_owner_dependency(local_auth: LocalWorkspaceAuth | None):
    def require_owner(
        request: Request,
        credentials: Annotated[HTTPAuthorizationCredentials | None, Security(bearer)],
    ) -> UUID:
        if (
            local_auth is not None
            and request.client is not None
            and request.client.host in ("127.0.0.1", "::1")
            and credentials is not None
            and compare_digest(credentials.credentials.encode(), local_auth.token.encode())
        ):
            return local_auth.owner_id
        raise HTTPException(status_code=401, detail="需要有效的本机开发令牌。", headers={"WWW-Authenticate": "Bearer"})

    return require_owner
