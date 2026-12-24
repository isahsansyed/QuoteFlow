"""Super-admin skeleton: account metadata only (decision #17).

Admin sees accounts, plans, status, and email addresses — never
private Gmail/Calendar content; no such path exists here.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select

from app.api.deps import db_session, require_super_admin
from app.api.responses import envelope
from app.db.models import User

router = APIRouter(tags=["admin"])


@router.get("/admin/users")
def list_users(
    request: Request,
    _admin: Annotated[User, Depends(require_super_admin)],
) -> JSONResponse:
    """Every account's metadata, including soft-deleted (restore view)."""
    with db_session(request) as session:
        users = session.scalars(select(User).order_by(User.created_at)).all()
        view = [
            {
                "id": user.id,
                "email": user.email,
                "role": user.role,
                "plan": user.plan,
                "is_active": user.is_active,
                "deleted_at": (
                    user.deleted_at.isoformat() if user.deleted_at else None
                ),
                "created_at": user.created_at.isoformat(),
            }
            for user in users
        ]
    return envelope(view)
