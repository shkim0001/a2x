"""모의 사내 골프 연습장 예약 MCP 서버(가짜 데이터, 교육용). 8200의 /golf/mcp 로 띄운다.

호출 사용자는 A2X 중계가 붙이는 X-A2X-User 헤더로 구분한다. 모의 서버라 헤더를 그대로 믿으므로
실제 서비스로 바꿀 때는 중계와 서버 사이 인증이 필요하다.
예약은 메모리에만 두어 서버를 다시 띄우면 사라진다. 가격 · 요금 정보는 없다.
"""

from __future__ import annotations

import zlib
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

KST = timezone(timedelta(hours=9))
HOURS = (7, 12, 18, 19, 20)  # 시작 시각(1시간 단위)
BAYS = 3
MAX_DAYS = 14
WEEKDAYS = "월화수목금토일"
USER_HEADER = "x-a2x-user"


class ReservationBook:
    """타석 예약 규칙: 지난 시간 · 만석 · 같은 날 두 번 예약 불가, 본인 예약만 조회 · 취소."""

    def __init__(self, now=lambda: datetime.now(KST)):
        self.now = now
        self.reservations: dict[str, dict[str, str]] = {}  # 예약번호 → {user, slot_id, bay}
        self._seq = 0

    @staticmethod
    def _others(slot_id: str) -> int:
        """다른 사람이 이미 쓰는 타석 수(가짜, 같은 슬롯은 항상 같은 값)."""
        return zlib.crc32(slot_id.encode()) % (BAYS + 1)

    @staticmethod
    def _start(slot_id: str) -> datetime:
        try:
            start = datetime.strptime(slot_id, "%Y-%m-%d-%H%M").replace(tzinfo=KST)
        except ValueError:
            raise ToolError(f"시간대 번호 형식이 아닙니다(예: 2026-12-01-1900): {slot_id}") from None
        if start.hour not in HOURS or start.minute:
            raise ToolError(f"운영하지 않는 시간대입니다: {slot_id}")
        return start

    def _remaining(self, slot_id: str) -> int:
        mine = sum(1 for r in self.reservations.values() if r["slot_id"] == slot_id)
        return max(BAYS - self._others(slot_id) - mine, 0)

    @staticmethod
    def _describe(start: datetime) -> dict[str, str]:
        return {"date": start.date().isoformat(), "weekday": WEEKDAYS[start.weekday()],
                "start": f"{start.hour:02d}:00", "end": f"{start.hour + 1:02d}:00"}

    def search(self, date_from: str = "", days: int = 7) -> list[dict[str, Any]]:
        now = self.now()
        try:
            first = date.fromisoformat(date_from) if date_from else now.date()
        except ValueError:
            raise ToolError(f"날짜 형식이 아닙니다(YYYY-MM-DD): {date_from}") from None
        last = now.date() + timedelta(days=MAX_DAYS - 1)
        out = []
        for i in range(max(1, min(days, MAX_DAYS))):
            day = first + timedelta(days=i)
            if day < now.date() or day > last:
                continue
            for hour in HOURS:
                start = datetime.combine(day, time(hour), KST)
                slot_id = start.strftime("%Y-%m-%d-%H%M")
                remaining = self._remaining(slot_id)
                if start > now and remaining:
                    out.append({"slot_id": slot_id, **self._describe(start), "remaining": remaining})
        return out

    def _view(self, number: str) -> dict[str, Any]:
        r = self.reservations[number]
        return {"reservation_id": number, "slot_id": r["slot_id"], "bay": r["bay"], **self._describe(self._start(r["slot_id"]))}

    def mine(self, user: str) -> list[dict[str, Any]]:
        numbers = [n for n, r in self.reservations.items() if r["user"] == user and self._start(r["slot_id"]) > self.now()]
        return [self._view(n) for n in sorted(numbers, key=lambda n: self.reservations[n]["slot_id"])]

    def reserve(self, user: str, slot_id: str) -> dict[str, Any]:
        start, now = self._start(slot_id), self.now()
        if start <= now:
            raise ToolError("지난 시간은 예약할 수 없습니다.")
        if start.date() > now.date() + timedelta(days=MAX_DAYS - 1):
            raise ToolError(f"오늘부터 {MAX_DAYS}일 안의 시간만 예약할 수 있습니다.")
        if any(r["user"] == user and r["slot_id"][:10] == slot_id[:10] for r in self.reservations.values()):
            raise ToolError("하루에 한 건만 예약할 수 있습니다.")
        if not self._remaining(slot_id):
            raise ToolError("남은 타석이 없습니다.")
        taken = {r["bay"] for r in self.reservations.values() if r["slot_id"] == slot_id}
        bay = next(f"{n}번" for n in range(self._others(slot_id) + 1, BAYS + 1) if f"{n}번" not in taken)
        self._seq += 1
        number = f"G-{self._seq:04d}"
        self.reservations[number] = {"user": user, "slot_id": slot_id, "bay": bay}
        return self._view(number)

    def cancel(self, user: str, reservation_id: str) -> dict[str, Any]:
        r = self.reservations.get(reservation_id)
        if r is None or r["user"] != user:  # 남의 예약은 있는지도 알려 주지 않는다
            raise ToolError(f"내 예약에 없는 번호입니다: {reservation_id}")
        if self._start(r["slot_id"]) <= self.now():
            raise ToolError("이미 시작한 예약은 취소할 수 없습니다.")
        view = self._view(reservation_id)
        del self.reservations[reservation_id]
        return {**view, "cancelled": True}


book = ReservationBook()
golf = MCPServer(name="golf", version="0.1.0", description="사내 골프 연습장 예약(모의): 빈 타석 조회 · 내 예약 · 예약 · 취소")

READ = ToolAnnotations(readOnlyHint=True)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=True)


def _user(ctx: Context) -> str:
    user = ((ctx.headers or {}).get(USER_HEADER) or "").strip().lower()
    if not user:
        raise ToolError("호출 사용자를 알 수 없습니다. A2X 중계를 통해 호출하세요.")
    return user


@golf.tool(annotations=READ)
def search_slots(date_from: str = "", days: int = 7) -> list[dict[str, Any]]:
    """연습장의 예약 가능한 시간대와 남은 타석. date_from(YYYY-MM-DD, 비우면 오늘)부터 days일(최대 14)."""
    return book.search(date_from, days)


@golf.tool(annotations=READ)
def get_my_reservations(ctx: Context) -> list[dict[str, Any]]:
    """호출 사용자의 앞으로 남은 예약."""
    return book.mine(_user(ctx))


@golf.tool(annotations=WRITE)
def reserve_slot(slot_id: str, ctx: Context) -> dict[str, Any]:
    """시간대 번호(search_slots의 slot_id)로 타석 하나를 예약한다."""
    return book.reserve(_user(ctx), slot_id)


@golf.tool(annotations=WRITE)
def cancel_reservation(reservation_id: str, ctx: Context) -> dict[str, Any]:
    """내 예약을 취소한다."""
    return book.cancel(_user(ctx), reservation_id)
