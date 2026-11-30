// A2X Portal 서비스 워커(설치형 웹앱). 범위: /portal/ (등록은 src/lib/pwa.ts, 운영 빌드에서만)
// - API(/api/*)는 절대 저장하지 않는다(로그인 · 권한 · 개인정보). 항상 네트워크.
// - 화면(/portal/ 페이지)은 네트워크 우선, 오프라인이면 마지막으로 받은 화면.
// - 빌드 파일(/assets/* 해시 이름) · 아이콘 · 폰트는 캐시 우선(이름이 바뀌면 새 파일).
const VERSION = "a2x-v1";
const SHELL = `${VERSION}-shell`;
const STATIC = `${VERSION}-static`;

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(SHELL).then((c) => c.addAll(["/portal/"])).catch(() => undefined));
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => !k.startsWith(VERSION)).map((k) => caches.delete(k)))).then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/mcp/") || url.pathname === "/health") return; // 저장 금지

  if (req.mode === "navigate") {
    event.respondWith(
      fetch(req)
        .then((res) => {
          if (res.ok && url.pathname.startsWith("/portal")) caches.open(SHELL).then((c) => c.put("/portal/", res.clone()));
          return res;
        })
        .catch(() => caches.match("/portal/").then((r) => r || Response.error())),
    );
    return;
  }

  if (/^\/(assets|icons|fonts)\//.test(url.pathname) || url.pathname === "/favicon.svg") {
    event.respondWith(
      caches.match(req).then(
        (hit) =>
          hit ||
          fetch(req).then((res) => {
            if (res.ok) caches.open(STATIC).then((c) => c.put(req, res.clone()));
            return res;
          }),
      ),
    );
  }
});
