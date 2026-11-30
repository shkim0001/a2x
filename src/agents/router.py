"""A2X Agent 채팅 API (AGENTS.md 7절): /chat(한 번에) · /chat/stream(SSE). 대화 기록은 서버에 저장하지 않고, 화면이 최근 턴을 history로 보낸다."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from src.agents import service as svc
from src.agents.schemas import ChatContext, ChatIn, ChatOut, Turn
from src.auth.deps import current_user
from src.auth.models import User
from src.shared.db.session import get_db

router = APIRouter(prefix="/agent", tags=["agent"])


def get_runtime() -> svc.AgentRuntime:
    return svc.default_runtime()


@router.post("/chat", response_model=ChatOut)
async def chat(body: ChatIn, user: User = Depends(current_user), db: Session = Depends(get_db), runtime: svc.AgentRuntime = Depends(get_runtime)):
    out = await svc.run_chat(
        db, user, runtime, body.message.strip(), page=body.context.page, asset_id=body.context.asset_id,
        transaction_id=body.context.transaction_id, history=[t.model_dump() for t in body.history],
    )
    db.commit()  # 감사 로그
    return out


@router.post("/chat/stream")
async def chat_stream(body: ChatIn, user: User = Depends(current_user), db: Session = Depends(get_db), runtime: svc.AgentRuntime = Depends(get_runtime)):
    """/chat과 같은 처리를 SSE로: step(처리 단계) · answer(쓰는 중인 답변) · done(최종 결과, /chat 응답과 같은 형식) · error."""

    async def events():
        async for chunk in svc.run_chat_stream(
            db, user, runtime, body.message.strip(), page=body.context.page, asset_id=body.context.asset_id,
            transaction_id=body.context.transaction_id, history=[t.model_dump() for t in body.history],
        ):
            yield chunk
        db.commit()  # 감사 로그

    # 프록시(Vite · Cloudflare)가 모아 두지 않고 바로 넘기게 한다
    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
