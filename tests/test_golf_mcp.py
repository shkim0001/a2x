"""모의 골프 연습장 MCP: 예약 규칙, A2X 중계 권한, 원본 서버로 호출 사용자 전달."""

from datetime import datetime

import anyio
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from src.catalog.models import Asset
from src.converter.runtime import ConverterRuntime, Identity, upstream_headers
from src.monitoring.models import CallLog
from src.seed import GOLF_ASSET_NAME, GOLF_DEMO_USER, add_golf
from src.subscriptions.models import SystemSubscription
from src.tools.mock_master.golf import BAYS, KST, ReservationBook, golf

ME, OTHER = "lee@example.com", "kim@example.com"
NOW = datetime(2026, 11, 30, 13, 0, tzinfo=KST)


@pytest.fixture()
def book():
    return ReservationBook(now=lambda: NOW)


def test_search_excludes_past_and_full(book):
    slots = book.search(days=14)
    assert slots and all(1 <= s["remaining"] <= BAYS for s in slots)
    assert min(s["slot_id"] for s in slots) > "2026-11-30-1300"
    assert max(s["date"] for s in book.search(days=99)) <= "2026-12-13"
    assert book.search(date_from="2026-11-01", days=3) == []


def test_reserve_and_cancel_only_own(book):
    slot = book.search(date_from="2026-12-01")[0]
    made = book.reserve(ME, slot["slot_id"])
    assert [r["reservation_id"] for r in book.mine(ME)] == [made["reservation_id"]] and book.mine(OTHER) == []
    with pytest.raises(ToolError, match="하루에 한 건"):
        book.reserve(ME, slot["slot_id"])
    with pytest.raises(ToolError, match="내 예약에 없는"):
        book.cancel(OTHER, made["reservation_id"])
    assert book.cancel(ME, made["reservation_id"])["cancelled"] and book.mine(ME) == []


def test_reserve_rejects_bad_slots(book):
    for slot_id, message in (("2026-11-30-1200", "지난 시간"), ("2026-12-01-0300", "운영하지 않는"), ("내일", "형식"), ("2027-01-05-1900", "14일")):
        with pytest.raises(ToolError, match=message):
            book.reserve(ME, slot_id)


def test_slot_fills_up(book):
    slot = book.search(date_from="2026-12-01")[0]
    bays = {book.reserve(f"u{i}@example.com", slot["slot_id"])["bay"] for i in range(slot["remaining"])}
    assert len(bays) == slot["remaining"]  # 타석이 겹치지 않음
    with pytest.raises(ToolError, match="남은 타석"):
        book.reserve(ME, slot["slot_id"])


def test_upstream_headers():
    assert upstream_headers(None) == {}
    assert upstream_headers("t", ME) == {"Authorization": "Bearer t", "X-A2X-User": ME}


def test_add_golf_is_idempotent(seeded):
    assert add_golf(seeded) is False


def test_relay_enforces_tool_permission(seeded, session_factory):
    asset = seeded.query(Asset).filter(Asset.name == GOLF_ASSET_NAME).one()
    sub = seeded.query(SystemSubscription).filter_by(asset_id=asset.id).one()
    rt = ConverterRuntime(session_factory, enforce=True, upstream_tokens={}, mcp_targets={asset.endpoint: golf})
    who = Identity(GOLF_DEMO_USER, sub.id)

    ok = anyio.run(rt.call_tool, asset.id, "search_slots", {}, who)
    assert not ok.is_error
    denied = anyio.run(rt.call_tool, asset.id, "reserve_slot", {"slot_id": "2026-12-01-1900"}, who)
    assert denied.is_error and "reserve_slot 사용 권한이 없습니다" in denied.content[0].text
    seeded.expire_all()
    log = seeded.query(CallLog).order_by(CallLog.id.desc()).first()
    assert log.return_code == "403" and "X-A2X-User" not in log.request_headers
