"""Cloudflare 워커(a2x)의 백엔드 터널 주소(비밀 값 API_ORIGIN · RUNTIME_ORIGIN)를 바꾼다. start.bat이 터널을 연 뒤 부른다.

필요한 .env 값: CF_API_TOKEN(권한: Account > Workers Scripts > Edit), CF_ACCOUNT_ID
선택: CF_WORKER_NAME(기본 a2x), A2X_PUBLIC_URL(기본 https://a2x.madkeroro.workers.dev)
성공하면 표준 출력에 고정 공개 주소 한 줄만 쓰고 0, 설정이 없으면 1, 실패하면 2로 끝난다(안내는 표준 오류).

실행(루트에서): .venv\\Scripts\\python.exe scripts\\cf_worker_origins.py --api https://...  --runtime https://...
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]


def public_url() -> str:
    return (os.getenv("A2X_PUBLIC_URL", "").strip() or "https://a2x.madkeroro.workers.dev").rstrip("/")


def put_secrets(values: dict[str, str]) -> int:
    """워커 비밀 값들을 바꾼다. 반환: 0 성공 · 1 설정 없음(.env에 토큰 · 계정 없음) · 2 실패. 안내는 표준 오류로."""
    load_dotenv(ROOT / ".env")
    token, account = os.getenv("CF_API_TOKEN", "").strip(), os.getenv("CF_ACCOUNT_ID", "").strip()
    worker = os.getenv("CF_WORKER_NAME", "a2x").strip() or "a2x"
    if not token or not account:
        print("[INFO] CF_API_TOKEN / CF_ACCOUNT_ID not set in .env - using the tunnel addresses directly.", file=sys.stderr)
        return 1
    url = f"https://api.cloudflare.com/client/v4/accounts/{account}/workers/scripts/{worker}/secrets"
    with httpx.Client(timeout=45, headers={"Authorization": f"Bearer {token}"}) as client:
        for name, value in values.items():
            if not _put_one(client, url, name, value.rstrip("/")):
                return 2
    return 0


def _put_one(client: httpx.Client, url: str, name: str, value: str, attempts: int = 5) -> bool:
    """비밀 값 하나를 바꾼다. Cloudflare API가 느리거나(시간 초과) 다른 갱신과 겹쳐(409 · 429 · 5xx) 실패하면 간격을 늘려 다시 시도한다."""
    for i in range(1, attempts + 1):
        try:
            r = client.put(url, json={"name": name, "text": value, "type": "secret_text"})
            body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
            if r.status_code < 400 and body.get("success", False):
                if i > 1:
                    print(f"[INFO] {name} updated on attempt {i}", file=sys.stderr)
                return True
            errors = "; ".join(e.get("message", "") for e in body.get("errors", [])) or r.text[:200]
            retry = r.status_code in (409, 429) or r.status_code >= 500
            print(f"[WARN] Cloudflare API refused {name}: HTTP {r.status_code} {errors}" + (" - retrying" if retry and i < attempts else ""), file=sys.stderr)
            if not retry:
                return False
        except httpx.HTTPError as e:
            print(f"[WARN] Cloudflare API call failed for {name} ({type(e).__name__})" + (" - retrying" if i < attempts else ""), file=sys.stderr)
        if i < attempts:
            time.sleep(min(5 * i, 20))
    return False


def main() -> int:
    load_dotenv(ROOT / ".env")
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", required=True, help="웹(5173) 터널 주소 - 워커가 /api를 여기로 중계")
    parser.add_argument("--runtime", required=True, help="MCP 런타임(8100) 터널 주소")
    args = parser.parse_args()
    code = put_secrets({"API_ORIGIN": args.api, "RUNTIME_ORIGIN": args.runtime})
    if code == 0:
        print(public_url())
    return code


if __name__ == "__main__":
    sys.exit(main())
