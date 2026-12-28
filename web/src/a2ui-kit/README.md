# 가져온 A2UI 컴포넌트

<https://a2ui.open.bot/components>의 소스에서 이 화면에 쓰는 것만 옮겼다.

- 출처: <https://github.com/CopilotKit/CopilotKit/tree/922acb9/examples/showcases/a2ui-playground> (MIT, `LICENSE`)
- 옮긴 것: `LineChart`, `BarChart`, `DataTable`, `StatGroup`, `Alert`, `Accordion`, `CodeBlock`, `ui/`의 shadcn/ui 컴포넌트
- 바꾼 것: 화면 글자와 숫자 형식을 한국어로 바꿨다. 선 차트는 값이 없는 기간에서 선을 끊는다. 표에 합계 행을 더하고 검색을 뺐다. 접어 둔 항목은 닫힌 채로 시작한다. 색은 `src/app/globals.css`의 변수를 쓴다.
