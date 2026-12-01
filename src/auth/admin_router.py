"""사용자 관리 API(admin): 사용자 목록 · 역할 바꾸기(일반 ↔ admin). 규칙은 auth.service에 있다."""

from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from src.auth import service
from src.auth.deps import require_admin
from src.auth.models import Role, User
from src.auth.schemas import AdminUserOut, AdminUserPage, RoleChangeIn
from src.shared.db.session import get_db

router = APIRouter(prefix="/admin/users", tags=["admin-users"])


@router.get("", response_model=AdminUserPage)
def list_users(q: str | None = Query(default=None, max_length=100), role: Literal["USER", "ADMIN"] | None = None,
               page: int = Query(default=1, ge=1), size: int = Query(default=20, ge=1, le=100),
               admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return service.list_users_admin(db, admin, q, Role(role) if role else None, page, size)


@router.put("/{user_id}/role", response_model=AdminUserOut)
def change_role(user_id: int, body: RoleChangeIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    out = service.change_role(db, admin, user_id, Role(body.role))
    db.commit()
    return out
