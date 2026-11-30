"""Claude API 호출 계층 (T0-3).

- 모델은 설정(.env)으로 지정: ANTHROPIC_DEFAULT_MODEL → ANTHROPIC_FALLBACK_MODEL 순서로 시도한다.
- 일시적 장애(429 · 5xx · 529 과부하 · 연결 · 타임아웃 · 모델 없음 404)는 다음 모델로 넘어간다.
  요청 자체가 잘못된 4xx(400 · 401 · 403 · 413 등)는 다른 모델도 똑같이 실패하므로 바로 오류를 낸다.
- Claude Sonnet 5.5에는 서버 측 거절 대비(fallbacks: "default")를 켠다: 안전 분류기가 거절하면
  API가 같은 요청 안에서 다른 모델로 다시 돌린다. 그래도 거절이면 다음 모델(설정)로 넘어간다.
- 권한 · 규칙 판정은 이 계층을 쓰지 않는다(CLAUDE.md: 판정은 Python 코드). 설명 · 요약 · Supervisor 의도 판단(규칙 안전장치 위)에만 LLM.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any

from src.shared import stream, trace
from src.shared.config import settings

log = logging.getLogger("a2x.llm")

# 서버 측 거절 대비(fallbacks)를 받는 모델. Claude Sonnet 5.5는 "default" 형식을 쓴다.
SERVER_FALLBACK_MODELS = {"claude-sonnet-5-5", "claude-opus-5-5", "claude-fable-5-2", "claude-fable-5-1", "claude-opus-5"}
SERVER_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class LLMUnavailable(Exception):
    """설정된 모든 모델이 실패했거나 API 키가 없다. 호출부는 규칙 기반 응답으로 대신한다."""


@dataclass
class LLMResult:
    text: str
    model: str  # 실제로 답한 모델(서버 측 대비가 돌았으면 그 모델)
    stop_reason: str | None
    input_tokens: int = 0
    output_tokens: int = 0
    attempts: list[str] = field(default_factory=list)  # 시도한 모델과 결과
    latency_ms: int = 0


def is_retryable(exc: Exception) -> bool:
    """다른 모델로 넘어가면 해결될 수 있는 오류인가."""
    import anthropic  # 무거운 SDK(Windows에서 import 약 9초)는 실제로 LLM을 부를 때만 불러온다

    if isinstance(exc, (anthropic.APIConnectionError, anthropic.APITimeoutError, anthropic.RateLimitError, anthropic.NotFoundError)):
        return True
    if isinstance(exc, anthropic.APIStatusError):
        return exc.status_code >= 500  # 500 · 529(overloaded) 등
    return False


def has_credentials() -> bool:
    import os

    return bool(settings.ANTHROPIC_API_KEY or os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


class LLMClient:
    def __init__(self, client: Any | None = None, models: list[str] | None = None, server_fallback: bool | None = None):
        self.models = [m for m in (models or [settings.ANTHROPIC_DEFAULT_MODEL, settings.ANTHROPIC_FALLBACK_MODEL]) if m]
        self.server_fallback = settings.LLM_SERVER_FALLBACK if server_fallback is None else server_fallback
        self._client = client  # 테스트에서 가짜 클라이언트를 넣는다

    @property
    def client(self):
        if self._client is None:
            if not has_credentials():
                raise LLMUnavailable("ANTHROPIC_API_KEY가 설정되지 않았습니다.")
            import anthropic  # 키가 있을 때만 불러온다(서버 시작 시간 단축)

            # 모델 전환은 이 계층이 하므로 SDK 자체 재시도는 1번으로 줄인다
            self._client = anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY or None, max_retries=1, timeout=settings.LLM_TIMEOUT_SECONDS)
        return self._client

    @property
    def available(self) -> bool:
        return self._client is not None or has_credentials()

    def complete(
        self,
        messages: list[dict[str, Any]],
        system: str | list[dict[str, Any]] | None = None,
        max_tokens: int = 4096,
        effort: str | None = None,
        cache_system: bool = True,
        json_schema: dict[str, Any] | None = None,
        label: str = "LLM 호출",
        stream_answer: bool = False,
    ) -> LLMResult:
        """설정된 모델을 차례로 시도해 텍스트 응답을 돌려준다. 호출 결과는 실행 흐름(trace)에 남긴다.

        json_schema를 주면 구조화 출력(output_config.format)으로 그 스키마에 맞는 JSON 텍스트를 받는다.
        stream_answer=True이고 스트리밍 응답 중이면(shared/stream) 글자 조각을 받는 대로 delta 이벤트로 보낸다.
        이 결과가 곧 사용자에게 보일 답변일 때만 켠다(가드레일 가림은 받는 쪽이 한다).
        """
        streaming = stream_answer and not json_schema and stream.active()
        with trace.span("llm", label) as s:
            try:
                r = self._complete(messages, system, max_tokens, effort, cache_system, json_schema, streaming)
            except LLMUnavailable as e:
                s.ok, s.detail = False, f"응답 없음 → 규칙 기반 응답 ({e})"
                raise
            s.detail = f"{r.model} · 입력 {r.input_tokens} · 출력 {r.output_tokens} 토큰" + (f" · {len(r.attempts)}번째 모델" if len(r.attempts) > 1 else "")
            return r

    def complete_json(self, messages: list[dict[str, Any]], schema: dict[str, Any], system: str | None = None, max_tokens: int = 400,
                      effort: str | None = "low", label: str = "LLM 호출") -> tuple[dict[str, Any], LLMResult]:
        """구조화 출력으로 JSON 객체를 받는다(분류 · 추출용). 읽지 못하면 LLMUnavailable(호출부는 규칙으로 대신한다)."""
        import json

        r = self.complete(messages, system=system, max_tokens=max_tokens, effort=effort, json_schema=schema, label=label)
        try:
            data = json.loads(r.text)
        except ValueError as e:
            raise LLMUnavailable(f"JSON 응답을 읽지 못했습니다({r.stop_reason})") from e
        if not isinstance(data, dict):
            raise LLMUnavailable("JSON 객체가 아닌 응답")
        return data, r

    def _stream_once(self, kwargs: dict[str, Any], server_fallback: bool, emitted: list[bool]) -> Any:
        """스트리밍 호출: 글자 조각을 delta 이벤트로 보내고 완성된 메시지를 돌려준다."""
        if server_fallback:
            ctx = self.client.beta.messages.stream(betas=[SERVER_FALLBACK_BETA], fallbacks="default", **kwargs)
        else:
            ctx = self.client.messages.stream(**kwargs)
        with ctx as s:
            for text in s.text_stream:
                if text:
                    emitted[0] = True
                    stream.emit("delta", {"text": text})
            return s.get_final_message()

    def _complete(self, messages, system, max_tokens, effort, cache_system, json_schema=None, streaming: bool = False) -> LLMResult:
        attempts: list[str] = []
        last: Exception | None = None
        t0 = time.perf_counter()
        sys_param = _system_param(system, cache_system)

        for model in self.models:
            kwargs: dict[str, Any] = {"model": model, "max_tokens": max_tokens, "messages": messages}
            if sys_param is not None:
                kwargs["system"] = sys_param
            output_config: dict[str, Any] = {}
            if effort:
                output_config["effort"] = effort
            if json_schema:
                output_config["format"] = {"type": "json_schema", "schema": json_schema}
            if output_config:
                kwargs["output_config"] = output_config
            server_fallback = self.server_fallback and model in SERVER_FALLBACK_MODELS
            emitted = [False]  # 이 모델이 이미 글자를 보냈는가(다음 모델로 넘어가면 화면에 다시 시작을 알린다)
            try:
                if streaming:
                    resp = self._stream_once(kwargs, server_fallback, emitted)
                elif server_fallback:
                    resp = self.client.beta.messages.create(betas=[SERVER_FALLBACK_BETA], fallbacks="default", **kwargs)
                else:
                    resp = self.client.messages.create(**kwargs)
            except Exception as e:  # noqa: BLE001 - 분류 후 다시 던진다
                if isinstance(e, LLMUnavailable):
                    raise
                if not is_retryable(e):
                    raise
                attempts.append(f"{model}: {type(e).__name__}")
                log.warning("LLM %s 실패(%s) → 다음 모델", model, type(e).__name__)
                last = e
                if emitted[0]:
                    stream.emit("reset", {})
                continue

            if resp.stop_reason == "refusal":
                # 서버 측 대비까지 거절했다 → 설정의 다음 모델로
                attempts.append(f"{model}: refusal")
                last = None
                if emitted[0]:
                    stream.emit("reset", {})
                continue

            text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
            attempts.append(f"{model}: ok")
            usage = getattr(resp, "usage", None)
            return LLMResult(
                text=text,
                model=getattr(resp, "model", model),
                stop_reason=resp.stop_reason,
                input_tokens=getattr(usage, "input_tokens", 0) or 0,
                output_tokens=getattr(usage, "output_tokens", 0) or 0,
                attempts=attempts,
                latency_ms=int((time.perf_counter() - t0) * 1000),
            )

        raise LLMUnavailable("모든 모델이 응답하지 못했습니다: " + "; ".join(attempts)) from last


def _system_param(system: str | list[dict[str, Any]] | None, cache: bool) -> Any:
    """시스템 프롬프트는 고정 내용이므로 캐시 지점을 붙인다(접두사가 같으면 재사용)."""
    if system is None:
        return None
    if isinstance(system, str):
        block: dict[str, Any] = {"type": "text", "text": system}
        if cache:
            block["cache_control"] = {"type": "ephemeral"}
        return [block]
    return system


_default: LLMClient | None = None


def get_llm() -> LLMClient:
    global _default
    if _default is None:
        _default = LLMClient()
    return _default


def note_skipped(reason: str = "API 키 없음 → 규칙 기반 응답") -> None:
    """LLM을 부르지 않고 넘어간 경우도 실행 흐름에 남긴다(화면에서 '왜 LLM이 안 나왔는지' 보이게)."""
    trace.step("llm", "LLM 호출 생략", reason, ok=False)


def warm_up() -> None:
    """서버 시작 시 백그라운드: SDK import와 클라이언트 생성만 미리 한다(API 호출 없음, 키가 없으면 건너뜀)."""
    if not has_credentials():
        return
    t0 = time.perf_counter()
    try:
        _ = get_llm().client
        log.info("LLM 클라이언트 준비 완료: %.1f초", time.perf_counter() - t0)
    except Exception as e:  # noqa: BLE001 — 미리 불러오기는 선택 사항
        log.warning("LLM 미리 불러오기 실패(첫 호출 때 다시 시도): %s", e)
