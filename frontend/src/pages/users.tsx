import { useEffect, useState } from "react";
import { ArrowDownCircle, ArrowUpCircle, Loader2, ShieldCheck } from "lucide-react";
import { put, type AdminUser } from "@/lib/api";
import { useAction, useAdminUsers } from "@/lib/queries";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { Tabs } from "@/components/tabs";
import { SearchInput } from "@/components/search-input";
import { Pager } from "@/components/pager";
import { Modal } from "@/components/modal";
import { ErrorNote, Loading } from "@/components/feedback";

// 관리 › 사용자 관리 (admin): 사용자 목록과 권한(일반 ↔ admin). 규칙(자기 자신 · 마지막 admin · 사용 중지)은 서버가 판정한다.
// '시스템 담당자'는 저장하는 역할이 아니라 담당 시스템이 있으면 자동으로 된다 — 여기서는 담당 시스템 수로 보여 준다.

type RoleFilter = "all" | "ADMIN" | "USER";

const kst = (iso: string | null) =>
  iso ? new Date(iso).toLocaleString("ko-KR", { timeZone: "Asia/Seoul", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false }) : "-";

function useDebounced<T>(value: T, ms = 300): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

function RoleBadge({ u }: { u: AdminUser }) {
  if (u.role === "ADMIN") return <Badge variant="violet"><ShieldCheck className="mr-1 size-3" />admin</Badge>;
  if (u.managed_systems > 0) return <Badge variant="info">시스템 담당자</Badge>;
  return <Badge variant="secondary">일반 사용자</Badge>;
}

export function UsersPage() {
  const [q, setQ] = useState("");
  const query = useDebounced(q);
  const [role, setRole] = useState<RoleFilter>("all");
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(20);
  useEffect(() => setPage(1), [query, role, size]);
  const users = useAdminUsers({ q: query || undefined, role: role === "all" ? undefined : role, page, size });
  const data = users.data;

  const [target, setTarget] = useState<{ u: AdminUser; to: "ADMIN" | "USER" } | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const change = useAction((t: { id: number; role: "ADMIN" | "USER" }) => put<AdminUser>(`/admin/users/${t.id}/role`, { role: t.role }));

  const confirm = async () => {
    if (!target) return;
    const r = await change.mutateAsync({ id: target.u.id, role: target.to }).catch(() => null);
    if (r) {
      setDone(`${r.name} 님을 ${r.role === "ADMIN" ? "admin으로 올렸습니다" : "일반 사용자로 내렸습니다"}. 다음 화면 이동부터 바로 적용됩니다.`);
      setTarget(null);
    }
  };

  if (users.isLoading) return <Loading />;

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader className="flex-row flex-wrap items-center justify-between gap-3">
          <div>
            <CardTitle>사용자 관리</CardTitle>
            <CardDescription>
              전체 {data?.total.toLocaleString() ?? 0}명 · admin {data?.admins ?? 0}명. admin은 모든 시스템의 승인 · 관리와 이 화면을 쓸 수 있습니다. 시스템 담당자는 담당 시스템이 있으면 자동으로 됩니다.
            </CardDescription>
          </div>
          <div className="flex w-full flex-wrap items-center gap-2 sm:w-auto">
            <Tabs<RoleFilter>
              value={role}
              onChange={setRole}
              items={[
                { value: "all", label: "전체" },
                { value: "ADMIN", label: "admin" },
                { value: "USER", label: "일반" },
              ]}
            />
            <SearchInput value={q} onChange={setQ} placeholder="이름, 이메일" className="w-full sm:w-60" />
          </div>
        </CardHeader>
        <CardContent className="space-y-3">
          <ErrorNote error={users.error} />
          {done && <p className="rounded-2xl bg-[#e6f6ea] px-4 py-2.5 text-sm text-[#1e6b34]">{done}</p>}
          <Table className="whitespace-nowrap text-[13px]">
            <THead>
              <TR>
                <TH>사용자</TH>
                <TH>권한</TH>
                <TH>담당 시스템</TH>
                <TH>로그인 방식</TH>
                <TH>가입</TH>
                <TH>마지막 로그인</TH>
                <TH className="text-right">권한 변경</TH>
              </TR>
            </THead>
            <TBody>
              {(data?.items ?? []).map((u) => {
                const lastAdmin = u.role === "ADMIN" && (data?.admins ?? 0) <= 1;
                return (
                  <TR key={u.id} className={u.is_active ? "" : "opacity-55"}>
                    <TD>
                      <div className="flex items-center gap-2.5">
                        <span className="grid size-8 shrink-0 place-items-center rounded-full bg-gradient-to-br from-[#2f6bff] to-[#7d5cf5] text-[12px] font-bold text-white">{u.name[0]}</span>
                        <span className="leading-tight">
                          <span className="block font-bold">
                            {u.name}
                            {u.is_me && <span className="ml-1.5 text-[11px] font-medium text-primary">(나)</span>}
                            {!u.is_active && <span className="ml-1.5 text-[11px] font-medium text-muted-foreground">사용 중지</span>}
                          </span>
                          <span className="block font-mono text-[11.5px] text-muted-foreground">{u.email}</span>
                        </span>
                      </div>
                    </TD>
                    <TD><RoleBadge u={u} /></TD>
                    <TD>{u.managed_systems ? `${u.managed_systems}개` : "-"}</TD>
                    <TD>{u.auth_provider === "GOOGLE" ? "Google" : "이메일"}</TD>
                    <TD className="text-muted-foreground">{kst(u.created_at).slice(0, 12)}</TD>
                    <TD className="text-muted-foreground">{kst(u.last_login_at)}</TD>
                    <TD className="text-right">
                      {u.role === "USER" ? (
                        <Button size="sm" variant="outline" disabled={!u.is_active} title={u.is_active ? "admin 권한을 줍니다" : "사용 중지된 사용자는 올릴 수 없습니다"}
                          onClick={() => { setDone(null); change.reset(); setTarget({ u, to: "ADMIN" }); }}>
                          <ArrowUpCircle /> admin으로
                        </Button>
                      ) : (
                        <Button size="sm" variant="ghost" disabled={u.is_me || lastAdmin}
                          title={u.is_me ? "자기 자신의 admin 권한은 내릴 수 없습니다" : lastAdmin ? "마지막 admin은 내릴 수 없습니다" : "일반 사용자로 내립니다"}
                          onClick={() => { setDone(null); change.reset(); setTarget({ u, to: "USER" }); }}>
                          <ArrowDownCircle /> 일반으로
                        </Button>
                      )}
                    </TD>
                  </TR>
                );
              })}
              {data && data.items.length === 0 && (
                <TR>
                  <TD colSpan={7} className="py-10 text-center text-muted-foreground">조건에 맞는 사용자가 없습니다.</TD>
                </TR>
              )}
            </TBody>
          </Table>
          <Pager page={page} size={size} total={data?.total ?? 0} onPage={setPage} onSize={setSize} loading={users.isFetching} />
        </CardContent>
      </Card>

      {target && (
        <Modal title={target.to === "ADMIN" ? "admin 권한 주기" : "admin 권한 내리기"} onClose={() => setTarget(null)}>
          <div className="space-y-4 text-[14px] leading-relaxed">
            <p>
              <b>{target.u.name}</b> <span className="font-mono text-[12.5px] text-muted-foreground">({target.u.email})</span> 님을{" "}
              <b>{target.to === "ADMIN" ? "admin으로 올립니다" : "일반 사용자로 내립니다"}</b>.
            </p>
            <p className="rounded-xl bg-[#f5f6f8] px-3 py-2.5 text-[13px] text-muted-foreground">
              {target.to === "ADMIN"
                ? "admin은 모든 시스템의 구독 · Tool 신청 승인, 자산 운영 전환, 컨설팅 문서 · 사용자 관리를 할 수 있습니다. 변경은 감사 로그에 남습니다."
                : target.u.managed_systems > 0
                  ? `admin 권한만 없어집니다. 담당 시스템 ${target.u.managed_systems}개가 있으므로 시스템 담당자로 남습니다. 변경은 감사 로그에 남습니다.`
                  : "admin 권한이 없어지고 일반 사용자가 됩니다. 변경은 감사 로그에 남습니다."}
            </p>
            <ErrorNote error={change.error} />
            <div className="flex justify-end gap-2">
              <Button variant="ghost" onClick={() => setTarget(null)}>취소</Button>
              <Button onClick={confirm} disabled={change.isPending} className={target.to === "USER" ? "bg-[#d70015] shadow-none hover:bg-[#b80012]" : undefined}>
                {change.isPending && <Loader2 className="animate-spin" />}
                {target.to === "ADMIN" ? "admin으로 올리기" : "일반으로 내리기"}
              </Button>
            </div>
          </div>
        </Modal>
      )}
    </div>
  );
}
