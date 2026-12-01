"""cloudflared 빠른 터널 하나를 열고, 주소가 나오면 고정 주소(Cloudflare 워커)에 알린다. VS Code 작업(.vscode/tasks.json)용.

  5173(웹)        → 워커 비밀 값 API_ORIGIN       (워커가 /api/*를 여기로 → Vite → 포탈 API)
  8100(MCP 런타임) → 워커 비밀 값 RUNTIME_ORIGIN   (워커가 /mcp/* · /health를 여기로) + DB의 변환 MCP 엔드포인트를 맞춘다
.env에 CF_API_TOKEN · CF_ACCOUNT_ID가 없으면 워커는 건드리지 않고 터널 주소만 보여 준다.
터널이 끝날 때까지(창을 닫거나 stop.bat) cloudflared 출력을 그대로 보여 주며 계속 돈다.

실행(루트에서): .venv\\Scripts\\python.exe scripts\\tunnel.py 5173   (또는 8100)
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from cf_worker_origins import public_url, put_secrets  # noqa: E402

SECRET = {5173: "API_ORIGIN", 8100: "RUNTIME_ORIGIN"}
URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")


def find_cloudflared() -> str | None:
    found = shutil.which("cloudflared")
    if found:
        return found
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        if base and (p := Path(base) / "cloudflared" / "cloudflared.exe").exists():
            return str(p)
    return None


def sync_endpoints(base: str) -> None:
    """변환 MCP 엔드포인트(DB 저장 값)를 지금 런타임 공개 주소로."""
    env = {**os.environ, "CONVERTER_PUBLIC_URL": base}
    subprocess.run([sys.executable, "-m", "src.converter.endpoints"], cwd=ROOT, env=env, check=False)


def on_url(port: int, url: str) -> None:
    print(f"\n[A2X] tunnel {port} -> {url}", flush=True)
    code = put_secrets({SECRET[port]: url})
    fixed = public_url()
    if code == 0:
        print(f"[A2X] worker {SECRET[port]} updated -> public address {fixed}", flush=True)
    if port == 8100:
        sync_endpoints(fixed if code == 0 else url)
    if port == 5173:
        if code == 0:
            print(f"[A2X] Home {fixed}  ·  Portal {fixed}/portal/", flush=True)
            print("[A2X] The portal API should run with the public settings (task 'A2X: 포탈 API (8001, 공개 주소)').", flush=True)
        else:
            print(f"[A2X] Home {url}  ·  Portal {url}/portal/  (quick-tunnel address, changes every run)", flush=True)
    print("[A2X] A new quick tunnel can take up to a minute before it answers.\n", flush=True)


def main() -> int:
    for stream in (sys.stdout, sys.stderr):  # 터미널 인코딩(cp949 등)에 없는 글자가 와도 멈추지 않게
        stream.reconfigure(errors="replace")
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    if port not in SECRET:
        print("usage: tunnel.py 5173|8100", file=sys.stderr)
        return 2
    cf = find_cloudflared()
    if not cf:
        print("[ERROR] cloudflared not found. Install it or add it to PATH.", file=sys.stderr)
        return 1
    proc = subprocess.Popen([cf, "tunnel", "--no-autoupdate", "--url", f"http://localhost:{port}"],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    seen = False
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            print(line, end="", flush=True)
            if not seen and (m := URL_RE.search(line)):
                seen = True
                on_url(port, m.group(0))
    except KeyboardInterrupt:
        pass
    finally:
        if proc.poll() is None:
            proc.terminate()
    return proc.wait()


if __name__ == "__main__":
    sys.exit(main())
