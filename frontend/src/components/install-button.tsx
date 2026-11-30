import { useState } from "react";
import { Download, Share, SquarePlus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/modal";
import { useInstall } from "@/lib/pwa";
import { cn } from "@/lib/utils";

// '앱 설치' 버튼: 크롬 · 엣지 · 안드로이드는 브라우저 설치 창을 바로 띄우고, 그 밖(iOS 사파리 등)은 설치 방법을 안내한다.
// 이미 앱으로 실행 중이면 보이지 않는다.
export function InstallButton({ className, compact }: { className?: string; compact?: boolean }) {
  const { installed, canPrompt, ios, prompt } = useInstall();
  const [help, setHelp] = useState(false);
  if (installed) return null;

  const onClick = async () => {
    if (canPrompt) await prompt();
    else setHelp(true);
  };

  return (
    <>
      <Button size="sm" variant="outline" onClick={onClick} className={cn("h-9", className)} title="A2X Portal을 앱으로 설치" aria-label="앱 설치">
        <Download /> <span className={cn(compact && "hidden sm:inline")}>앱 설치</span>
      </Button>
      {help && (
        <Modal title="A2X Portal 앱 설치" onClose={() => setHelp(false)}>
          <div className="space-y-4 text-[14px] leading-relaxed">
            <p className="text-muted-foreground">홈 화면(또는 바탕화면)에 아이콘이 생기고, 주소창 없이 앱처럼 열립니다.</p>
            {ios ? (
              <ol className="space-y-2.5">
                <li className="flex items-start gap-2.5">
                  <b className="grid size-6 shrink-0 place-items-center rounded-full bg-primary text-[12px] text-white">1</b>
                  <span>사파리 아래쪽(아이패드는 위쪽)의 <Share className="inline size-4 align-[-3px]" /> <b>공유</b> 버튼을 누릅니다.</span>
                </li>
                <li className="flex items-start gap-2.5">
                  <b className="grid size-6 shrink-0 place-items-center rounded-full bg-primary text-[12px] text-white">2</b>
                  <span><SquarePlus className="inline size-4 align-[-3px]" /> <b>홈 화면에 추가</b>를 고르고 <b>추가</b>를 누릅니다.</span>
                </li>
              </ol>
            ) : (
              <ol className="space-y-2.5">
                <li className="flex items-start gap-2.5">
                  <b className="grid size-6 shrink-0 place-items-center rounded-full bg-primary text-[12px] text-white">1</b>
                  <span>크롬 · 엣지: 주소창 오른쪽의 <b>설치</b> 아이콘, 또는 메뉴(⋮)의 <b>앱 설치 · 홈 화면에 추가</b>를 누릅니다.</span>
                </li>
                <li className="flex items-start gap-2.5">
                  <b className="grid size-6 shrink-0 place-items-center rounded-full bg-primary text-[12px] text-white">2</b>
                  <span>삼성 인터넷: 메뉴(≡) → <b>현재 페이지 추가</b> → <b>홈 화면</b>.</span>
                </li>
              </ol>
            )}
            <p className="rounded-xl bg-[#f5f6f8] px-3 py-2 text-[12.5px] text-muted-foreground">
              설치는 https 주소(예: a2x.madkeroro.workers.dev)나 localhost에서만 됩니다. 이미 설치했다면 홈 화면의 A2X 아이콘으로 여세요.
            </p>
          </div>
        </Modal>
      )}
    </>
  );
}
