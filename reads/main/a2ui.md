# A2UI 조사 (본 날짜 2026-12-28 UTC)

- 원문 확인: GitHub 저장소 클론(commit 929c45e, 2026-12-28), npm·PyPI 레지스트리 API. `google/A2UI`는 지금 `a2ui-project/a2ui`다.
- 원문 미확인: a2ui.org, developers.googleblog.com(세션 네트워크에서 막힘).
- 아래 `R:경로:줄` = https://github.com/a2ui-project/a2ui/blob/929c45e/경로 의 그 줄.

## 1. 스펙 버전과 상태
결론: 최신은 v1.0이고 안정판(Current)이다. v0.9.1은 previous. 스펙은 major 안에서 호환을 약속하지만, SDK 패키지(0.x)는 호환되지 않는 변경이 잦다.
- "**Version:** 1.0 / **Status:** Current / **Created:** Jun 8, 2026 / **Last Updated:** Dec 15, 2026" `R:specification/v1_0/docs/a2ui_protocol.md:13-16`
- "**This specification is stable.** Breaking changes go into a future major version." `R:specification/v1_0/README.md:5`
- `R:specification/versions.json`: v1.0 "current", v0.9.1 "previous".
- v0.9→v1.0은 호환되지 않는다(envelope·바인딩 `@` 접두 등). `R:specification/v1_0/docs/evolution_guide.md`
- v1.0 발표일: 확실하지 않음. 검색 요약이 2026-11-11(ai-tldr https://ai-tldr.dev/releases/google-a2ui-1-0/)과 12-07(AI Weekly https://aiweekly.co/alerts/google-ships-a2ui-10-with-bidirectional-function-calls-atlassian-and-bytedance)로 갈린다. 원문 미확인.
- "BREAKING" 문자열이 든 줄: react CHANGELOG 14, web_core 55, python a2ui_core 47(전체 이력). `@a2ui/react`는 0.8.0(2026-03-17)부터 0.17.3(12-24)까지 나왔고 12월에만 4번 배포.

## 2. React 렌더러
결론: 공식 `@a2ui/react`가 있다. 0.17.3(2026-12-24), peer React 17~19, `zod ^3.25.76`, 의존 `@a2ui/web_core ^0.19.1`. v0.9·v0.9.1·v1.0(레거시 v0.8은 `/v0_8`)을 그린다.
- 근거: https://registry.npmjs.org/@a2ui/react , "Renders A2UI v0.9, v0.9.1 and v1.0 surfaces from the same package" `R:typescript/renderers/react/README.md:6-12`
- 사용 흐름: `MessageProcessor([catalog])`에 메시지를 넣고 `<A2uiSurface>`로 그린다. `R:typescript/renderers/react/README.md:44-105`
- Next.js 관련:
  - 배포본(0.17.3 tarball)에서 `'use client'` 문자열을 찾지 못했다(직접 확인). Client Component 파일에서 감싸야 할 것으로 보인다(추론).
  - 기본 catalog는 서버 렌더링되지 않는다: "the basic catalog no longer server-renders, since custom elements produce no markup outside a browser." `R:typescript/renderers/react/CHANGELOG.md:56`
  - `useSyncExternalStore`를 server snapshot 없이 부른다(`R:typescript/renderers/react/src/A2uiSurface.tsx:100`). SSR 중 surface를 그리면 React 18+에서 오류가 날 수 있다(추론, 실행 안 함).
  - 공식 저장소의 Next.js 이슈는 찾지 못했다(GitHub API 검색 실패). 실제 Next.js 빌드는 시험하지 않았다.
- 대안: `@copilotkit/a2ui-renderer` 1.93.2(2026-12-26)는 `@a2ui/web_core 0.15.0` 고정이라 공식 최신보다 뒤. `@ag-ui/client` 1.0.8(12-24)은 전송 계층. `@a2ui/lit` 0.17.3. https://registry.npmjs.org/@copilotkit/a2ui-renderer

## 3. 표와 차트
결론: 기본(basic) catalog에는 표도 차트도 없다. 차트는 별도 VegaChart catalog가 있고, 표는 custom component로 만들어야 한다.
- basic 18종: Text, Image, Icon, Video, AudioPlayer, Row, Column, List, Card, Tabs, Modal, Divider, Button, TextField, CheckBox, ChoicePicker, Slider, DateTimeInput. `R:specification/v1_0/docs/a2ui_protocol.md:1242-1263`
- foundation catalog(v1.0.0-alpha.12, npm 0.1.0, 12-22)에도 Table·Chart 없음. `R:catalogs/foundation/v1/catalog.json`
- VegaChart: `spec`(Vega-Lite JSON), `height`(기본 290). `R:catalogs/vegachart/README.md:16-24`. TypeScript 패키지 `@a2ui/catalog-vegachart`는 저장소에 0.1.0이 있으나 npm 조회는 404(2026-12-28).
- custom 등록 3단계: ① Zod로 API 정의 ② `createComponentImplementation(api, ({props}) => JSX)` ③ `new Catalog(id, '1.0', [컴포넌트들], [함수들])`. `R:typescript/renderers/react/README.md:129-192`, `:262-287`
- 코드 양(추정): 컴포넌트당 스키마 약 10줄 + JSX 본문 + catalog 등록 몇 줄. 표 하나는 대략 40~60줄. 측정하지 않았다.

## 4. LLM 없이 서버가 만들기, 전송
결론: 가능하다. 스트리밍과 A2A는 필수가 아니며, HTTP 응답 하나에 메시지 여럿을 담아도 된다.
- "Regulated or deterministic workflows can also construct wire messages directly in server code ... without an LLM compilation step." `R:docs/site/src/content/docs/concepts/inference-formats.mdx:31`
- "A2UI is transport-agnostic, so these methods can exchange messages over HTTP responses, Server-Sent Events (SSE), WebSockets, A2A, or MCP." `R:docs/site/src/content/docs/guides/client-integration.mdx:578`. Request-Response(HTTP POST) 패턴 `R:specification/v1_0/docs/a2ui_protocol.md:429-452`
- 전송 계층 조건: 순서 보장, 메시지 구분, 메타데이터. `R:specification/v1_0/docs/a2ui_protocol.md:89-98`
- 객체 하나로 감싸는 공식 형식 `{"messages":[...]}`: `R:specification/v1_0/json/agent_to_renderer_list_wrapper.json`. `processMessages`는 배열도 받는다(`R:typescript/core/web_core/src/processing/message-processor.ts:670-674`).
- 최소 예(v1.0, `createSurface` 하나에 컴포넌트와 데이터 포함 `R:specification/v1_0/docs/a2ui_protocol.md:42`):
```json
{"messages":[{"version":"1.0","createSurface":{
 "surfaceId":"answer-1",
 "catalogId":"https://a2ui.org/specification/v1_0/catalogs/basic/catalog.json",
 "components":[{"id":"root","component":"Column","children":["t"]},
               {"id":"t","component":"Text","text":{"@path":"/title"}}],
 "dataModel":{"title":"결과"}}}]}
```
(스펙 예시를 줄인 것. 검증기로 돌리지 않았다. 같은 `surfaceId`는 지우기 전에 다시 만들 수 없다.)

## 5. Python SDK
결론: 공식 SDK 둘. `a2ui-core` 0.10.0(모델·검증)과 `a2ui-agent-sdk` 0.15.0(core + LLM 출력 파서 등), 둘 다 2026-12-22 배포, Python >=3.10. 둘 다 1.0 미만이다.
- https://pypi.org/pypi/a2ui-core/json , https://pypi.org/pypi/a2ui-agent-sdk/json
- core 의존: babel, jsonschema, pydantic, referencing, regex. agent-sdk 추가: antlr4-python3-runtime, pyyaml. `R:python/a2ui_agent/pyproject.toml:24-29`. A2A·ADK는 필수 의존이 아니다(별도 패키지).
- wheel 크기: a2ui-core 0.34MB, babel 11MB, regex 약 1MB, jsonschema 0.09MB. 이 저장소 `uv.lock`에는 pydantic이 있고 babel·jsonschema·regex·referencing 이름은 검색되지 않았다.
- babel import는 basic_catalog 아래에 있다(`R:python/a2ui_core/src/a2ui/core/basic_catalog/v1_0/function_impls.py:51`). 콜드 스타트 시간은 재지 않았고, `import a2ui.core`가 babel까지 읽는지 확인하지 않았다.
- 검증: agent-sdk의 `validate_payload`, "checks one payload the way a renderer holding the catalogs would" `R:python/a2ui_agent/README.md:69-72`. core에는 `MessageProcessor.process_messages`(`R:python/a2ui_core/src/a2ui/core/processing/message_processor.py:332`).
- dict를 직접 만들면 SDK 없이도 전송은 된다. JSON Schema가 `R:specification/v1_0/json/`에 있어 테스트에서만 검증하는 방법도 있다(추론).

## 6. action
결론: 버튼의 `action.event {name, context, userMessage?}`를 누르면 렌더러가 바인딩을 풀어 `action` 메시지를 만들고, 앱이 준 콜백이 이를 원하는 전송(HTTP POST 등)으로 보낸다. 서버는 응답에 A2UI 메시지를 돌려주면 된다.
- 정의: `R:specification/v1_0/docs/a2ui_protocol.md:867-890`
- 돌아오는 필드: name, surfaceId, sourceComponentId, timestamp, context(필수), userMessage(선택). `R:specification/v1_0/docs/a2ui_protocol.md:1461-1490`
- React: `new MessageProcessor(catalogs, action => send({version:'1.0', action}))`, 응답은 `processMessagesAsync`. `R:docs/site/src/content/docs/guides/client-integration.mdx:152-160`, `:600`
- 예:
```json
{"version":"1.0","action":{"name":"choose","surfaceId":"answer-1","sourceComponentId":"opt_a",
 "timestamp":"2026-12-28T00:00:00Z","context":{"choice":"a"}}}
```
- 서버는 상태 없이 context만 받으므로, 후속 요청에 필요한 값은 context에 넣거나 앱이 덧붙여야 한다(추론).
