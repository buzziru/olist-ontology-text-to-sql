# 가져온 A2UI 컴포넌트

<https://a2ui.open.bot/components>의 소스에서 이 화면에 쓰는 것만 옮겼다.

- 출처: <https://github.com/CopilotKit/CopilotKit/tree/922acb9/examples/showcases/a2ui-playground> (MIT, `LICENSE`)
- 옮긴 것: `LineChart`, `BarChart`, `Heatmap`, `Sparkline`, `DataTable`, `StatGroup`, `Alert`, `Accordion`, `CodeBlock`, `ui/`의 shadcn/ui 컴포넌트
- 바꾼 것: 화면 글자와 숫자 형식을 한국어로 바꿨다. 선 차트는 값이 없는 기간에서 선을 끊는다. 막대 차트는 서버가 `upright`를 보내면 세로로 세우고, 두 이름을 이은 긴 이름은 이름마다 줄인다. 히트맵은 색의 범위를 서버가 정한다. 스파크라인과 숫자 카드는 값이 증감일 때만 방향을 기호와 색으로 보이고, 색은 좋고 나쁨을 뜻하지 않는다. 표에 제목과 합계 행을 더했고, 수를 적은 열의 긴 제목은 줄을 바꾸고, 옆으로 넘길 때 첫 열을 고정하고, 고정한 열이 입력창이나 메뉴를 덮지 않게 표의 겹침 순서를 따로 둔다. 색상 박스의 색은 값의 영어 낱말로 짐작하지 않고 서버가 정한다. 행 검색은 쪽이 나뉠 때만 보인다. 표의 합계 행 이름과 제목 옆 전체 값의 이름은 서버가 정한다. 반올림하면 0이 되는 값과, 1보다 작은 범례의 평균은 유효숫자 두 자리로 적는다. 접어 둔 항목은 닫힌 채로 시작한다. 색은 `src/app/globals.css`의 변수를 쓴다.
- 차트의 모양: 카드 테두리 대신 위쪽 선을 긋고 제목 아래에 단위와 설명을 적는다(`chart-head.tsx`). 가로 막대(`BarChart`, `PairedBars`)와 `Waterfall`은 막대 끝에, `StackedBars`는 조각 가운데에 값을 적고 축과 격자를 두지 않는다. 글자가 들어가지 않는 작은 조각의 값은 툴팁에만 나온다. `PartBars`는 원값을 막대로, 비율을 점으로 그리고 두 값을 옆에 적는다. 선 차트와 세로 막대는 축을 둔다. 서버가 `lead`를 보내면 첫 막대만 진하게 칠한다.
- 새로 만든 것: `Waterfall`, `PairedBars`, `PartBars`, `StackedBars`는 같은 차트 라이브러리와 틀, 색을 쓴다. `Donut`, `Ratings`(만점이 있는 점수의 별과 점), `Rings`(항목마다 비율만큼 채운 고리)는 SVG로 그리고 틀과 색만 함께 쓴다. 가운데에 들어가지 않는 값은 `만`, `억`으로 줄여 적는다.
- `ui/`의 컴포넌트는 [shadcn/ui](https://github.com/shadcn-ui/ui)에서 온 것이다(MIT, `ui/LICENSE`).
- `SaveSvg`와 표의 CSV 내려받기도 새로 만들었다. `data-unsaved`를 붙인 요소는 저장한 SVG에 들지 않는다.
