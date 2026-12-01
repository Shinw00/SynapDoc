"""3. 수집 (자율 구간)

- 에이전트가 체크리스트의 빈 항목을 보고 도구를 골라 조회 (LLM 이 경로를 정하는 유일한 노드)
- 항목 상태(확보 / 기록 없음): LLM 의 답이 아니라 실제로 모인 근거로 판정
- 에이전트가 조회하지 않은 항목 → 코드가 기본 인자로 보충 조회
- 끝에서 카드 4장 생성 (support/cards.py)
"""
import re

from langchain.agents import create_agent
from langchain_core.messages import HumanMessage

import llm
import prompts
from logger import log
from middleware import build_middleware
from nodes.common import checklist_text, request_text
from support import cards
from tools import EvidenceStore, Scope, make_tools, run_tool

STEP = "3 수집"


def _words(text: str) -> set[str]:
    """비교용 낱말 집합. 소문자, 하이픈·슬래시·괄호 → 띄어쓰기 ('Piperacillin-Tazobactam' → piperacillin, tazobactam)."""
    return set(re.sub(r"[^0-9a-z가-힣]+", " ", text.lower()).split())


def _matches(item: dict, evidence: dict[str, dict]) -> list[str]:
    """항목을 채우는 근거 ID 목록.

    - 검색어(keyword)가 있는 항목: 검색어 낱말이 모두 들어 있는 근거 (이전 협진 근거 제외)
    - 알레르기: 알레르기 목록 행, 알레르기 줄이 있는 퇴원요약지·경과기록 (카드와 같은 기준: cards.RE_ALLERGY)
    - 그 밖: 근거 종류(kind)가 항목 key 와 같은 것
    """
    key = item["key"]
    if item.get("keyword"):
        # 검색어를 낱말로 나눠 모두 포함한 근거 검색 (표기·어순 차이 허용)
        kw = {w for w in _words(item["keyword"]) if len(w) >= 3} or _words(item["keyword"])
        return [i for i, e in evidence.items() if kw <= _words(e["text"]) and e["kind"] != "prior"]
    if key == "allergy":
        return [i for i, e in evidence.items() if e["table"] == "allergies"
                or (e["table"] in ("discharge", "progress_notes") and cards.RE_ALLERGY.search(e["text"]))]
    return [i for i, e in evidence.items() if e["kind"] == key]


def _queried(item: dict, calls: list[dict]) -> bool:
    """항목에 해당하는 조회가 이미 있었는지 여부.

    - 같은 도구의 호출이면 해당
    - 검사(get_labs)는 검사 이름과 범위(current / past / all)까지 맞아야 해당
    """
    for c in calls:
        if c["tool"] != item["tool"]:
            continue
        if item["tool"] != "get_labs":
            return True
        names = [n.lower() for n in (c["args"].get("names") or [])]
        wanted = [n.lower() for n in (item.get("labs") or [item.get("keyword", "")])]
        name_ok = not names or any(w in n or n in w for w in wanted for n in names)
        scope = c["args"].get("scope", "current")
        scope_ok = scope == "all" or scope == item.get("scope", "current")
        if name_ok and scope_ok:
            return True
    return False


def _default_args(item: dict) -> dict:
    """보충 조회의 기본 인자. 검사는 이름·기간·범위, 기간 없는 도구는 빈 인자, 나머지는 기간(기본 14일)."""
    if item["tool"] == "get_labs":
        return {"names": item.get("labs") or [item.get("keyword", "")],
                "days": item.get("days", 7), "scope": item.get("scope", "current")}
    if item["tool"] in ("get_past_records", "get_admission_info", "get_procedures", "get_progress_notes"):
        return {}
    return {"days": item.get("days", 14)}


def update_checklist(checklist: list[dict], store: EvidenceStore) -> list[dict]:
    """항목 상태 갱신. 근거 있음 → found, 조회했지만 없음 → none, 조회 전 → pending."""
    out = []
    for item in checklist:
        ids = _matches(item, store.evidence)
        status = "found" if ids else ("none" if _queried(item, store.calls) else "pending")
        out.append({**item, "status": status, "evidence_ids": ids})
    return out


def collect(state: dict) -> dict:
    """3단계 노드

    - 에이전트 실행 (도구 11개, 미들웨어로 호출 상한·금지 인자 처리). 재협진이면 이전 기준 시점 이후 변화 조회 지시
    - 에이전트 오류 → 로그만 남기고 보충 조회로 진행
    - 미탐색 항목 보충 조회 후 상태 재판정 (항목 하나의 조회 실패는 로그만 남기고 건너뜀)
    - 반환: checklist, evidence(1단계 근거와 합침), tool_log, cards
    """
    req = state["request"]
    scope = Scope(subject_id=int(req["subject_id"]), as_of=req["as_of"])
    store = EvidenceStore()
    checklist = state["checklist"]

    user = (f"{request_text(state)}\n\n체크리스트:\n{checklist_text(checklist)}")
    if state.get("is_reconsult"):
        last = state["prior_consults"][-1]["as_of"]
        user += f"\n\n재협진입니다. 이전 협진의 기준 시점은 {last} 입니다. 그 이후의 변화가 드러나도록 조회하세요."

    try:
        agent = create_agent(llm.get_llm(), make_tools(scope, store),
                             system_prompt=prompts.COLLECT, middleware=build_middleware())
        agent.invoke({"messages": [HumanMessage(user)]}, config={"recursion_limit": 60})
    except llm.PromptTooLarge:   # 상한 초과는 다음 단계로 넘기지 않음 (또 큰 요청)
        raise
    except Exception as e:                       # 에이전트 실패 → 보충 조회로 항목 채움
        log(STEP, f"에이전트 오류, 보충 조회로 진행: {e}")
    agent_calls = len(store.calls)

    # 에이전트가 조회하지 않은 항목 → 기본 인자로 보충 조회
    checklist = update_checklist(checklist, store)
    for item in checklist:
        if item["status"] == "pending":
            log(STEP, f"보충 조회: {item['item']}")
            try:
                run_tool(item["tool"], _default_args(item), scope, store)
            except Exception as e:            # 한 항목의 조회 실패가 나머지 항목을 막지 않음
                log(STEP, f"보충 조회 실패, 건너뜀: {item['item']} ({e})")
    checklist = update_checklist(checklist, store)

    summary = ", ".join(f"{c['item'].split(' (')[0]}={'확보' if c['status'] == 'found' else '없음'}" for c in checklist)
    log(STEP, f"에이전트 조회 {agent_calls}회, 보충 {len(store.calls) - agent_calls}회, 근거 {len(store.evidence)}건")
    log(STEP, summary)
    evidence = {**state.get("evidence", {}), **store.evidence}
    return {"checklist": checklist, "evidence": evidence, "tool_log": store.calls,
            "cards": cards.build_cards({"request": req, "evidence": evidence})}
