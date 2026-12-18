"""Very small access control for staff endpoints.

Customer endpoints are open in this course project (no login), which is a known
simplification written in the README. Support and admin endpoints need the
X-Api-Key header. A real system would use OAuth2/JWT tokens instead.
"""

import secrets

from fastapi import Header, HTTPException

from app.config import settings


def _keys() -> dict[str, str]:
    return {"admin": settings.admin_api_key, "support": settings.support_api_key}


def require_staff(*roles: str):
    def dependency(x_api_key: str = Header(default="")) -> str:
        for role in roles:
            if secrets.compare_digest(x_api_key, _keys()[role]):
                return role  # used as the "who" in the audit log
        raise HTTPException(status_code=401, detail="Missing or wrong X-Api-Key header")

    return dependency
