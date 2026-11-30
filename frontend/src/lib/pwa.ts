// 설치형 웹앱(PWA): 서비스 워커 등록과 '앱 설치' 버튼 상태.
// - 서비스 워커는 운영 빌드에서만 등록한다(개발 서버의 즉시 반영(HMR)을 방해하지 않게).
// - 크롬 · 엣지 · 안드로이드는 beforeinstallprompt 이벤트로 설치 창을 띄운다. 이벤트가 화면보다 먼저 올 수 있어 시작 시 바로 받아 둔다.
// - iOS 사파리는 설치 창이 없어 '공유 → 홈 화면에 추가' 안내를 보여 준다.
import { useEffect, useState } from "react";

type InstallPromptEvent = Event & { prompt: () => Promise<void>; userChoice: Promise<{ outcome: "accepted" | "dismissed" }> };

let deferred: InstallPromptEvent | null = null;
const listeners = new Set<() => void>();
const notify = () => listeners.forEach((f) => f());

export function initPwa() {
  if (typeof window === "undefined") return;
  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault(); // 브라우저 기본 배너 대신 포탈의 '앱 설치' 버튼으로
    deferred = e as InstallPromptEvent;
    notify();
  });
  window.addEventListener("appinstalled", () => {
    deferred = null;
    notify();
  });
  if (import.meta.env.PROD && "serviceWorker" in navigator) {
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("/sw.js", { scope: "/portal/" }).catch(() => undefined);
    });
  }
}

export const isStandalone = () =>
  window.matchMedia("(display-mode: standalone)").matches || (navigator as Navigator & { standalone?: boolean }).standalone === true;

export const isIos = () => /iphone|ipad|ipod/i.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);

export function useInstall() {
  const [, tick] = useState(0);
  useEffect(() => {
    const f = () => tick((n) => n + 1);
    listeners.add(f);
    return () => {
      listeners.delete(f);
    };
  }, []);
  return {
    installed: isStandalone(), // 이미 앱으로 실행 중
    canPrompt: !!deferred, // 브라우저 설치 창을 바로 띄울 수 있음
    ios: isIos(),
    prompt: async () => {
      if (!deferred) return false;
      const e = deferred;
      deferred = null;
      await e.prompt();
      const choice = await e.userChoice;
      notify();
      return choice.outcome === "accepted";
    },
  };
}
