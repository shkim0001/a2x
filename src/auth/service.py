"""자체 가입 · 로그인 · 로그아웃 · 세션 확인.

인증 방식을 사내 IdP로 바꿔도 이 서비스의 resolve_session / 사용자 모델은 그대로 쓴다.
"""

import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from src.audit.repository import AuditRepository
from src.auth.models import AuthProvider, AuthSession, Role, User
from src.auth.repository import UserRepository
from src.auth.security import BCRYPT_MAX_BYTES, DUMMY_HASH, hash_password, hash_token, new_token, verify_password
from src.shared.config import dev_role_switch_enabled, settings
from src.shared.errors import Conflict, Forbidden, Invalid, NotFound, Unauthorized

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD = 8


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime) -> datetime:
    # SQLite는 시간대 정보를 버리므로 UTC로 간주한다
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def validate_signup(email: str, name: str, password: str) -> tuple[str, str]:
    email = email.strip().lower()
    name = name.strip()
    if not EMAIL_RE.match(email):
        raise Invalid("이메일 형식이 올바르지 않습니다.", "invalid_email")
    if not name:
        raise Invalid("이름을 입력하세요.", "invalid_name")
    if len(password) < MIN_PASSWORD:
        raise Invalid(f"비밀번호는 {MIN_PASSWORD}자 이상이어야 합니다.", "weak_password")
    if len(password.encode("utf-8")) > BCRYPT_MAX_BYTES:
        raise Invalid(f"비밀번호는 {BCRYPT_MAX_BYTES}바이트 이하여야 합니다.", "password_too_long")
    if not (re.search(r"[A-Za-z]", password) and re.search(r"\d", password)):
        raise Invalid("비밀번호에 영문과 숫자를 함께 넣어 주세요.", "weak_password")
    return email, name


def signup(db: Session, email: str, name: str, password: str) -> User:
    """즉시 가입. 새 사용자는 일반 사용자이며, 시스템 담당자로 지정되면 담당자 역할이 된다."""
    email, name = validate_signup(email, name, password)
    users = UserRepository(db)
    if users.get_by_email(email):
        raise Conflict("이미 가입된 이메일입니다.", "email_taken")
    user = users.add(User(email=email, name=name, role=Role.USER, auth_provider=AuthProvider.LOCAL, password_hash=hash_password(password)))
    AuditRepository(db).record(user.id, "user.signup", "user", user.id)
    return user


def authenticate(db: Session, email: str, password: str) -> User:
    user = UserRepository(db).get_by_email(email)
    if user is None or not user.is_active or not user.password_hash:
        verify_password(password, DUMMY_HASH)  # 시간 차로 계정 존재 여부가 드러나지 않게
        raise Unauthorized("이메일 또는 비밀번호가 올바르지 않습니다.", "invalid_credentials")
    if not verify_password(password, user.password_hash):
        raise Unauthorized("이메일 또는 비밀번호가 올바르지 않습니다.", "invalid_credentials")
    return user


def create_session(db: Session, user: User, user_agent: str = "") -> tuple[str, AuthSession]:
    token = new_token()
    s = AuthSession(
        token_hash=hash_token(token),
        user_id=user.id,
        expires_at=_now() + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
        user_agent=user_agent[:300],
    )
    db.add(s)
    db.flush()
    AuditRepository(db).record(user.id, "user.login", "user", user.id)
    return token, s


def resolve_session(db: Session, token: str | None) -> User | None:
    if not token:
        return None
    s = db.scalar(select(AuthSession).where(AuthSession.token_hash == hash_token(token)))
    if s is None or _aware(s.expires_at) <= _now() or not s.user.is_active:
        return None
    return s.user


def logout(db: Session, token: str | None) -> None:
    if token:
        db.execute(delete(AuthSession).where(AuthSession.token_hash == hash_token(token)))


def purge_expired(db: Session) -> int:
    return db.execute(delete(AuthSession).where(AuthSession.expires_at <= _now())).rowcount or 0


def switch_role_dev(db: Session, user: User, role: Role) -> User:
    """개발용 권한 스위치: 로그인한 사용자가 admin ↔ 일반을 바꾼다. 개발 환경에서만 허용(운영에서는 403).
    시스템 담당자는 저장하는 역할이 아니라 담당 시스템 유무로 계산되므로 스위치 대상이 아니다.
    """
    if not dev_role_switch_enabled():
        raise Forbidden("권한 스위치는 개발 환경에서만 쓸 수 있습니다.", "dev_only")
    before = user.role
    user.role = role
    AuditRepository(db).record(user.id, "user.role.dev_switch", "user", user.id, {"from": before.value, "to": role.value})
    db.flush()
    return user


def search_users(db: Session, user: User, q: str | None, limit: int = 20) -> list[User]:
    """담당자 지정용 사용자 검색(이름 · 이메일만). 누구나 시스템을 등록하며 추가 담당자를 고르므로 로그인한 사용자 모두에게 연다."""
    return UserRepository(db).search(q, limit)


# ---------- 사용자 관리 (admin) ----------


def _utc(dt: datetime | None) -> datetime | None:
    """SQLite는 시간대 없이 돌려준다 — 저장 규칙(UTC)대로 붙여서 내보낸다(화면이 KST로 바꿔 보여 줌)."""
    return dt.replace(tzinfo=timezone.utc) if dt is not None and dt.tzinfo is None else dt


def _admin_row(user: User, me: User, managed: dict[int, int], logins: dict[int, datetime]) -> dict:
    return {
        "id": user.id, "name": user.name, "email": user.email, "role": user.role.value, "auth_provider": user.auth_provider.value,
        "is_active": user.is_active, "created_at": _utc(user.created_at), "managed_systems": managed.get(user.id, 0),
        "last_login_at": _utc(logins.get(user.id)), "is_me": user.id == me.id,
    }


def list_users_admin(db: Session, admin: User, q: str | None, role: Role | None, page: int, size: int) -> dict:
    """사용자 관리 목록(admin만). 담당 시스템 수 · 마지막 로그인을 함께 돌려준다."""
    from src.systems.repository import SystemRepository  # 도메인 방향: auth ← systems (호출 시점 import)

    if admin.role != Role.ADMIN:
        raise Forbidden("admin만 사용자를 관리할 수 있습니다.", "admin_only")
    repo = UserRepository(db)
    users, total = repo.admin_page(q, role, (page - 1) * size, size)
    ids = [u.id for u in users]
    managed, logins = SystemRepository(db).manager_counts(ids), repo.last_logins(ids)
    return {"items": [_admin_row(u, admin, managed, logins) for u in users], "total": total, "admins": repo.count_admins()}


def change_role(db: Session, admin: User, user_id: int, role: Role) -> dict:
    """admin이 다른 사용자의 역할을 바꾼다(일반 ↔ admin). 감사 로그를 남긴다.

    - 자기 자신의 admin은 내릴 수 없다(실수로 관리 권한을 잃지 않게).
    - 사용 중인 마지막 admin은 내릴 수 없다.
    - 사용 중지된 사용자는 admin으로 올릴 수 없다.
    바뀐 역할은 다음 요청부터 바로 적용된다(요청마다 사용자를 다시 읽는다).
    """
    from src.systems.repository import SystemRepository

    if admin.role != Role.ADMIN:
        raise Forbidden("admin만 사용자 권한을 바꿀 수 있습니다.", "admin_only")
    repo = UserRepository(db)
    target = repo.get(user_id)
    if target is None:
        raise NotFound("사용자를 찾을 수 없습니다.", "user_not_found")
    before = target.role
    if before != role:
        if role == Role.USER and target.id == admin.id:
            raise Invalid("자기 자신의 admin 권한은 내릴 수 없습니다. 다른 admin에게 요청하세요.", "self_demote")
        if role == Role.USER and target.is_active and repo.count_admins() <= 1:
            raise Conflict("마지막 admin은 내릴 수 없습니다. 먼저 다른 사용자를 admin으로 올리세요.", "last_admin")
        if role == Role.ADMIN and not target.is_active:
            raise Invalid("사용 중지된 사용자는 admin으로 올릴 수 없습니다.", "inactive_user")
        target.role = role
        AuditRepository(db).record(admin.id, "user.role.change", "user", target.id, {"from": before.value, "to": role.value})
        db.flush()
    managed, logins = SystemRepository(db).manager_counts([target.id]), repo.last_logins([target.id])
    return _admin_row(target, admin, managed, logins)
