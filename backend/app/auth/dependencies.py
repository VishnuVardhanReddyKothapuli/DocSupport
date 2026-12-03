import logging
from typing import Optional
from fastapi import Header, HTTPException, status
import jwt
from app.config import settings
from app.auth.jwks import get_public_key_for_kid

logger = logging.getLogger(__name__)


def _demo_auth_allowed() -> bool:
    return settings.ENVIRONMENT in ("development", "test") and settings.ALLOW_DEMO_AUTH


async def get_current_user(
    authorization: Optional[str] = Header(None, alias="Authorization"),
    x_demo_user: Optional[str] = Header(None, alias="X-Demo-User"),
) -> str:
    """
    Validates Clerk JWT and returns user_id (the sub claim).
    Demo auth (X-Demo-User or unauthenticated fallback) is strictly gated to
    ENVIRONMENT in ('development', 'test') AND ALLOW_DEMO_AUTH=True.
    """
    if not authorization:
        if _demo_auth_allowed():
            return x_demo_user.strip() if x_demo_user and x_demo_user.strip() else "user_enterprise_demo"
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authorization header missing",
        )

    parts = authorization.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authorization format. Must be 'Bearer <token>'",
        )

    token = parts[1]

    try:
        unverified_header = jwt.get_unverified_header(token)
        kid = unverified_header.get("kid")
        if not kid:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token header missing 'kid'",
            )

        public_key = await get_public_key_for_kid(kid)
        if not public_key:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired authentication key",
            )

        payload = jwt.decode(
            token,
            key=public_key,
            algorithms=["RS256"],
            options={"verify_exp": True, "verify_aud": False},
        )
        user_id = payload.get("sub")
        if not user_id:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token missing subject (sub)",
            )
        return str(user_id)

    except HTTPException:
        raise
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has expired",
        )
    except jwt.InvalidTokenError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid token: {str(e)}",
        )
    except Exception as e:
        logger.error(f"Authentication error: {e}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication failed",
        )
