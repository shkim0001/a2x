"""인증 도메인 저장소."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import case, func, or_, select

from src.auth.models import AuthSession, Role, User
from src.shared.db.repository import Repository, _like


class UserRepository(Repository[User]):
    model = User

    def get_by_email(self, email: str) -> User | None:
        return self.session.scalar(select(User).where(User.email == email.lower().strip()))

    def get_by_google_sub(self, sub: str) -> User | None:
        return self.session.scalar(select(User).where(User.google_sub == sub))

    def search(self, q: str | None = None, limit: int = 20) -> list[User]:
        """사용 중인 사용자를 이름 · 이메일로 찾는다(이름순)."""
        stmt = select(User).where(User.is_active.is_(True))
        if q and q.strip():
            stmt = stmt.where(or_(User.name.ilike(_like(q)), User.email.ilike(_like(q))))
        return [*self.session.scalars(stmt.order_by(User.name, User.email).limit(limit))]

    def admin_page(self, q: str | None, role: Role | None, offset: int, limit: int) -> tuple[list[User], int]:
        """사용자 관리(admin): 이름 · 이메일 검색, 역할 필터. admin 먼저, 그다음 이름순."""
        stmt = select(User)
        if q and q.strip():
            stmt = stmt.where(or_(User.name.ilike(_like(q)), User.email.ilike(_like(q))))
        if role is not None:
            stmt = stmt.where(User.role == role)
        total = self.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        order = (case((User.role == Role.ADMIN, 0), else_=1), User.name, User.email)
        return [*self.session.scalars(stmt.order_by(*order).offset(offset).limit(limit))], total

    def count_admins(self, active_only: bool = True) -> int:
        stmt = select(func.count()).select_from(User).where(User.role == Role.ADMIN)
        if active_only:
            stmt = stmt.where(User.is_active.is_(True))
        return self.session.scalar(stmt) or 0

    def last_logins(self, user_ids: list[int]) -> dict[int, datetime]:
        """사용자별 마지막 로그인(세션 생성) 시각."""
        if not user_ids:
            return {}
        rows = self.session.execute(select(AuthSession.user_id, func.max(AuthSession.created_at)).where(AuthSession.user_id.in_(user_ids)).group_by(AuthSession.user_id))
        return {uid: at for uid, at in rows}
