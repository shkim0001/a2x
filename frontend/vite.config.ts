import fs from "node:fs";
import path from "node:path";
import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// 서비스 첫 화면은 제안서(../proposal), 포탈(React 앱)은 /portal/ 아래에서 연다.
//   /              → proposal/index.html
//   /proposal/*    → proposal 폴더의 파일(파비콘 등)
//   /stickers/*    → proposal/stickers (제안서가 상대 경로로 부른다)
//   /portal, /portal/... → 포탈 index.html (화면 전환은 앱 안 상태라 하위 경로도 같은 페이지)
const proposalDir = path.resolve(__dirname, "../proposal");
const mime: Record<string, string> = {
  ".html": "text/html; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".css": "text/css; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
};

function proposalHome(): Plugin {
  return {
    name: "a2x-proposal-home",
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        const url = (req.url ?? "/").split("?")[0];
        if (url === "/portal" || url.startsWith("/portal/")) {
          req.url = "/index.html";
          return next();
        }
        if (url === "/") {
          // 제안서 파비콘은 포탈 파비콘(/favicon.svg)과 달라서 /proposal/ 경로로 돌린다.
          const html = fs.readFileSync(path.join(proposalDir, "index.html"), "utf-8")
            .replace('href="favicon.svg"', 'href="/proposal/favicon.svg"');
          res.setHeader("Content-Type", mime[".html"]);
          return res.end(html);
        }
        const rel = url.startsWith("/proposal/") ? url.slice("/proposal/".length) : url.startsWith("/stickers/") ? url.slice(1) : null;
        if (rel !== null) {
          const file = path.resolve(proposalDir, decodeURIComponent(rel));
          if (file.startsWith(proposalDir + path.sep) && fs.existsSync(file) && fs.statSync(file).isFile()) {
            res.setHeader("Content-Type", mime[path.extname(file).toLowerCase()] ?? "application/octet-stream");
            return fs.createReadStream(file).pipe(res);
          }
        }
        next();
      });
    },
  };
}

export default defineConfig({
  plugins: [proposalHome(), react(), tailwindcss()],
  resolve: {
    alias: { "@": path.resolve(__dirname, "./src") },
  },
  server: {
    port: 5173,
    // 개발 중에는 /api 요청을 FastAPI(기본 8000)로 넘겨 CORS 없이 호출한다.
    // 포트가 다르면 API_PROXY_TARGET 환경변수로 바꾼다(예: http://localhost:8001).
    proxy: { "/api": process.env.API_PROXY_TARGET ?? "http://localhost:8000" },
  },
});
