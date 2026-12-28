# Power BI를 로그인 없는 웹 데모에 보이기 (본 날짜 2026-12-28)

## 근거 수준
- learn.microsoft.com, azure.microsoft.com은 세션의 네트워크 허용 목록 밖이라 열지 못했다(세션 설정에서 허용해야 함). MicrosoftDocs/powerbi-docs 저장소는 404.
- [열람]: 원문을 연 것. [미확인]: 원문 미확인. WebSearch가 돌려준 요약에서 옮겼고, 영어 인용도 요약에 실린 문장이다.


## 1. Power BI MCP 서버
답: 웹에 그릴 수 있는 차트나 리포트 화면을 준다는 설명은 어디에도 없었다. 질의 도구가 돌려주는 것은 DAX 결과 행이다.

| 서버 | 하는 일 | 상태 | 인증 |
|---|---|---|---|
| Authoring(로컬, 옛 이름 Modeling) | 모델 작성·변경, DAX 실행·검증 | GA [미확인]. README에는 상태 표시 없음 | 대화형 로그인, service principal [열람] |
| Authoring(호스티드) | Fabric 작업 영역 모델 작성 | 미리보기 [미확인] | 확인 못 함 |
| Consumption(옛 Remote) | 기존 모델 질의 | 미리보기 [미확인] | 사용자, service principal(테넌트 설정 필요) [미확인] |
| Fabric IQ MCP | Consumption의 권장 후속, 읽기 전용, ExecuteQuery | 확인 못 함 | 위임 OAuth만, service principal 불가 [미확인] |

- [열람] README: "AI assistants can execute and validate DAX queries against your model", "data retrieved by the MCP server (metadata, schemas, or query results) is sent to the MCP client". "The local server doesn't support macOS."
  https://github.com/microsoft/powerbi-modeling-mcp (날짜 없음)
- [미확인] 개요(상태, 구분): https://learn.microsoft.com/en-us/power-bi/developer/mcp/mcp-servers-overview
- [미확인] Execute Query는 DAX를 돌려 행을 에이전트에게 반환, 모델 Build 권한 필요, service principal에는 RLS 미적용. https://learn.microsoft.com/en-us/power-bi/developer/mcp/remote-mcp-server-tools
- [미확인] Consumption 설정: 테넌트 설정, Build 권한, "Power BI MCP servers require your workspace to be assigned to a Fabric capacity"(Fabric 평가판 가능), Generate Query 도구는 Copilot 라이선스 필요. https://learn.microsoft.com/en-us/power-bi/developer/mcp/remote-mcp-server-get-started
- [미확인] Fabric IQ: https://learn.microsoft.com/en-us/fabric/iq/connectors/fabric-iq-mcp
- 로컬 서버의 라이선스 등급은 README에 없다(EULA 동의, 모델 Write 권한만 언급) [열람].

## 2. 로그인 없는 방문자에게 리포트 보이기

### Publish to web
- 방문자는 라이선스도 로그인도 없다. "Publicly published reports don't require authentication to view them." [미확인]
- 만드는 쪽: My Workspace에서는 "a Microsoft Power BI license", 작업 영역에서는 Pro 또는 PPU [미확인]. "My Workspace는 무료 라이선스로 된다"는 내 추론.
- 계정: Power BI 서비스 가입에는 회사·학교 메일이 필요하고 Gmail 같은 개인 메일은 안 된다. 대안으로 Microsoft 365 평가판의 onmicrosoft.com 계정 [미확인].
- 공개 범위: 인터넷의 누구나 볼 수 있다 [미확인].
- 지원하지 않음 [미확인]: RLS 리포트, DirectQuery·Live Connection, 공유받은 리포트, 페이지를 매긴 리포트, Power BI 의미 모델 기반 복합 모델. 코드를 만든 사람이 리포트 접근을 유지해야 한다.
- 관리자가 테넌트 설정으로 끄거나 "기존 코드만 허용"으로 제한할 수 있다 [미확인].
- https://learn.microsoft.com/en-us/power-bi/collaborate-share/service-publish-to-web
- https://learn.microsoft.com/en-us/fabric/admin/service-admin-portal-embed-codes (관리자)
- https://learn.microsoft.com/en-us/power-bi/fundamentals/service-self-service-signup-purchase-for-power-bi

### Embedded "embed for your customers"
- 최종 사용자 라이선스 불필요. 운영에는 용량(F, A/EM, P)이 필요하고 작업 영역을 용량에 배정해야 한다. 작성자는 Pro/PPU. 평가판 embed token은 개발용이고 수가 제한된다 [미확인].
  https://learn.microsoft.com/en-us/power-bi/developer/embedded/move-to-production , https://learn.microsoft.com/en-us/power-bi/developer/embedded/embedded-capacity
- 가장 낮은 가격(지역별로 다름, 모두 [미확인]):
  - Fabric F2 종량제: 월 $262.80(예약 약 $156.33), 일시 중지하면 그동안 과금 없음. https://azure.microsoft.com/nb-no/pricing/details/microsoft-fabric/
  - A1: Azure 문구는 "약 $1/시간부터". 가격 칸은 비어 정확한 단가 확인 못 함. https://azure.microsoft.com/en-us/pricing/details/power-bi-embedded/
  - 제3자 자료의 A1 월 약 $736은 같은 글의 다른 수치와 맞지 않는다. https://www.thoughtspot.com/data-trends/embedded-analytics/power-bi-embedded-pricing
- [열람] 사용자 라이선스: Free($0, 리포트 공유 불가), Pro $14, PPU $24(사용자·월, 연간 결제). https://www.microsoft.com/en-us/power-platform/products/power-bi/pricing

## 3. executeQueries (서버가 결과 데이터만 받기)
답: 가능. 받은 행을 웹의 기존 차트로 그리는 구조가 된다(내 추론). 아래는 모두 [미확인].
- Pro, PPU, Premium/Fabric에서 동작(후속 API인 Execute DAX Queries(Arrow)는 Premium/Fabric 용량 전용).
- 제한: 호출당 질의 1개·테이블 1개, DAX만(MDX, INFO, DMV 불가), 100,000행 또는 1,000,000값, 15MB, 사용자당 분당 120회.
- service principal: 지원. 단 테넌트 설정 "Allow service principals to use Power BI APIs"가 필요하고, RLS 또는 SSO 데이터셋은 불가.
- https://learn.microsoft.com/en-us/rest/api/power-bi/datasets/execute-queries
- https://learn.microsoft.com/en-us/rest/api/power-bi/datasets/execute-dax-queries
- 확인 못 함: 호출자에게 필요한 데이터셋 권한(Read/Build)의 원문, Pro 작업 영역에서 service principal이 실제로 되는지.

## 4. Publish to web iframe에 밖에서 조건 넘기기
답: 안 된다(지원 기준).
- [미확인] 공식 URL 필터 문서가 Publish to web을 URL 필터가 동작하지 않는 곳으로 적는다(SharePoint Online 웹 파트, Teams 등과 함께). https://learn.microsoft.com/en-us/power-bi/collaborate-share/service-url-filters
- 커뮤니티 글 하나가 JavaScript 우회를 언급하나 지원 기능이 아니다. https://community.fabric.microsoft.com/t5/Developer/URL-Filter-to-Publish-to-Web-Report/m-p/678444
- 대안: 리포트 안의 슬라이서를 방문자가 직접 조작하거나, Embedded로 옮긴다.
- 확인 못 함: pageName 같은 다른 URL 매개변수가 공개 embed에서 되는지.

## 그 밖에 확인 못 한 것
- Publish to web의 데이터 갱신·캐시 지연 시간.
- Publish to web 자체의 별도 요금 언급(별도 요금이 있다는 자료는 보지 못함).
