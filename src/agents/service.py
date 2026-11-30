"""A2X Agent 채팅 서비스: 로그인 사용자로 그래프를 실행하고 감사 로그를 남긴다.

감사 로그에는 질문 요약(가린 앞부분) · 라우팅 결과 · 사용 Tool · 답한 모델 · 가드레일 표시만 남기고 답변 원문은 남기지 않는다.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from typing import AsyncIterator, Callable

from sqlalchemy.orm import Session

from src.agents import guard
from src.agents.graph import chat, Deps
from src.agents.state import UserCtx
from src.audit.repository import AuditRepository
from src.auth.models import User
from src.knowledge.store import get_store, VectorStore
from src.shared import stream
from src.shared.llm import get_llm, LLMClient
from src.systems.access import effective_role
from src.systems.repository import SystemRepository
from src.tools.master_client import MasterClient
from src.tools.portal import PortalTools

SUMMARY_LEN = 60
log = logging.getLogger("a2x.agent")


@dataclass
class AgentRuntime:
    """요청과 무관한 공용 의존성(테스트에서 바꿔 끼운다)."""

    llm: LLMClient
    store: Callable[[], VectorStore]
    master: MasterClient
    irp: MasterClient | None = None  # 비우면 설정의 IRP_MCP_URL
    dcm: MasterClient | None = None  # 비우면 설정의 DCM_MCP_URL


def default_runtime() -> AgentRuntime:
    return AgentRuntime(llm=get_llm(), store=get_store, master=MasterClient())


def user_ctx(db: Session, user: User) -> UserCtx:
    return UserCtx(id=user.id, name=user.name, email=user.email, role=effective_role(db, user), managed_system_ids=sorted(SystemRepository(db).managed_ids(user.id)))


async def run_chat(db: Session, user: User, runtime: AgentRuntime, message: str, page: str | None = None, asset_id: int | None = None,
                   transaction_id: str | None = None, history: list[dict[str, str]] | None = None) -> dict:
    deps = Deps(portal=PortalTools(db, user), user=user_ctx(db, user), llm=runtime.llm, store=runtime.store, master=runtime.master,
                irp=runtime.irp, dcm=runtime.dcm)
    state = await chat(deps, message, page=page, asset_id=asset_id, transaction_id=transaction_id, history=history)
    r = state["result"]
    summary, _ = guard.mask_text(message[:SUMMARY_LEN])
    AuditRepository(db).record(user.id, "agent.chat", "agent", state["route"], {
        "question": summary + ("…" if len(message) > SUMMARY_LEN else ""), "page": page, "route": state["route"], "rule": state["rule"],
        "tools": r.used_tools, "llm": r.used_llm, "guard": state.get("guard_notes", []),
    })
    return {
        "route": state["route"], "rule": state["rule"], "answer": r.answer, "sources": r.sources, "form_suggestion": r.form_suggestion,
        "actions": r.actions, "used_llm": r.used_llm, "guard_notes": state.get("guard_notes", []), "trace": state.get("trace", []),
    }


# ---------- 스트리밍(SSE) ----------

HOLD_BACK = 24  # 답변 끝부분은 잠시 붙잡아 둔다: 토큰 · 카드번호가 조각나 아직 가림 규칙에 안 걸린 앞부분이 새지 않게


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


async def run_chat_stream(db: Session, user: User, runtime: AgentRuntime, message: str, **kw) -> AsyncIterator[str]:
    """run_chat과 같은 일을 하면서 진행 상황을 SSE로 흘려 보낸다.

    이벤트: step(실행 흐름 한 단계) · answer(지금까지의 답변, 가림 적용) · done(최종 결과 = /chat 응답과 같은 형식) · error
    답변 글자는 LLM이 쓰는 대로 보내되 가드레일 가림(mask_text)을 거치고, 최종 답변은 done이 post_guard 결과로 바꿔 놓는다.
    """
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[tuple[str, dict]] = asyncio.Queue()

    def sink(event: str, data: dict) -> None:  # 작업 스레드(LLM 호출)에서도 불린다
        loop.call_soon_threadsafe(queue.put_nowait, (event, data))

    async def work() -> dict:
        with stream.emitting(sink):
            return await run_chat(db, user, runtime, message, **kw)

    task = asyncio.create_task(work())
    raw, sent = "", ""

    def answer_event(final: bool = False) -> str | None:
        nonlocal sent
        visible, _ = guard.mask_text(raw if final else raw[:-HOLD_BACK] if len(raw) > HOLD_BACK else "")
        if visible == sent:
            return None
        sent = visible
        return sse("answer", {"text": visible})

    try:
        while True:
            getter = asyncio.ensure_future(queue.get())
            done, _ = await asyncio.wait({getter, task}, return_when=asyncio.FIRST_COMPLETED)
            if getter not in done:
                getter.cancel()
                break
            event, data = getter.result()
            if event == "step":
                yield sse("step", data)
            elif event == "delta":
                raw += data.get("text", "")
                if out := answer_event():
                    yield out
            elif event == "reset":  # 다음 모델로 넘어가 처음부터 다시 쓴다
                raw = ""
                yield sse("answer", {"text": ""})
                sent = ""
        while not queue.empty():  # 끝나기 직전에 쌓인 단계
            event, data = queue.get_nowait()
            if event == "step":
                yield sse("step", data)
        try:
            out = task.result()
        except Exception:  # noqa: BLE001 - 화면에는 일반 오류만 알린다(자세한 내용은 서버 로그)
            log.exception("Agent 스트리밍 처리 실패")
            yield sse("error", {"detail": "요청을 처리하지 못했습니다. 다시 시도해 주세요."})
            return
        yield sse("done", out)
    finally:
        if not task.done():  # 화면이 연결을 끊었다
            task.cancel()
