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
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    load_dotenv(ROOT / ".env")
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", required=True, help="포탈 API(8001) 터널 주소")
    parser.add_argument("--runtime", required=True, help="MCP 런타임(8100) 터널 주소")
    args = parser.parse_args()

    token, account = os.getenv("CF_API_TOKEN", "").strip(), os.getenv("CF_ACCOUNT_ID", "").strip()
    worker = os.getenv("CF_WORKER_NAME", "a2x").strip() or "a2x"
    public = (os.getenv("A2X_PUBLIC_URL", "").strip() or "https://a2x.madkeroro.workers.dev").rstrip("/")
    if not token or not account:
        print("[INFO] CF_API_TOKEN / CF_ACCOUNT_ID not set in .env - using the tunnel addresses directly.", file=sys.stderr)
        return 1

    url = f"https://api.cloudflare.com/client/v4/accounts/{account}/workers/scripts/{worker}/secrets"
    try:
        with httpx.Client(timeout=20, headers={"Authorization": f"Bearer {token}"}) as client:
            for name, value in (("API_ORIGIN", args.api), ("RUNTIME_ORIGIN", args.runtime)):
                r = client.put(url, json={"name": name, "text": value.rstrip("/"), "type": "secret_text"})
                body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
                if r.status_code >= 400 or not body.get("success", False):
                    errors = "; ".join(e.get("message", "") for e in body.get("errors", [])) or r.text[:200]
                    print(f"[WARN] Cloudflare API refused {name}: HTTP {r.status_code} {errors}", file=sys.stderr)
                    return 2
    except httpx.HTTPError as e:
        print(f"[WARN] Cloudflare API call failed: {e}", file=sys.stderr)
        return 2
    print(public)
    return 0


if __name__ == "__main__":
    sys.exit(main())
