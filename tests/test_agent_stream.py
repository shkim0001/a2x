"""T3-9 Agent 응답 스트리밍(SSE): 처리 단계 · 쓰는 중인 답변(가림 적용) · 최종 결과. 실제 API 대신 가짜 SDK."""

import json

import anthropic
import pytest

from src.agents.router import get_runtime
from src.agents.service import AgentRuntime
from src.audit.models import AuditLog
from src.knowledge.index import index_samples
from src.knowledge.store import HashEmbedder, VectorStore
from src.main import app
from src.shared.llm import LLMClient
from src.tools.master_client import MasterClient
from src.tools.mock_master.server import server as master_server
from tests.test_llm import msg, status_error

QUESTION = "조회 위주 Agent 연계는 API랑 MCP 중 어떤 방식이 좋아요?"
INTENT = json.dumps({"route": "consult", "confidence": "high", "standalone_question": QUESTION, "reason": "연계 방식 비교"})


class FakeStream:
    def __init__(self, chunks, model="claude-haiku-5-5", fail_at: int | None = None):
        self.chunks, self.model, self.fail_at = chunks, model, fail_at

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    @property
    def text_stream(self):
        for i, c in enumerate(self.chunks):
            if self.fail_at is not None and i == self.fail_at:
                raise status_error(anthropic.InternalServerError, 500)
            yield c

    def get_final_message(self):
        return msg(text="".join(self.chunks), model=self.model)


class FakeMessages:
    """create(의도 판단)와 stream(답변)이 같은 순서표를 쓴다."""

    def __init__(self, script):
        self.script, self.calls = script, []

    def create(self, **kw):
        self.calls.append(("create", kw))
        return self.script.pop(0)

    def stream(self, **kw):
        self.calls.append(("stream", kw))
        r = self.script.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


class FakeClient:
    def __init__(self, script):
        self.messages = FakeMessages(script)
        self.beta = type("B", (), {"messages": self.messages})()


@pytest.fixture(scope="module")
def store():
    s = VectorStore(in_memory=True, embedder=HashEmbedder())
    index_samples(s)
    return s


@pytest.fixture()
def stream_call(client, as_user, store, monkeypatch):
    from src.shared.config import settings

    monkeypatch.setattr(settings, "RAG_MIN_SCORE", 0.1)  # 해시 임베딩용

    def call(llm, message=QUESTION, email="kim@example.com", **body):
        app.dependency_overrides[get_runtime] = lambda: AgentRuntime(llm=llm, store=lambda: store, master=MasterClient(master_server))
        try:
            r = client.post("/api/v1/agent/chat/stream", json={"message": message, **body}, headers=as_user(email))
        finally:
            app.dependency_overrides.pop(get_runtime, None)
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream"), r.text
        events = []
        for block in r.text.strip().split("\n\n"):
            lines = dict(line.split(": ", 1) for line in block.split("\n"))
            events.append((lines["event"], json.loads(lines["data"])))
        return events

    return call


def llm_with(*script, models=("claude-haiku-5-5",)):
    fc = FakeClient(list(script))
    return LLMClient(client=fc, models=list(models), server_fallback=False), fc


def test_stream_sends_steps_then_growing_answer_then_done(stream_call, db):
    chunks = ["조회 위주라면 ", "MCP 변환을 ", "권합니다. ", "근거는 연계 가이드 ", "[1]입니다. 추가 설명이 이어집니다."]
    llm, fc = llm_with(msg(text=INTENT, model="claude-haiku-5-5"), FakeStream(chunks))
    events = stream_call(llm)
    kinds = [e for e, _ in events]
    assert kinds[-1] == "done" and kinds[0] == "step" and "error" not in kinds
    answers = [d["text"] for e, d in events if e == "answer"]
    assert len(answers) >= 2 and all(len(a) < len(b) for a, b in zip(answers, answers[1:]))  # 점점 길어진다
    done = events[-1][1]
    assert done["route"] == "consult" and done["rule"] == "llm:intent(high)" and done["answer"].startswith("조회 위주라면 MCP 변환을 권합니다.")
    assert done["used_llm"] == "claude-haiku-5-5" and done["trace"] and [d["seq"] for e, d in events if e == "step"] == [s["seq"] for s in done["trace"]]
    assert [c[0] for c in fc.messages.calls] == ["create", "stream"]  # 의도 판단은 한 번에, 답변만 스트리밍
    assert db.query(AuditLog).filter(AuditLog.action == "agent.chat").count() == 1  # 스트림이 끝난 뒤 감사 로그 커밋


def test_stream_never_leaks_secret_split_across_chunks(stream_call):
    secret = "sk-ant-api03-ABCDEFGHIJKLMNOPQRST"
    chunks = ["키는 ", secret[:9], secret[9:20], secret[20:], " 입니다. 이 값은 공유하면 안 됩니다. 문서 [1] 참고."]
    llm, _ = llm_with(msg(text=INTENT, model="claude-haiku-5-5"), FakeStream(chunks))
    events = stream_call(llm)
    assert all("ABCDEFGHIJ" not in json.dumps(d, ensure_ascii=False) for _, d in events)


def test_stream_resets_answer_when_model_fails_midway(stream_call):
    first = FakeStream(["첫 모델이 쓰다가 ", "끊긴 문장입니다. 이 부분은 지워져야 합니다."], fail_at=1)
    second = FakeStream(["두 번째 모델의 ", "완성된 답변입니다. 근거 [1]."], model="claude-sonnet-5-5")
    llm, _ = llm_with(msg(text=INTENT, model="claude-haiku-5-5"), first, second, models=("claude-haiku-5-5", "claude-sonnet-5-5"))
    events = stream_call(llm)
    answers = [d["text"] for e, d in events if e == "answer"]
    assert "" in answers  # 다시 시작 알림
    done = events[-1][1]
    assert done["answer"].startswith("두 번째 모델의 완성된 답변") and "첫 모델" not in done["answer"] and done["used_llm"] == "claude-sonnet-5-5"


def test_stream_without_llm_sends_steps_and_done_only(stream_call):
    from types import SimpleNamespace

    events = stream_call(SimpleNamespace(available=False), message="주문 API 504 오류 원인", email="hong@example.com")
    kinds = {e for e, _ in events}
    assert kinds == {"step", "done"} and events[-1][1]["route"] == "error" and events[-1][1]["rule"] == "keywords:error"
