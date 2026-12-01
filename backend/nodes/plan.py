"""2. 체크리스트 구성

- 기본: 고정 항목표 (config.CHECKLIST)
- LLM 조정: 선택 항목을 필수로 올리기, 이 환자에게 필요한 추가 항목 (최대 4개)
"""
import copy

import config
import llm
import prompts
from logger import log
from nodes.common import request_text
from schemas import PlanAdjust

STEP = "2 체크리스트"


def plan(state: dict) -> dict:
    """2단계 노드

    - LLM 조정 실패 → 고정 항목표만 사용
    - 기본 항목과 같은 도구를 쓰는 추가 항목은 중복으로 제외 (검사 get_labs 는 검사 이름이 같을 때만 중복)
    - 추가 항목: 필수, 조회 기간 14일, added_by=agent
    - 반환: {"checklist": [...]}
    """
    checklist = [{**copy.deepcopy(c), "status": "pending", "evidence_ids": []} for c in config.CHECKLIST]
    optional = [c for c in checklist if not c["required"]]
    user = (f"{request_text(state)}\n\n사실 진술: {state['parsed']['facts']}\n질문: {state['parsed']['questions']}\n\n"
            "현재 항목표:\n" + "\n".join(f"- {c['key']}: {c['item']} ({'필수' if c['required'] else '선택'})"
                                       for c in checklist)
            + f"\n\n선택 항목 key: {[c['key'] for c in optional]}\n쓸 수 있는 도구: {config.TOOL_NAMES}")
    try:
        adj = llm.structured(PlanAdjust, prompts.PLAN, user)
    except llm.PromptTooLarge:   # 상한 초과는 다음 단계로 넘기지 않음 (또 큰 요청)
        raise
    except Exception as e:                       # 조정 실패 → 고정 항목표로 진행
        log(STEP, f"조정 실패, 고정 항목표만 사용: {e}")
        adj = PlanAdjust()

    for c in checklist:
        if c["key"] in adj.promote:
            c["required"] = True
    # 기본 항목과 같은 도구의 추가 항목 → 중복으로 제외 (예: '감수성 상세' = 배양 및 감수성)
    # 검사(get_labs)는 검사 이름마다 다른 항목이므로 유지. 단 기본 목록(WBC, CRP, Lactate, Creatinine)과
    # 같은 검사면 역시 중복 (추가 검사는 기본 목록 밖의 혈액 검사만)
    base_tools = {c["tool"] for c in checklist if c["tool"] != "get_labs"}
    base_labs = {n.lower() for c in checklist if c.get("labs") for n in c["labs"]}

    def _dup(x) -> bool:
        kw = x.keyword.lower()
        return x.tool in base_tools or (x.tool == "get_labs" and any(kw in n or n in kw for n in base_labs))

    dropped = [x.item for x in adj.extras if _dup(x)]
    adj.extras = [x for x in adj.extras if not _dup(x)]
    if dropped:
        log(STEP, f"기본 항목과 겹치는 추가 항목 제외: {dropped}")
    for i, x in enumerate(adj.extras[:4], 1):    # 추가 항목 최대 4개
        checklist.append({"key": f"extra_{i}", "item": x.item, "required": True, "tool": x.tool,
                          "keyword": x.keyword, "days": 14, "status": "pending", "evidence_ids": [],
                          "added_by": "agent", "reason": x.reason})
    log(STEP, f"항목 {len(checklist)}개 (필수로 올림 {adj.promote}, 추가 {[x.item for x in adj.extras[:4]]})")
    return {"checklist": checklist}
