"""Supervisor LLM 의도 판단 + 규칙 안전장치 · 멀티턴(이어지는 질문 다시 쓰기). 실제 API를 부르지 않는 가짜 LLM."""

import json

import anyio
from types import SimpleNamespace

import pytest

from src.agents import intent, supervisor
from src.shared.llm import LLMClient, LLMUnavailable


class FakeLLM:
    """의도 판단(complete_json)은 정해 둔 답을, 업무 Agent 답변(complete)은 LLM 없음으로 처리한다."""

    available = True

    def __init__(self, answer=None, error: Exception | None = None):
        self.answer, self.error, self.calls = answer, error, []

    def complete_json(self, messages, schema, system=None, **kw):
        self.calls.append({"messages": messages, "schema": schema, "system": system})
        if self.error:
            raise self.error
        return dict(self.answer), SimpleNamespace(model="claude-haiku-5-5")

    def complete(self, *a, **kw):
        raise LLMUnavailable("테스트: 답변 LLM 없음")


def decide(*a, **kw):
    return anyio.run(lambda: supervisor.decide(*a, **kw))


def ans(route, confidence="high", q="", reason="테스트"):
    return {"route": route, "confidence": confidence, "standalone_question": q, "reason": reason}


def test_llm_decides_route_and_rewrites_follow_up():
    history = [{"role": "user", "content": "QMS 시스템 정보 알려줘"}, {"role": "assistant", "content": "QMS는 품질관리 시스템입니다."}]
    llm = FakeLLM(ans("automation", "high", "QMS 시스템 등록 양식을 채워줘"))
    d = decide("그거 등록 채워줘", page="systems", history=history, llm=llm)
    assert (d.route, d.rule, d.message) == ("automation", "llm:intent(high)", "QMS 시스템 등록 양식을 채워줘")
    sent = llm.calls[0]["messages"][0]["content"]
    assert "QMS 시스템 정보 알려줘" in sent and "<질문>그거 등록 채워줘</질문>" in sent and "시스템 관리" in sent


def test_without_history_original_question_is_kept():
    d = decide("QMS 등록 채워줘", page="systems", llm=FakeLLM(ans("automation", "high", "QMS 시스템 등록 양식을 대신 채워 주세요")))
    assert (d.route, d.message) == ("automation", "QMS 등록 채워줘")


def test_llm_fixes_keyword_misroute():
    # 키워드 규칙은 '504'로 오류 조치를 고르지만, 설계 질문이므로 컨설팅이 맞다
    q = "504가 안 나게 하려면 연계 설계를 어떻게 해야 해?"
    assert supervisor.route(q).route == "error"
    d = decide(q, llm=FakeLLM(ans("consult", "high", q)))
    assert (d.route, d.rule) == ("consult", "llm:intent(high)")


def test_low_confidence_uses_rules_on_rewritten_question():
    history = [{"role": "user", "content": "주문 API 호출 현황 알려줘"}, {"role": "assistant", "content": "어제 504 실패가 12건 있었습니다."}]
    d = decide("그럼 그건?", history=history, llm=FakeLLM(ans("consult", "low", "주문 API 호출이 504로 실패한 원인은?")))
    assert d.route == "error" and d.rule.startswith("llm-low:keywords:error") and d.message.startswith("주문 API")


@pytest.mark.parametrize("llm", [FakeLLM(error=LLMUnavailable("down")), FakeLLM(error=RuntimeError("boom")), FakeLLM(ans("weather")),
                                 FakeLLM(ans("consult", "very"))], ids=["unavailable", "unexpected", "bad-route", "bad-confidence"])
def test_llm_failure_falls_back_to_rules(llm):
    d = decide("주문 API가 504 오류가 나요", llm=llm)
    assert (d.route, d.rule) == ("error", "fallback:keywords:error")


def test_command_and_transaction_context_skip_llm():
    llm = FakeLLM(ans("consult"))
    d1 = decide("/코드 고객 정보 MCP", llm=llm)
    d2 = decide("왜 실패했어?", page="usage-api", transaction_id="TX-1", llm=llm)
    assert (d1.route, d1.rule, d1.message) == ("devsupport", "command:/코드", "고객 정보 MCP")
    assert (d2.route, d2.rule) == ("error", "context:transaction") and llm.calls == []


def test_rules_when_llm_missing_or_routing_off(monkeypatch):
    from src.shared.config import settings

    assert (decide("504 오류 원인", llm=SimpleNamespace(available=False))).rule == "keywords:error"
    monkeypatch.setattr(settings, "AGENT_LLM_ROUTING", False)
    llm = FakeLLM(ans("consult"))
    assert (decide("504 오류 원인", llm=llm)).rule == "keywords:error" and llm.calls == []


def test_build_input_keeps_recent_turns_and_truncates():
    history = [{"role": "user", "content": f"질문{i}"} for i in range(10)] + [{"role": "assistant", "content": "가" * 2000}]
    text = intent.build_input("마지막", history, "usage-mcp", 7, None)
    assert "질문3" not in text and "질문9" in text  # 최근 6턴만
    assert "가" * intent.TURN_CHARS + "…" in text and "가" * (intent.TURN_CHARS + 1) not in text
    assert "MCP 사용내역" in text and "선택한 자산 #7" in text and text.endswith("<질문>마지막</질문>")


def test_llm_client_sends_json_schema_and_parses():
    from tests.test_llm import FakeClient, msg

    fc = FakeClient([msg(text=json.dumps(ans("error", "medium", "q")), model="claude-haiku-5-5")])
    data, r = LLMClient(client=fc, models=["claude-haiku-5-5"]).complete_json([{"role": "user", "content": "x"}], intent.SCHEMA, system="s")
    assert data["route"] == "error" and r.model == "claude-haiku-5-5"
    assert fc.messages.calls[0]["output_config"] == {"effort": "low", "format": {"type": "json_schema", "schema": intent.SCHEMA}}

    bad = FakeClient([msg(text="not json", model="claude-haiku-5-5")])
    with pytest.raises(LLMUnavailable):
        LLMClient(client=bad, models=["claude-haiku-5-5"]).complete_json([{"role": "user", "content": "x"}], intent.SCHEMA)


def test_chat_api_uses_history_and_records_llm_rule(client, as_user):
    from src.agents.router import get_runtime
    from src.agents.service import AgentRuntime
    from src.knowledge.store import HashEmbedder, VectorStore
    from src.main import app
    from src.tools.master_client import MasterClient
    from src.tools.mock_master.server import server as master_server

    store = VectorStore(in_memory=True, embedder=HashEmbedder())
    from tests.test_llm import FakeClient, msg

    # 진짜 LLMClient + 가짜 SDK: 1) 의도 판단 JSON 2) 개발 지원 Agent 설명 문장
    fc = FakeClient([msg(text=json.dumps(ans("devsupport", "medium", "고객 정보 MCP를 호출하는 Python 코드 예시를 보여줘")), model="claude-haiku-5-5"),
                     msg(text="예시 설명입니다.", model="claude-haiku-5-5")])
    llm = LLMClient(client=fc, models=["claude-haiku-5-5"])
    app.dependency_overrides[get_runtime] = lambda: AgentRuntime(llm=llm, store=lambda: store, master=MasterClient(master_server))
    try:
        history = [{"role": "user", "content": "고객 정보 MCP는 어떤 Tool이 있어?"}, {"role": "assistant", "content": "조회 Tool 3개가 있습니다."}]
        r = client.post("/api/v1/agent/chat", json={"message": "그럼 파이썬으로는?", "history": history}, headers=as_user("kim@example.com"))
    finally:
        app.dependency_overrides.pop(get_runtime, None)
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["route"], body["rule"]) == ("devsupport", "llm:intent(medium)")
    first = fc.messages.calls[0]
    assert "고객 정보 MCP는 어떤 Tool이 있어?" in first["messages"][0]["content"] and "format" in first["output_config"]  # 대화 기록이 의도 판단에 들어감
    delegate = next(s for s in body["trace"] if s["src"] == "supervisor" and s["dst"] == "agent:devsupport")
    assert "llm:intent(medium)" in delegate["detail"] and "고객 정보 MCP를 호출하는" in delegate["detail"]
    assert any(s["src"] == "supervisor" and s["dst"] == "llm" for s in body["trace"])  # 의도 판단 LLM 호출이 흐름에 보임
