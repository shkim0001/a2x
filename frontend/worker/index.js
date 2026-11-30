// a2x.madkeroro.workers.dev 고정 주소: 화면은 정적 파일(dist), 백엔드 요청은 PC의 터널로 넘긴다.
//   /api/*            → API_ORIGIN     (포탈 API 8001 터널)
//   /mcp/*, /health   → RUNTIME_ORIGIN (A2X MCP 런타임 8100 터널)
//   그 밖             → 정적 파일(제안서 /, 포탈 /portal/)
// 두 ORIGIN은 워커 비밀 값(secret)이고, start.bat이 터널을 열 때마다 scripts/cf_worker_origins.py로 바꾼다.

function json(status, detail, code) {
  return new Response(JSON.stringify({ detail, code }), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" },
  });
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const p = url.pathname;
    let origin = null;
    if (p.startsWith("/api/")) origin = env.API_ORIGIN;
    else if (p.startsWith("/mcp/") || p === "/health") origin = env.RUNTIME_ORIGIN;
    else return env.ASSETS.fetch(request);

    if (!origin) return json(503, "백엔드 주소가 설정되지 않았습니다. 서버 PC에서 start.bat을 실행하세요.", "backend_not_configured");

    const target = new URL(p + url.search, origin);
    const headers = new Headers(request.headers);
    headers.set("X-Forwarded-Host", url.host);
    headers.set("X-Forwarded-Proto", "https");
    const hasBody = !["GET", "HEAD"].includes(request.method);
    try {
      // redirect: manual — 로그인 후 303 · Set-Cookie를 브라우저에 그대로 돌려준다
      const res = await fetch(target, { method: request.method, headers, body: hasBody ? request.body : undefined, redirect: "manual" });
      return new Response(res.body, res);
    } catch {
      return json(502, "백엔드에 연결할 수 없습니다. 서버 PC의 start.bat · 터널이 켜져 있는지 확인하세요.", "backend_unreachable");
    }
  },
};
