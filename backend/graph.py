"""9단계 노드 연결

    1 요청 해석 → 2 체크리스트 → 3 수집 → 4 교차 확인 → 5 초안 → 6 검증
                                                              ↑        │ 문제 있음 (최대 MAX_REVISE 회)
                                                         7 재생성 ←────┤
                                                                       ↓ 문제 없음 또는 횟수 소진
                                                                  8 의사 승인 (여기서 멈춤)
                                                                       │ 승인      │ 거절
                                                                  9 발송·저장      끝

- 노드 순서 고정. LLM 이 경로를 정하는 곳은 3단계(수집) 안쪽뿐
- 분기 두 곳: 6 검증 뒤 (재생성 / 승인), 8 승인 뒤 (발송 / 끝)
"""
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

import config
from nodes.approve import approve
from nodes.collect import collect
from nodes.crosscheck import crosscheck
from nodes.draft import draft
from nodes.parse import parse
from nodes.plan import plan
from nodes.revise import revise
from nodes.send import send
from nodes.verify import has_issues, verify
from state import State


def route_after_verify(state: dict) -> str:
    """6 검증 뒤 분기.

    - 문제 있음, 재생성 횟수 < MAX_REVISE → revise
    - 그 밖 → approve (남은 문제는 경고로 승인 화면에 표시)
    """
    if has_issues(state) and state.get("retry_count", 0) < config.MAX_REVISE:
        return "revise"
    return "approve"


def route_after_approve(state: dict) -> str:
    """8 승인 뒤 분기. 승인(status=approved) → send, 그 밖 → 끝."""
    return "send" if state.get("status") == "approved" else END


def build_graph(checkpointer=None):
    """그래프 생성.

    - checkpointer: 상태 저장소. 8단계에서 멈췄다가 이어 가는 데 필요
    - 지정 없으면 메모리 저장 (API 는 SqliteSaver 사용)
    """
    g = StateGraph(State)
    for name, fn in [("parse", parse), ("plan", plan), ("collect", collect), ("crosscheck", crosscheck),
                     ("draft", draft), ("verify", verify), ("revise", revise), ("approve", approve),
                     ("send", send)]:
        g.add_node(name, fn)
    g.add_edge(START, "parse")
    g.add_edge("parse", "plan")
    g.add_edge("plan", "collect")
    g.add_edge("collect", "crosscheck")
    g.add_edge("crosscheck", "draft")
    g.add_edge("draft", "verify")
    g.add_conditional_edges("verify", route_after_verify, ["revise", "approve"])
    g.add_edge("revise", "verify")
    g.add_conditional_edges("approve", route_after_approve, ["send", END])
    g.add_edge("send", END)
    return g.compile(checkpointer=checkpointer or MemorySaver())
