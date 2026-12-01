"""관리 › 사용자 관리(admin): 목록 · 일반 ↔ admin 역할 바꾸기 규칙 · 감사 로그."""

import pytest

from src.audit.models import AuditLog
from src.auth import service
from src.auth.models import Role, User
from src.shared.errors import Conflict

URL = "/api/v1/admin/users"


def uid(db, email):
    return db.query(User).filter(User.email == email).one().id


def test_only_admin_can_list_or_change(client, as_user, db):
    for email in ("kim@example.com", "hong@example.com"):
        h = as_user(email)
        assert client.get(URL, headers=h).status_code == 403
        assert client.put(f"{URL}/{uid(db, 'lee@example.com')}/role", json={"role": "ADMIN"}, headers=h).status_code == 403
    assert client.get(URL).status_code == 401


def test_list_shows_admins_first_with_counts_and_filters(client, as_user):
    h = as_user("admin@example.com")
    body = client.get(URL, headers=h).json()
    items = body["items"]
    assert body["total"] >= 4 and body["admins"] >= 1 and items[0]["role"] == "ADMIN"
    me = next(u for u in items if u["email"] == "admin@example.com")
    assert me["is_me"] and me["last_login_at"] is not None  # 방금 로그인
    hong = next(u for u in client.get(URL, params={"q": "hong@"}, headers=h).json()["items"])
    assert hong["role"] == "USER" and hong["managed_systems"] >= 1 and not hong["is_me"]
    admins = client.get(URL, params={"role": "ADMIN"}, headers=h).json()
    assert admins["total"] == body["admins"] and all(u["role"] == "ADMIN" for u in admins["items"])
    page = client.get(URL, params={"size": 2, "page": 2}, headers=h).json()
    assert len(page["items"]) == 2 and page["total"] == body["total"]


def test_promote_takes_effect_immediately_and_is_audited(client, as_user, db):
    h = as_user("admin@example.com")
    kim = uid(db, "kim@example.com")
    r = client.put(f"{URL}/{kim}/role", json={"role": "ADMIN"}, headers=h)
    assert r.status_code == 200 and r.json()["role"] == "ADMIN"
    hk = as_user("kim@example.com")
    assert client.get("/api/v1/auth/me", headers=hk).json()["effective_role"] == "ADMIN"
    assert client.get(URL, headers=hk).status_code == 200  # 이제 사용자 관리 화면을 쓸 수 있다
    log = db.query(AuditLog).filter(AuditLog.action == "user.role.change", AuditLog.target_id == str(kim)).one()
    assert log.detail == {"from": "USER", "to": "ADMIN"} and log.actor_id == uid(db, "admin@example.com")

    # 같은 역할로 다시 바꾸면 변화 없음(감사 로그도 그대로)
    assert client.put(f"{URL}/{kim}/role", json={"role": "ADMIN"}, headers=h).status_code == 200
    assert db.query(AuditLog).filter(AuditLog.action == "user.role.change").count() == 1

    # 다시 일반으로
    r = client.put(f"{URL}/{kim}/role", json={"role": "USER"}, headers=h)
    assert r.json()["role"] == "USER" and client.get(URL, headers=hk).status_code == 403


def test_cannot_demote_self(client, as_user, db):
    h = as_user("admin@example.com")
    r = client.put(f"{URL}/{uid(db, 'admin@example.com')}/role", json={"role": "USER"}, headers=h)
    assert r.status_code == 422 and r.json()["code"] == "self_demote"


def test_cannot_promote_inactive_or_unknown(client, as_user, db):
    lee = db.query(User).filter(User.email == "lee@example.com").one()
    lee.is_active = False
    db.commit()
    h = as_user("admin@example.com")
    r = client.put(f"{URL}/{lee.id}/role", json={"role": "ADMIN"}, headers=h)
    assert r.status_code == 422 and r.json()["code"] == "inactive_user"
    assert client.put(f"{URL}/999999/role", json={"role": "ADMIN"}, headers=h).status_code == 404
    assert client.put(f"{URL}/{lee.id}/role", json={"role": "MANAGER"}, headers=h).status_code == 422  # 저장 역할은 USER · ADMIN뿐


def test_last_active_admin_cannot_be_demoted(db):
    # 화면에서는 '자기 자신' 규칙이 먼저 막지만, 사용 중인 admin이 한 명뿐이면 서비스가 한 번 더 막는다
    admin = User(email="solo-admin@example.com", name="혼자 admin", role=Role.ADMIN, is_active=False)
    kim = User(email="only-active-admin@example.com", name="남은 admin", role=Role.USER)
    db.add_all([admin, kim])
    db.flush()
    for u in db.query(User).filter(User.role == Role.ADMIN, User.id != admin.id):
        u.role = Role.USER
    kim.role = Role.ADMIN  # 남은 사용 중 admin은 kim 한 명(admin은 사용 중지)
    db.flush()
    with pytest.raises(Conflict) as e:
        service.change_role(db, admin, kim.id, Role.USER)
    assert e.value.code == "last_admin"
