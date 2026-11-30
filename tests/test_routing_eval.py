"""라우팅 정확도 비교: 규칙만 vs LLM 의도 판단(+ 규칙 안전장치). 실제 Claude API를 부르므로 A2X_REAL_LLM=1일 때만 돈다.

실행: set A2X_REAL_LLM=1 && .venv\\Scripts\\python.exe -m pytest tests/test_routing_eval.py -s
"""

import json
import os
from pathlib import Path

import anyio
import pytest

from src.agents import supervisor
from src.shared.llm import LLMClient

pytestmark = pytest.mark.skipif(os.environ.get("A2X_REAL_LLM") != "1", reason="실제 LLM 평가는 A2X_REAL_LLM=1일 때만")

DATA = json.loads((Path(__file__).parent / "agent_queries.json").read_text(encoding="utf-8"))
CASES = ([{**r, "set": "routing"} for r in DATA["routing"]] + [{**r, "set": "llm_routing"} for r in DATA["llm_routing"]]
         + [{**r, "set": "multiturn"} for r in DATA["multiturn"]])


def test_llm_routing_beats_rules():
    llm = LLMClient()
    rows = []
    for c in CASES:
        rule = supervisor.route(c["q"], page=c.get("page"))
        d = anyio.run(lambda: supervisor.decide(c["q"], page=c.get("page"), history=c.get("history"), llm=llm))
        rows.append((c["set"], c["q"], c["route"], rule.route, d.route, d.rule, d.message))

    def acc(sel, idx):
        part = [r for r in rows if sel(r)]
        return sum(r[2] == r[idx] for r in part) / len(part)

    print()
    for name in ("routing", "llm_routing", "multiturn"):
        print(f"{name:12s} 규칙 {acc(lambda r: r[0] == name, 3):.0%}  →  LLM {acc(lambda r: r[0] == name, 4):.0%}")
    print(f"{'전체':12s} 규칙 {acc(lambda r: True, 3):.0%}  →  LLM {acc(lambda r: True, 4):.0%}")
    for s, q, want, by_rule, by_llm, how, msg in rows:
        if by_llm != want:
            print(f"  [LLM 틀림] {q} → {by_llm} ({how}), 기대 {want}, 다시 쓴 질문: {msg}")
    assert acc(lambda r: True, 4) >= 0.9
    assert acc(lambda r: True, 4) >= acc(lambda r: True, 3)
