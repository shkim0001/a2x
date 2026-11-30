"""Supervisor 의도 판단(LLM): 대화 기록 · 화면 문맥 · 질문으로 업무 Agent를 고르고, 이어지는 질문을 완전한 문장으로 다시 쓴다.

결과 형식은 구조화 출력 스키마로 강제하고, 값 검증(라우트 이름 · 확신도)은 코드가 한다.
LLM이 없거나 실패하면 None을 돌려주고, 호출부(supervisor.decide)가 규칙 라우팅으로 대신한다.
"""

from __future__ import annotations

from dataclasses import dataclass

from src.agents.prompts import ROUTER_SYSTEM
from src.shared.llm import LLMClient, LLMUnavailable

ROUTES = ("consult", "automation", "devsupport", "error")
CONFIDENCE = ("high", "medium", "low")
HISTORY_TURNS = 6  # 의도 판단에 넣는 최근 턴 수
TURN_CHARS = 600  # 턴 하나에서 넣는 최대 글자 수(긴 답변은 앞부분만)

SCHEMA = {
    "type": "object",
    "properties": {
        "route": {"type": "string", "enum": list(ROUTES)},
        "confidence": {"type": "string", "enum": list(CONFIDENCE)},
        "standalone_question": {"type": "string"},
        "reason": {"type": "string"},
    },
    "required": ["route", "confidence", "standalone_question", "reason"],
    "additionalProperties": False,
}

PAGE_LABEL = {
    "publish": "API 등록", "mcp-register": "MCP 등록", "catalog": "카탈로그", "systems": "시스템 관리", "convert": "API → MCP 변환",
    "usage-api": "API 사용내역", "usage-mcp": "MCP 사용내역", "stats": "통계", "subscriptions": "구독", "my-permissions": "내 권한",
}


@dataclass
class Intent:
    route: str
    confidence: str
    standalone: str
    reason: str
    model: str


def build_input(message: str, history: list[dict[str, str]] | None, page: str | None, asset_id: int | None, transaction_id: str | None) -> str:
    lines: list[str] = []
    turns = [t for t in (history or []) if t.get("content")][-HISTORY_TURNS:]
    if turns:
        lines.append("<대화 기록>")
        for t in turns:
            who = "사용자" if t.get("role") == "user" else "Agent"
            text = " ".join(str(t["content"]).split())
            lines.append(f"{who}: {text[:TURN_CHARS]}{'…' if len(text) > TURN_CHARS else ''}")
        lines.append("</대화 기록>")
    screen = [f"메뉴: {PAGE_LABEL.get(page, page)}" if page else "", f"선택한 자산 #{asset_id}" if asset_id else "",
              f"선택한 트랜잭션 {transaction_id}" if transaction_id else ""]
    if any(screen):
        lines.append("<화면> " + " · ".join(s for s in screen if s) + " </화면>")
    lines.append(f"<질문>{message}</질문>")
    return "\n".join(lines)


def classify(llm: LLMClient, message: str, history: list[dict[str, str]] | None = None, page: str | None = None,
             asset_id: int | None = None, transaction_id: str | None = None) -> Intent | None:
    """동기 함수(LLM 호출) — 비동기 노드에서는 스레드로 부른다."""
    if llm is None or not getattr(llm, "available", False):
        return None
    content = build_input(message, history, page, asset_id, transaction_id)
    try:
        data, r = llm.complete_json([{"role": "user", "content": content}], SCHEMA, system=ROUTER_SYSTEM, max_tokens=400, label="의도 판단")
    except LLMUnavailable:
        return None
    except Exception:  # noqa: BLE001 - 분류 실패는 규칙 라우팅으로 대신한다(요청 자체를 실패시키지 않음)
        return None
    route, conf = data.get("route"), data.get("confidence")
    if route not in ROUTES or conf not in CONFIDENCE:
        return None
    standalone = " ".join(str(data.get("standalone_question") or "").split())[:2000] or message
    return Intent(route=route, confidence=conf, standalone=standalone, reason=str(data.get("reason") or "")[:60], model=r.model)
