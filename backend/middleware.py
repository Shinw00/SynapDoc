"""3단계(수집) 에이전트 미들웨어

- 도구 호출 횟수, LLM 호출 횟수 상한 (config.MAX_TOOL_CALLS, MAX_MODEL_CALLS)
- 도구 호출마다 로그 기록
- 허용되지 않은 인자(환자, 기준 시점) 제거
- 도구 오류 → 오류 내용을 도구 결과로 반환 (에이전트 중단 방지)
"""
from langchain.agents.middleware import (ModelCallLimitMiddleware, ToolCallLimitMiddleware,
                                         wrap_tool_call)
from langchain_core.messages import ToolMessage

import config
from logger import log

FORBIDDEN_ARGS = {"subject_id", "patient_id", "hadm_id", "as_of", "until", "before"}


@wrap_tool_call
def guard_and_log(request, handler):
    """도구 호출 하나를 감싸는 처리.

    - 금지 인자(FORBIDDEN_ARGS) 제거 후 호출 (환자·기준 시점은 Scope 로 고정)
    - 호출 로그 기록
    - 도구 예외 → 오류 상태의 ToolMessage 반환
    """
    call = request.tool_call
    args = dict(call.get("args") or {})
    dropped = [k for k in args if k in FORBIDDEN_ARGS]
    if dropped:
        args = {k: v for k, v in args.items() if k not in FORBIDDEN_ARGS}
        request = request.override(tool_call={**call, "args": args})
        log("3 수집", f"허용되지 않은 인자 무시: {dropped}")
    log("3 수집", f"도구 호출 {call['name']} {args}")
    try:
        return handler(request)
    except Exception as e:                      # 도구 오류 → 결과로 반환
        log("3 수집", f"도구 오류 {call['name']}: {e}")
        return ToolMessage(content=f"도구 오류: {e}", tool_call_id=call["id"], status="error")


def build_middleware() -> list:
    """수집 에이전트에 넣을 미들웨어 목록

    - LLM 호출 상한 도달 → 에이전트 종료
    - 도구 호출 상한 도달 → 더 호출하지 않고 계속
    - guard_and_log
    """
    return [
        ModelCallLimitMiddleware(run_limit=config.MAX_MODEL_CALLS, exit_behavior="end"),
        ToolCallLimitMiddleware(run_limit=config.MAX_TOOL_CALLS, exit_behavior="continue"),
        guard_and_log,
    ]
