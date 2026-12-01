"""LLM 연결.

- 학교 HAI 게이트웨이 (OpenAI 호환) → ChatOpenAI 에 주소·키만 지정
- 설정: .env 의 HAI_MODEL, HAI_API_KEY, HAI_BASE_URL, HAI_TEMPERATURE
- structured: 정해진 형식(pydantic 모델)으로 답 받기 (도구 호출 방식)
"""
import json
import os

from dotenv import load_dotenv
from pydantic import ValidationError
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

load_dotenv()


class PromptTooLarge(Exception):
    """LLM 에 보낼 입력이 상한(LLM_MAX_PROMPT_CHARS 글자)을 넘음 → 보내지 않고 멈춤 (비용 보호)."""


class _SizeGuard(BaseCallbackHandler):
    """모든 LLM 호출 직전에 입력 글자 수를 재고, 상한을 넘으면 PromptTooLarge (raise_error: 콜백 예외를 삼키지 않음)."""
    raise_error = True

    def on_chat_model_start(self, serialized, messages, **kwargs):
        limit = int(os.getenv("LLM_MAX_PROMPT_CHARS", "60000"))
        size = sum(len(str(m.content)) for batch in messages for m in batch)
        if size > limit:
            raise PromptTooLarge(f"LLM 입력이 {size:,}자로 상한 {limit:,}자를 넘어 호출하지 않았습니다 "
                                 "(근거가 너무 많음. LLM_MAX_PROMPT_CHARS 로 상한 조정).")


def get_llm() -> ChatOpenAI:
    """게이트웨이에 연결된 ChatOpenAI.

    - 시간 제한 120초, 연결 오류 시 최대 4회 재시도 (간격 증가)
    - 호출마다 입력 크기 점검 (_SizeGuard): 상한을 넘으면 보내지 않음
    - HAI_TEMPERATURE 가 있을 때만 temperature 지정
    """
    kwargs = dict(
        model=os.environ["HAI_MODEL"],
        api_key=os.environ["HAI_API_KEY"],
        base_url=os.getenv("HAI_BASE_URL", "https://factchat-cloud.mindlogic.ai/v1/gateway"),
        timeout=120,
        max_retries=4,
        callbacks=[_SizeGuard()],
    )
    if os.getenv("HAI_TEMPERATURE"):
        kwargs["temperature"] = float(os.environ["HAI_TEMPERATURE"])
    return ChatOpenAI(**kwargs)


def _unwrap(value):
    """JSON 글자로 감싼 목록·객체 풀기 (안쪽까지 재귀). 그 밖의 값은 그대로."""
    if isinstance(value, str) and value.strip()[:1] in "[{":
        try:
            return _unwrap(json.loads(value))
        except ValueError:
            return value
    if isinstance(value, dict):
        return {k: _unwrap(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_unwrap(v) for v in value]
    return value


# 도구 강제 지정(tool_choice)을 게이트웨이가 거부한 모델 이름 목록 → 이후 자동 모드로 호출
_NO_FORCED_TOOL: set[str] = set()


def _is_tool_choice_error(e: BaseException) -> bool:
    """tool_choice 강제 지정 거부 오류인지 여부. 감싼 예외의 원인(__cause__, __context__)과 body 까지 확인."""
    while e is not None:
        if "tool_choice" in f"{e} {getattr(e, 'body', '')}":
            return True
        e = e.__cause__ or e.__context__
    return False


def _parse_calls(schema, message):
    """답의 도구 호출에서 schema 형식 값 찾기.

    - 이름이 schema 와 같거나 없는 호출만 대상
    - 반환: (값, None) 또는 (None, 오류)
    """
    error = None
    for call in getattr(message, "tool_calls", None) or []:
        if call.get("name") not in (schema.__name__, None):
            continue
        try:
            return schema.model_validate(_unwrap(call["args"])), None
        except ValidationError as e:
            error = e
    return None, error or "도구 호출이 없음"


def structured(schema, system: str, user: str, attempts: int = 2):
    """정해진 형식(schema)의 답 받기.

    - 1차: 도구 강제 지정 방식. 형식 오류 → JSON 풀기 후 재검사, 그래도 실패 → 다시 질문 (attempts 회)
    - 강제 지정 거부 모델: 자동 모드 + '반드시 이 도구로 답할 것' 지시
    - 끝내 실패 → ValueError
    """
    model_name = os.environ["HAI_MODEL"]
    messages = [SystemMessage(system), HumanMessage(user)]
    error = None
    if model_name not in _NO_FORCED_TOOL:
        model = get_llm().with_structured_output(schema, method="function_calling", include_raw=True)
        try:
            for _ in range(attempts):
                out = model.invoke(messages)
                if out.get("parsed") is not None:
                    return out["parsed"]
                value, error = _parse_calls(schema, out.get("raw"))
                if value is not None:
                    return value
            raise ValueError(f"{schema.__name__} 형식의 답을 받지 못했습니다: {error}")
        except Exception as e:                       # 강제 지정 거부만 자동 모드로 전환, 나머지는 그대로 예외
            if not _is_tool_choice_error(e):
                raise
            _NO_FORCED_TOOL.add(model_name)

    model = get_llm().bind_tools([schema], tool_choice="auto")
    messages = [SystemMessage(f"{system}\n\n답은 반드시 {schema.__name__} 도구를 한 번 호출해서 하세요. "
                              "도구 호출 없이 글로 답하지 않습니다."), HumanMessage(user)]
    for _ in range(attempts):
        value, error = _parse_calls(schema, model.invoke(messages))
        if value is not None:
            return value
    raise ValueError(f"{schema.__name__} 형식의 답을 받지 못했습니다: {error}")
