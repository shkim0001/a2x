import { useState } from "react";
import { RefreshCw } from "lucide-react";
import { cn } from "@/lib/utils";

// 모니터링 화면 공용: 자동 새로고침 주기(끄기 · 3초 · 5초 · 10초 · 30초) + 지금 새로고침 + 마지막 갱신 시각.
// 브라우저 탭이 안 보일 때는 TanStack Query가 자동 새로고침을 멈춘다(refetchIntervalInBackground 기본값 false).
export const LIVE_OPTIONS = [
  { ms: 0, label: "끄기" },
  { ms: 3_000, label: "3초" },
  { ms: 5_000, label: "5초" },
  { ms: 10_000, label: "10초" },
  { ms: 15_000, label: "15초" },
  { ms: 30_000, label: "30초" },
];

export function useLiveRefresh(defaultMs: number) {
  const [ms, setMs] = useState(defaultMs);
  return { ms, setMs, interval: ms > 0 ? ms : (false as const) };
}

const hms = (t: number) => (t ? new Date(t).toLocaleTimeString("ko-KR", { hour12: false }) : "-");

export function LiveRefresh({
  ms,
  onChange,
  onRefresh,
  fetching,
  updatedAt,
  options = LIVE_OPTIONS,
  className,
}: {
  ms: number;
  onChange: (ms: number) => void;
  onRefresh: () => void;
  fetching?: boolean;
  updatedAt?: number;
  options?: { ms: number; label: string }[];
  className?: string;
}) {
  const live = ms > 0;
  return (
    <div className={cn("flex items-center gap-1 rounded-full bg-[#f0f0f2] py-1 pr-1 pl-2.5 text-[12.5px]", className)}>
      <span className="relative flex size-2" aria-hidden>
        {live && <span className="absolute inline-flex size-full animate-ping rounded-full bg-[#34c759] opacity-60" />}
        <span className={cn("relative inline-flex size-2 rounded-full", live ? "bg-[#34c759]" : "bg-[#aeaeb2]")} />
      </span>
      <span className={cn("ml-1 font-bold", live ? "text-[#1e6b34]" : "text-muted-foreground")}>{live ? "실시간" : "멈춤"}</span>
      <select
        value={ms}
        onChange={(e) => onChange(Number(e.target.value))}
        aria-label="자동 새로고침 주기"
        className="cursor-pointer rounded-full bg-transparent px-1 font-medium outline-none hover:bg-white"
      >
        {options.map((o) => (
          <option key={o.ms} value={o.ms}>
            {o.ms ? `${o.label}마다` : o.label}
          </option>
        ))}
      </select>
      <span className="hidden px-1 text-muted-foreground sm:inline" title="마지막 갱신">
        {hms(updatedAt ?? 0)}
      </span>
      <button
        onClick={onRefresh}
        disabled={fetching}
        title="지금 새로고침"
        aria-label="지금 새로고침"
        className="grid size-7 place-items-center rounded-full bg-white text-[#3a3a3c] shadow-[0_1px_2px_rgb(0_0_0/0.08)] hover:text-primary disabled:opacity-70"
      >
        <RefreshCw className={cn("size-3.5", fetching && "animate-spin")} />
      </button>
    </div>
  );
}
