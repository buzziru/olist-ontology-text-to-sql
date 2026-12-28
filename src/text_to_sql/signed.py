"""클라이언트가 들고 있다가 다시 보내는 앞 대화. 서버가 서명해, 고친 대화를 가려낸다."""

import base64
import hashlib
import hmac

from pydantic import BaseModel, TypeAdapter


class Said(BaseModel):
    """앞에 주고받은 질문과, 채택한 응답을 LLM이 적은 그대로의 글."""

    question: str
    text: str


class InvalidDialog(Exception):
    """앞 대화가 서버가 준 것과 다르거나 지금 온톨로지로 읽을 수 없다."""


_DIALOG: TypeAdapter[list[Said]] = TypeAdapter(list[Said])


def sign(dialog: list[Said], key: bytes) -> str:
    body = base64.urlsafe_b64encode(_DIALOG.dump_json(dialog)).decode()
    return f"{body}.{_signature(body, key)}"


def read_signed(token: str, key: bytes) -> list[Said]:
    body, _, signature = token.rpartition(".")
    if not hmac.compare_digest(signature.encode(), _signature(body, key).encode()):
        raise InvalidDialog("서명이 맞지 않는다")
    return _DIALOG.validate_json(base64.urlsafe_b64decode(body))


def _signature(body: str, key: bytes) -> str:
    return hmac.new(key, body.encode(), hashlib.sha256).hexdigest()
