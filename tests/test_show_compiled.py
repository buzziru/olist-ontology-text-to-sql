import json
from pathlib import Path

import pytest
import show_compiled

TOP = {"metrics": [{"id": "product_amount"}], "dimensions": [{"id": "product_category"}], "limit": {"n": 1},
       "order_by": [{"by": "product_amount", "direction": "desc"}]}
OF_SELLERS = {**TOP, "filters": [{"kind": "from_result", "turn": 1, "column": "seller"}]}
NO_RATIO = {"metrics": [{"id": "product_amount", "display": {"unit": "percent"}}]}


def shown(written: object, after: str | None, folder: Path, capsys: pytest.CaptureFixture[str]) -> str:
    path = folder / "ir.json"
    path.write_text(json.dumps(written), encoding="utf-8")
    show_compiled.main([], path, after)
    return capsys.readouterr().out


def test_written_irs_are_compiled_or_explained(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert "컴파일(1행)" in shown(TOP, None, tmp_path, capsys)
    both = shown([TOP, NO_RATIO], None, tmp_path, capsys)
    assert both.count("컴파일(") == 1
    assert "걸린 것: product_amount: 비율이 아니라" in both


def test_written_ir_can_follow_a_question(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert "질문 1의 결과에 나온 것 모두" in shown(OF_SELLERS, "D28", tmp_path, capsys)


@pytest.mark.parametrize("broken", [OF_SELLERS, {"metrics": "글"}], ids=["no_earlier_result", "wrong_shape"])
def test_broken_ir_does_not_stop_the_rest(
    broken: dict[str, object], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    both = shown([broken, TOP], None, tmp_path, capsys)
    assert "걸린 것: " in both and both.count("컴파일(") == 1


def test_unknown_question_is_named() -> None:
    with pytest.raises(SystemExit, match="없는 문항: D999"):
        show_compiled.main(["D999"], None, None)
