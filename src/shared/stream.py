"""실시간 이벤트 통로(스트리밍 응답용): 한 요청 안에서 생긴 처리 단계 · LLM 글자를 받는 쪽(SSE)에 바로 넘긴다.

- contextvars로 요청마다 따로 둔다. 받는 쪽이 없으면(일반 요청 · 테스트) emit은 아무것도 하지 않는다.
- emit은 이벤트 루프 스레드와 작업 스레드(LLM 호출) 어디서든 부를 수 있다 — 받는 쪽 함수가 스레드 안전해야 한다.
- 이벤트: step(실행 흐름 한 단계, trace.step과 같은 형식) · delta(답변 글자 조각) · reset(답변 다시 시작: 다음 모델로 넘어감)
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Callable, Iterator

Sink = Callable[[str, dict[str, Any]], None]
_sink: ContextVar[Sink | None] = ContextVar("a2x_stream_sink", default=None)


@contextmanager
def emitting(sink: Sink) -> Iterator[None]:
    token = _sink.set(sink)
    try:
        yield
    finally:
        _sink.reset(token)


def active() -> bool:
    return _sink.get() is not None


def emit(event: str, data: dict[str, Any]) -> None:
    sink = _sink.get()
    if sink is not None:
        sink(event, data)
