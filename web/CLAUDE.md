# 웹 화면

데모의 Next.js 화면이다. 질문은 브라우저가 질문 API(`src/text_to_sql/api.py`)에 바로 보낸다.

- 답 영역에 무엇을 그릴지는 서버의 `src/text_to_sql/screen.py`가 정한다. 화면은 받은 A2UI 메시지를 그리기만 하고, 값을 보고 차트를 고르거나 계산하지 않는다.
- 컴포넌트를 더하거나 속성을 바꾸면 `src/catalog/catalog.tsx`의 등록, `screen.py`, `tests/test_screen.py`를 함께 고친다.
- 저장한 예시의 값이나 화면이 지금 코드의 답과 달라져 `tests/test_saved_examples.py`가 실패하면 `scripts/redraw_examples.py`로 저장한 응답에서 다시 그린다. LLM의 응답까지 바꾸려면 `scripts/save_examples.py`로 다시 받는다.
- `src/a2ui-kit/`은 다른 저장소에서 옮긴 코드다. 옮기거나 고치면 그 폴더의 `README.md`에 적는다.
- 안내 화면(`src/guide/`)의 내용은 `scripts/save_guide.py`가 만든다. `guide.json`을 직접 고치지 않는다. 온톨로지에 지표나 차원을 더하면 스크립트의 `CARDS`나 `OMITTED`에 넣는다. 지표나 차원의 별칭과 설명, 그 값이 바뀔 때도 스크립트를 다시 돌린다.
- A2UI 라이브러리는 버전을 고정한다. 올리면 예시 질문의 답이 모두 그려지는지 본다.
- 색은 `src/app/globals.css`의 변수로 쓰고, 밝은 화면과 어두운 화면의 값을 함께 정한다.
- 화면을 확인할 때는 저장한 답을 쓰거나 API의 응답을 흉내 낸다. LLM을 부르는 확인은 먼저 사용자에게 묻는다.
