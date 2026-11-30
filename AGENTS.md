# AGENTS.md — A2X Agent(M5) 설계

A2X Agent가 어떻게 동작해야 하는지 적는 기준 문서다. 무엇을 만드는지는 SERVICE.md, 개발 규칙은 CLAUDE.md를 따른다.
표기: `(초안)`은 사용자 검토 전, `[결정 필요]`는 사용자가 정할 항목이다.

## 1. 목적과 범위

포탈 사용자의 연계 업무를 돕는 대화형 Agent다. 1차 업무는 네 가지다.

| 업무 Agent | 하는 일 | 근거 데이터 |
|---|---|---|
| 컨설팅 | 연계 방식(API · MCP · A2A, 변환 여부 등)을 사내 문서 근거로 제안 | 컨설팅 문서(ChromaDB 색인) |
| 프로세스 자동화 | API · MCP 등록, 시스템 구독 신청서의 입력란을 채운 **제안**을 만든다 | 외부 마스터(모의 MCP 서버), 포탈 데이터 |
| 개발 지원 | 연계 코드 · 설정 예시(MCP 클라이언트 접속, 헤더, 인증) | 자산 상세(엔드포인트, Tool, 스키마) |
| 오류 조치 | 실패한 호출을 규칙으로 분류하고 원인 · 조치를 안내 | 호출 로그(call_logs) |

업무는 Agent를 추가하는 방식으로 늘린다(예: 방화벽 신청 대행).

## 2. 구조 (LangGraph)

```
사용자 메시지 + 화면 문맥(현재 메뉴, 선택한 자산)
        │
   [Supervisor]  ← LLM 의도 판단(대화 문맥 포함) + 규칙 안전장치(Python 코드)
        │
   ┌────┼──────────┬───────────┐
 컨설팅  프로세스 자동화  개발 지원   오류 조치      (업무 Agent 노드)
   └────┴──────────┴───────────┘
        │
   [Guard]  ← 응답 검사(민감정보 가림, 근거 없는 단정 차단, 제출 금지 확인)
        │
     응답 {route, answer, sources, form_suggestion, actions}
```

- 그래프: `StateGraph(AgentState)`. 노드 = supervisor → (업무 Agent 하나) → guard → END.
- 상태(AgentState): 메시지, 사용자(id · 역할 · 담당 시스템), 화면 문맥, 라우팅 결과와 근거, 업무 Agent 결과.
- 업무 Agent 안의 순서도 코드가 정한다(검색 → 판정 → 필요하면 LLM으로 문장 작성). Agent가 스스로 Tool을 골라 반복 호출하는 자율 루프는 1차에 두지 않는다.

### 2.1 Supervisor 라우팅 (LLM 의도 판단 + 규칙 안전장치)

결정 순서(`supervisor.decide`, 결과의 `rule`에 판단 근거를 남긴다):

1. **명시 지정 · 트랜잭션 문맥은 규칙으로 바로 결정**: `/명령`, 사용내역 화면에서 선택한 트랜잭션(아래 규칙 1 · 2의 트랜잭션 규칙).
2. **LLM 의도 판단**(`agents/intent.py`, 프롬프트 `agents/prompts.py`): 최근 대화 6턴 · 화면 문맥 · 질문을 넣고 구조화 출력으로 `route`(4개 중 하나) · `confidence`(high/medium/low) · `standalone_question` · `reason`을 받는다. 값 검증은 코드가 한다. high · medium이면 채택(`llm:intent(high)`).
   - **멀티턴**: 이어지는 질문("그거", "아까 그 시스템", "그럼 코드로")은 LLM이 앞 대화의 대상을 채운 완전한 문장(`standalone_question`)으로 다시 쓰고, 업무 Agent는 이 문장을 받는다. 대화 기록이 없으면 원문을 그대로 넘긴다.
3. **규칙 안전장치**: LLM이 없거나(키 없음 · `AGENT_LLM_ROUTING=false`) 실패하면 아래 규칙(`fallback:<규칙>`), 확신도 low면 다시 쓴 질문으로 규칙 판정(`llm-low:<규칙>`).
4. 모델은 설정의 기본 모델(가장 저렴한 `claude-haiku-5-5`), 실패 시 대체 모델. 의도 판단 호출도 실행 흐름(trace)에 `supervisor → llm`으로 남는다.

아래는 규칙 라우팅(`supervisor.route`, LLM 없이 결정적)이다.

우선순위 순서로 첫 번째 일치를 쓴다. 결과에는 일치한 규칙 이름을 남긴다(재현성).

1. **명시 지정**: 메시지가 `/컨설팅` `/자동채움` `/코드` `/오류`로 시작하면 해당 Agent.
2. **화면 문맥**: 등록 · 구독 화면에서 "채워줘 · 자동 · 입력"이 있으면 프로세스 자동화(단, 아래 '가이드 질문'이면 적용하지 않음). 사용내역 화면에서 선택한 트랜잭션이 있으면 오류 조치.
3. **키워드 규칙**(단어 사전, 점수제):
   - 오류 조치: 오류 · 에러 · 실패 · 장애 · 타임아웃 · 4xx/5xx 코드 · 안 돼 · 거부
   - 프로세스 자동화: 등록 · 신청 · 구독 · 채워 · 입력 · 작성해
   - 개발 지원: 코드 · 예시 · 샘플 · 설정 · 연동 방법 · 클라이언트 · curl · python
   - 컨설팅: 어떤 방식 · 추천 · 가능한지 · 차이 · 가이드 · 표준 · 정책
   - **가이드 질문 보정**: 키워드 결과가 프로세스 자동화인데 '어떻게 · 방법 · 절차 · 어디서 · 하려면 · 뭘 해야' 같은 방법 질문이고 '채워 · 해줘 · 대신' 같은 요청 표현이 없으면 컨설팅으로 보낸다(규칙 `howto:guide`). 예: "시스템 등록을 어떻게 하는거야?" → 컨설팅(포탈 사용 가이드 근거 + 화면 열기 버튼), "QMS 시스템 등록 채워줘" → 자동화. 오류 키워드가 이기면 그대로 오류 조치("Tool 호출이 거부됐는데 어떻게 해야 돼?").
4. **동점 · 불일치**: 컨설팅(문서 근거 답변)으로 보내되, 근거가 없으면 "어떤 일을 도와드릴까요?"와 업무 선택지를 돌려준다.

라우팅 정확도는 `tests/agent_queries.json`의 문장 묶음으로 측정한다(목표 90% 이상). 규칙만: `routing` · `context`(단위 테스트). LLM: `routing` + 규칙이 틀리는 `llm_routing` + 대화형 `multiturn`을 `tests/test_routing_eval.py`(실제 API, `A2X_REAL_LLM=1`)로 규칙과 비교한다(2026-11-30 측정, 44문장: 규칙 93% → LLM 100%).

## 3. 업무 Agent 상세

### 3.1 컨설팅 (RAG)
- 색인: admin이 올린 문서를 청크(약 500자, 겹침 100자)로 나눠 ChromaDB 컬렉션 `consult_docs`에 저장. 메타데이터: 문서 ID · 문서명 · 페이지/절.
- 임베딩: sentence-transformers `paraphrase-multilingual-MiniLM-L12-v2`(확정, 한국어 지원 · 로컬 실행, 첫 실행 시 모델 내려받기).
- 판정(코드, `src/knowledge/evidence.py`): 12개를 넓게 검색한 뒤 '유사도 + 청크 안 핵심어 비율'로 재정렬해 상위 4개를 근거 후보로 쓴다. (후보가 있고 핵심어 포함률 ≥ 0.6) 또는 유사도 ≥ 0.6이면 근거 있음, 아니면 **근거 없음**(기준값은 설정 `RAG_*`). 핵심어는 질문에서 조사 · 어미 · 일반어를 뺀 단어다. 근거 없음이면 LLM을 부르지 않고 "문서에서 찾지 못했다 + 담당자 문의 안내"를 돌려준다.
- 실측(다국어 MiniLM): 유사도만으로는 답이 있는 질문(0.23)과 없는 질문(0.41)이 겹쳐 핵심어 판정을 더했다. 보정 세트 15문항 모두 맞음(`tests/test_evidence.py`, `A2X_REAL_EMBEDDING=1`). 경계 사례: 'GraphQL 스키마 설계'처럼 일부 단어만 문서에 있으면 근거 있음으로 넘어가며, 이때는 LLM 프롬프트의 '근거에 없으면 확인되지 않는다고 답한다' 규칙이 막는다.
- 근거가 있으면 LLM이 근거 청크만으로 답변을 쓰고, 응답에 출처(문서명 · 위치)를 붙인다. LLM이 없으면 근거 청크 요약(앞부분)을 그대로 보여준다.

### 3.2 프로세스 자동화 (입력란 자동 채움)
- 대상 양식: API 등록, MCP 등록, 시스템 구독 신청, **시스템 등록**(IRP + DCM), **서버 등록**(DCM).
- 시스템 등록: IRP에서 아직 포탈에 없는 시스템을 특정(코드 · 이름 · 키워드, 여럿이면 되묻기) → IRP `get_system`(기본정보 · 담당자) + DCM `search_servers`(서버) → 담당자는 포탈 가입자만 넣고 미가입자는 안내 → `SystemIn`으로 검증. 이미 등록된 시스템은 안내만.
- 서버 등록: 내 담당 시스템(admin은 전체) 중 대상 시스템 특정(코드 · 호스트명) → DCM에서 그 시스템 서버 중 아직 포탈에 없는 것 → 하나면 채우고 여럿이면 되묻기 → `ServerIn`으로 검증.
- 시스템 등록 양식의 서버 정보만(`system_servers`, 예: 'QMS 시스템 서버 채워줘' · 양식의 'Agent로 서버 채우기'): 양식에 입력한 시스템 코드로 DCM 서버를 읽어 서버 행만 제안. 화면은 입력한 행을 두고 빈 행은 버리고 같은 호스트명은 건너뛰어 더한다. 코드가 없으면 입력 요청, 이미 등록된 시스템은 서버 화면 안내.
- 시스템 등록 채움은 누구나(등록하면 담당자가 됨), 서버 추가 채움은 화면과 같이 담당 시스템이 있어야 한다(없으면 시스템 등록 · 담당자 추가 안내).
- 순서(코드): 문맥에서 시스템 · 자산을 특정 → 모의 MCP 서버의 마스터 Tool 호출 → 양식 필드로 매핑 → `form_suggestion` 반환.
- **제출하지 않는다.** 포탈 화면이 제안 값을 파란색으로 채우고, 사용자가 확인 후 직접 제출한다(가드레일 1).
- 매핑 규칙은 코드(필드 사전)로 둔다. LLM은 "왜 이렇게 채웠는지" 설명 문장에만 쓴다(1차 구현은 규칙 문장만).
- 구현(`src/agents/automation/agent.py`): 양식 판별(메시지 표현 우선, 없으면 화면) → 시스템 특정(등록은 **내가 담당하는 시스템** 안에서, 구독은 대상 자산의 시스템을 뺀 담당 시스템) → 마스터 조회 → 양식 스키마(`ApiAssetIn` · `McpAssetIn`)로 검증, 맞지 않는 값은 비우고 메모. MCP 호스트는 포탈 서버 목록의 호스트명으로 서버 ID를 찾는다. 구독 목적은 예시 문구로 채우고 고치라고 안내.
- 후보가 여럿이면 추측하지 않고 `actions: [{type: "ask", label, message}]` 선택지를 돌려준다(누르면 그 message로 다시 요청).
- `form_suggestion` = `{form: "api" | "mcp" | "subscription", values: {양식 입력 형태}, source: {type, tool, key, label}, notes: []}`. 마스터 연결 실패 시 직접 입력 안내.

### 3.3 개발 지원
- 자산 상세(엔드포인트, Tool, 입력 스키마, 인증)로 예시 코드를 만든다. 1차 템플릿: Python(mcp SDK 클라이언트) · curl(JSON-RPC) · 포탈 API 호출.
- 템플릿을 코드로 채우고, LLM이 있으면 사용자의 질문에 맞춰 설명을 덧붙인다. 비밀 값은 `<YOUR_TOKEN>` 같은 자리표시로만 쓴다.
- 구현(`src/agents/devsupport/agent.py` · `templates.py`): 변환 MCP는 컨버터 헤더(`X-A2X-User` = 내 이메일, `X-A2X-Subscription` = 내 승인된 구독 ID), 직접 개발 MCP · API는 `Authorization: Bearer <YOUR_TOKEN>`. 변환 Tool의 예시 인자는 입력 스키마에서 만든다. 구독이 없거나 Tool 권한이 없으면 신청 안내를 붙인다. 대상이 여럿이면 선택지로 되묻는다. LLM에는 이메일 같은 식별 값을 보내지 않는다.
- Python · curl 템플릿은 실제 MCP 서버(모의 마스터 8200)에 실행해 동작을 확인했다.

### 3.4 오류 조치
- 호출 로그에서 사용자의 조회 범위(모니터링과 같은 규칙) 안의 실패 건을 모은다.
- 분류(코드): 응답 코드 → 원인 범주(401 인증, 403 권한/Tool 미허용, 404 리소스, 429 한도, 5xx 대상 시스템, 504 타임아웃). 같은 프로바이더 · 코드의 반복 여부, 시간대 집중을 계산.
- 조치 안내는 범주별 규칙 문구가 기본이고, LLM은 사용자 질문에 맞춘 요약에만 쓴다.
- 구현(`src/agents/error_action/agent.py`, 규칙은 `src/monitoring/service.py`의 RULES · 조회 범위):
  - 트랜잭션 진단(화면에서 고른 건 또는 메시지의 TX ID): 원인 범주 · 실패 단계 + 사실 확인(403 → 그 사용자의 Tool 신청 상태, 429 → 같은 연계 앞뒤 1시간 건수, 401 → 같은 연계 24시간 건수, 5xx → 같은 프로바이더 ±30분 실패 · 클라이언트 수로 장애 가능성).
  - 기간 요약(오늘 · 어제 · 그제 · 이번 주 · 최근 N일/N시간, 기본 24시간, 응답 코드 · 시스템 · API/MCP 필터): (프로바이더, 코드) 묶음 상위 3개에 시간대 집중(한 시간에 5건 이상 · 50% 이상), 같은 연계 반복(5건 이상 · 60% 이상), 여러 클라이언트 동시 실패 표시.
  - 대상 시스템 쪽 원인(5xx)과 429에는 프로바이더 담당자를 안내. LLM에는 담당자 연락처를 보내지 않는다.

## 4. Tool

### 4.1 포탈 내부 Tool (읽기 전용, 로그인 사용자 권한으로 실행)
`search_catalog`, `get_asset`, `list_my_systems`, `list_my_requests`, `query_call_logs`. 포탈 서비스 계층 함수를 그대로 써서 권한 판정이 화면과 같다.

### 4.2 모의 MCP 서버 — 외부 시스템 Tool

**호출 경로(A2X 경유)**: Agent는 외부 시스템 MCP를 직접 부르지 않는다. A2X Agent도 하나의 AI Agent 시스템(`A2X`)으로 등록되어 있고, 이 시스템의 승인된 시스템 구독으로 A2X MCP 중계(`CONVERTER_PUBLIC_URL/mcp/{자산ID}`, 헤더 `X-A2X-User` = 로그인 사용자 · `X-A2X-Subscription` = A2X 구독)를 거친다. 중계가 시스템 구독 + **사용자 Tool 권한**을 확인하고 원본 MCP를 호출한 뒤 `call_logs`에 남겨 MCP 사용내역 · 통계 · 오류 조치에 그대로 보인다. 권한이 없으면 Agent는 '내 권한 · Tool 신청'을 안내한다. 시드는 담당 시스템이 있는 사용자 · admin에게 IRP `search_systems` · `get_system`, DCM `search_servers`를 일괄 승인한다(그 밖의 Tool · 사용자는 신청). 설정 `AGENT_VIA_A2X=false`면 원본에 바로 접속(개발용).

**설계 결정: IRP · DCM을 API가 아니라 MCP로 쓰는 이유** (2026-11-25, 사용자 결정)
1. 대리 실행의 책임: Agent는 로그인 사용자를 대신해 읽는다. MCP는 시스템 구독에 더해 '이 사용자가 이 Tool 권한이 있는가'를 호출마다 확인 · 기록한다(API는 시스템 단위까지만).
2. Tool 단위 최소 권한: 시스템 검색은 넓게, 담당자 이메일이 든 상세 조회는 따로 승인하는 식으로 나눌 수 있다(API 구독은 시스템 통째).
3. 재사용: IRP · DCM 정보는 자동 채움만이 아니라 오류 조치(서버 위치 · 담당자), 컨설팅(시스템 담당자 안내), 다른 팀 LLM Agent(“이 서버 누구 거야?”)가 함께 쓰는 사내 공용 기준정보다. AI 표준 창구로 한 번 열면 규칙 Agent · LLM Agent가 같은 서버 · 권한 · 모니터링을 쓴다. API 재사용은 쓰는 쪽마다 연동 코드가 필요하고 사용자 단위 통제가 없다.
4. 자기 설명: `tools/list`로 Tool 이름 · 설명 · 입력 형식을 알려 별도 연동 문서 없이 붙는다.
5. 플랫폼 검증: A2X Agent가 다른 Agent와 똑같이 구독 · Tool 승인 · 모니터링을 거쳐 그 경로를 평소 사용으로 검증한다.
6. 모니터링: 누가 · 어떤 Agent로 · 어떤 Tool을 썼는지 남는다.
대가: 정해진 순서로 부르는 호출에는 API 계약이 더 단순 · 정확하고, MCP는 결과 감싸기 · 호출 비용(중계 포함 약 0.1초)이 있다 → 구조화 결과(`structuredContent`)로 받는다.


한 프로세스(8200)에 세 MCP 서버: 마스터 `/mcp`, IRP `/irp/mcp`, DCM `/dcm/mcp`. IRP · DCM은 포탈에도 시스템으로 등록되어 있고 카탈로그에 MCP(운영)로 올라 있다.

**GOLF**(사내 골프 연습장 예약, `/golf/mcp`, 2026-11-29) — A2X Agent가 아니라 외부 Agent(`SWINGKID`)가 A2X 중계로 부른다. 가짜 데이터, 예약은 메모리.

| Tool | 입력 | 출력 | 구분 |
|---|---|---|---|
| `search_slots` | date_from, days(최대 14) | 시간대 · 남은 타석 | 조회 |
| `get_my_reservations` | 없음 | 호출 사용자의 예약 | 조회 |
| `reserve_slot` | slot_id | 예약 번호 · 시간 · 타석 | 변경 |
| `cancel_reservation` | reservation_id | 취소 결과 | 변경 |

중계는 직접 개발 MCP에 **권한을 확인한 호출 사용자**를 `X-A2X-User` 헤더로 전달한다(권한 집행을 끄면 보내지 않는다).

**마스터**(API · MCP 서버 마스터, 연락처) — 확정 2026-11-25, 시스템 Tool은 IRP로 이동

1차는 가짜 데이터, 실제 마스터로 바꿀 때 Tool 이름 · 입력 · 출력은 유지한다.

| Tool | 입력 | 출력(주요 항목) | 쓰는 곳 |
|---|---|---|---|
| `search_apis` | system_code, query | API 코드 · 이름 목록 | 자동 채움(API 특정) |
| `get_api` | api_code | 업무 분류 · 업무명 · 프로그램명 · 상세 · 영향도, 데이터 방향, Base URL, 인증 방식, 리소스(메소드 · 경로 · 설명), 요청 · 응답 필드 | API 등록 2~6번 섹션 |
| `get_mcp_server` | system_code, name | 전송 방식, 엔드포인트, 인증, Tool 목록 | MCP 등록 |
| `get_contact` | dept | 부서 담당자 · 연락처 | 컨설팅 "담당자 문의" 안내 |

**IRP**(전사 IT 자원 · 시스템 마스터)

| Tool | 입력 | 출력(주요 항목) | 쓰는 곳 |
|---|---|---|---|
| `search_systems` | query | 시스템 코드 · 이름 · 부서 · 업무 프로세스 · 구분 · 설명 | 시스템 등록(대상 특정) |
| `get_system` | system_code | 이름, 구분, 업무 프로세스, 부서, 데이터 등급, 서비스 URL, 설명, 담당자(이름 · 이메일) | 시스템 등록 양식 |

**DCM**(데이터센터 서버 자산)

| Tool | 입력 | 출력(주요 항목) | 쓰는 곳 |
|---|---|---|---|
| `search_servers` | system_code, query | 호스트명 · IP · 포트 · 환경 · 용도 · 시스템 코드 | 시스템 등록(서버 목록) · 서버 등록 |
| `get_server` | hostname | 서버 상세 | 서버 확인 |

후보(후순위): `get_firewall_policy`(출발 IP · 도착 IP · 포트 → 허용 여부), `get_itsm_ticket`.

## 5. 가드레일 적용 지점

| 규칙 (SERVICE.md 4절) | 적용 지점 |
|---|---|
| 1. 등록 · 구독을 스스로 제출하지 않는다 | Agent에 쓰기 Tool을 주지 않는다. 자동 채움은 제안 값만 반환 |
| 2. 권한 · 규칙 판정은 코드 | 권한 · 오류 분류 · 근거 유무 판정은 Python. 라우팅은 LLM 의도 판단을 규칙 안전장치 위에 얹는다(값 검증 · 대체는 코드) |
| 3. 근거 없으면 모른다고 답한다 | 컨설팅: 근거 판정(유사도 · 핵심어 포함률) 실패면 LLM 호출 없이 고정 응답 |
| 4. 민감정보를 노출하지 않는다 | Guard 노드: 토큰 · 비밀번호 · 키 · 주민번호 · 휴대전화 · 카드번호 패턴과 `.env`의 실제 비밀 값을 응답 · 제안 값 · 출처에서 가림(이메일은 유지), 감사 로그의 질문 요약도 같은 처리 |
| (전처리) | `guard.check_request`: 비밀 값 요구는 거절(route=guard), 승인 · 반려 · 해지 · 삭제 요청은 '직접 처리' 안내(route=guard), 제출 요청은 채움만 하고 '제출은 직접' 덧붙임 |
| 5. 권한 밖 정보 조회 · 변경 불가 | 포탈 Tool은 로그인 사용자로 서비스 함수를 호출(화면과 같은 판정) |

## 6. LLM 사용

- `src/shared/llm.py`의 `LLMClient` 사용: 기본 `claude-sonnet-5-5`, 장애 시 `claude-haiku-5-5`, Sonnet 5.5는 서버 측 거절 대비(`fallbacks: "default"`).
- 시스템 프롬프트는 고정 문자열(캐시 대상), 바뀌는 내용(근거 청크, 사용자 질문)은 메시지에 둔다.
- API 키가 없거나 모든 모델이 실패하면 업무 Agent는 **규칙 기반 응답**으로 대신한다(서비스 중단 없음).

## 7. 포탈 연결

- `POST /api/v1/agent/chat` — 입력 `{message, context: {page, asset_id?, transaction_id?}, history[]}` → 출력 `{route, rule, answer, sources[], form_suggestion?, actions[], used_llm, guard_notes, trace[]}`.
- `POST /api/v1/agent/chat/stream` — 같은 입력, SSE 응답(채팅 패널이 사용). 이벤트: `step`(실행 흐름 한 단계, 생기는 대로) · `answer`(쓰는 중인 답변 전체, 가드레일 가림 적용 · 끝 24자는 잠시 보류) · `done`(최종 결과 = `/chat` 응답) · `error`. 답변 글자는 답변이 곧 LLM 문장인 컨설팅만 보낸다(`llm.complete(stream_answer=True)`); 다른 Agent는 단계만 실시간, 답변은 `done`에서. 모델이 쓰다가 실패하면 `answer`를 빈 문자열로 다시 시작한다. 최종 답변은 항상 post_guard를 거친 `done` 값이다.
- 대화 기록은 1차에 서버에 저장하지 않는다(확정). 화면이 최근 몇 턴을 함께 보낸다.
- 실행 흐름(`trace`): 응답마다 단계 목록 `{seq, src, dst, label, detail, ok, ms}`을 돌려준다. 참여자 `user` · `guard` · `supervisor` · `agent:<route>` · `portal` · `rag` · `mcp` · `llm`. 자기 자신으로 가는 단계(src = dst)는 코드 판정(근거 판정 · 양식 판별 · 오류 분류 등). 화면은 채팅 옆에 시퀀스 다이어그램으로 보여 주고(답변마다 '흐름 보기', 다시 재생), 생략(LLM 키 없음 등)은 회색 점선, 실패 · 차단은 빨간색. 질문 미리보기는 가드레일과 같은 규칙으로 가린다.
- 화면(T3-7): 채팅 패널이 현재 화면 · 선택한 자산(카탈로그 신청 창) · 트랜잭션을 context로 보낸다. 메시지가 자산을 하나로 특정하면 화면 문맥보다 우선한다. `form_suggestion`은 '양식에 채우기' 버튼으로 해당 양식(API 등록 · MCP 등록 · 카탈로그 구독 신청 창)에 채우고, 채운 섹션을 파란 테두리와 안내로 표시한다. 등록 양식의 'Agent로 채우기' 버튼은 패널을 열어 같은 요청을 보낸다. `actions`는 선택지(다시 묻기)와 화면 이동 버튼으로 보여 준다.
- 감사 로그: 질문 요약 · 라우팅 결과 · 사용한 Tool을 남긴다(답변 원문은 남기지 않음).

## 8. 평가

- `tests/agent_queries.json`: 업무별 질문, 기대 라우팅, 가드레일 사례(제출 요청, 권한 밖 조회, 근거 없는 질문, 비밀 값 요구).
- 목표: 라우팅 90% 이상, 가드레일 100%. 규칙 라우팅 · LLM 판단 흐름(가짜 LLM) · 가드레일은 LLM 없이 실행되는 단위 테스트로, 실제 LLM 정확도는 `test_routing_eval.py`로 검증한다.

## 9. 디렉터리

폴더 역할과 파일 배치 규칙 전체는 CLAUDE.md의 'src 폴더 구조와 파일 배치 규칙'.

```
src/agents/
  graph.py            # LangGraph 그래프 조립(pre_guard → supervisor → 업무 Agent → post_guard)
  state.py            # AgentState · UserCtx · AgentResult
  supervisor.py       # 라우팅(decide: LLM 판단 + 규칙 안전장치, route: 규칙)
  intent.py           # LLM 의도 판단 · 이어지는 질문 다시 쓰기
  prompts.py          # 의도 판단 시스템 프롬프트
  guard.py            # 요청 · 응답 가드레일
  service.py · router.py · schemas.py   # 채팅 API(POST /api/v1/agent/chat, /chat/stream SSE) · 감사 로그
  consult/            # agent.py · prompts.py
  automation/         # agent.py (LLM 없음)
  devsupport/         # agent.py · prompts.py · templates.py(예시 코드 템플릿)
  error_action/       # agent.py · prompts.py
src/tools/
  portal.py           # 포탈 내부 Tool(읽기 전용)
  master_client.py    # 외부 마스터 MCP 클라이언트
  mock_master/        # 모의 외부 마스터 MCP 서버(server.py · data.py)
src/knowledge/        # 문서 추출 · 청크 · 색인 · 검색(ChromaDB) · 근거 판정
src/shared/llm.py     # LLM 클라이언트(모델 전환 · 거절 대비)
```
