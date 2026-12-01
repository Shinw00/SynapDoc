"""7. 재생성: 검증에서 걸린 문장만 수정 (전체 재작성 없음)

- 수정 대상: 불일치·근거 없음 문장, 핵심 요약이 길면 요약 문장
- 가능한 작업: replace(고쳐 쓰기), delete(지우기). 새 문장 추가 없음
- 문장의 출처(source): 원래 문장의 값을 코드가 유지
- 수정한 초안 → graph.py 에서 다시 6 검증으로
"""
import re

import llm
import prompts
from logger import log
from nodes.common import all_sentences, catalog, mentions
from schemas import Revision

STEP = "7 재생성"

RE_MISSING_TERM = re.compile(r"용어 불일치: '([^']+)' 가 인용한 근거에 없음")


def term_sources(reason: str, evidence: dict, cited: list[str], limit: int = 4) -> dict[str, list[str]]:
    """'용어 불일치'로 걸린 용어마다 그 용어가 적힌 근거 ID 검색.

    - 대조 기준: 검증과 같음 (nodes/common.py 의 mentions)
    - 이미 인용한 근거 제외, 용어마다 최대 limit 개
    - 반환: {용어: [근거 ID]}. 적힌 근거 없으면 빈 목록
    """
    out = {}
    for term in RE_MISSING_TERM.findall(reason):
        ids = [i for i, e in evidence.items() if i not in cited and mentions(term, e["text"])]
        out[term] = ids[:limit]
    return out


def revise(state: dict) -> dict:
    """7단계 노드: 걸린 문장의 수정안을 LLM 에게 받아 반영

    - LLM 입력: 고칠 문장 목록(문장, 인용, 문제, 용어가 적힌 근거), 요약 문제, 근거 목록
    - 수정 대상 밖 문장의 수정안은 무시
    - replace: 글과 인용만 교체, 출처 유지 / delete 또는 빈 글: 삭제
    - 문장이 모두 지워진 섹션 제외
    - LLM 실패 → 초안은 그대로, 재생성 횟수만 증가
    - 반환: 수정한 초안, 재생성 횟수 +1
    """
    draft = state["draft"]
    bad = {v["sid"]: v for v in state["verification"] if v["verdict"] in ("불일치", "근거 없음")}
    sentences = {s["sid"]: s for s in all_sentences(draft)}
    lines = []
    for sid, v in bad.items():
        if sid not in sentences:
            continue
        s = sentences[sid]
        line = f"- {sid} | 문장: {s['text']} | 인용: {s['evidence_ids']} | 문제: {v['reason']}"
        for term, ids in term_sources(v["reason"], state["evidence"], s["evidence_ids"]).items():
            line += (f" | '{term}' 이 적힌 근거: {ids}" if ids
                     else f" | '{term}' 이 적힌 근거 없음 → 이 용어를 문장에서 뺀다")
        lines.append(line)
    listing = "\n".join(lines) or "(없음)"

    # 핵심 요약이 길면 요약 문장도 수정 대상 (삭제, 병합)
    issues = state.get("summary_issues") or []
    summary = next((sec for sec in draft["sections"] if sec["key"] == "reason"), None)
    editable = set(bad)
    block = ""
    if issues and summary:
        editable |= {s["sid"] for s in summary["sentences"]}
        block = ("\n\n핵심 요약 점검에서 걸린 것:\n" + "\n".join(f"- {i}" for i in issues)
                 + "\n현재 핵심 요약 문장:\n"
                 + "\n".join(f"- {s['sid']} | {s['text']} | 인용: {s['evidence_ids']}" for s in summary["sentences"]))

    try:
        res = llm.structured(Revision, prompts.REVISE,
                             f"기준 시점: {state['request']['as_of']}\n\n고칠 문장:\n{listing}{block}\n\n"
                             f"수집된 근거:\n{catalog(state['evidence'])}")
    except llm.PromptTooLarge:   # 상한 초과는 다음 단계로 넘기지 않음 (또 큰 요청)
        raise
    except Exception as e:       # 재생성 실패 → 초안은 그대로, 재시도 횟수만 증가 (다음 분기에서 승인으로)
        log(STEP, f"재생성 실패, 초안 그대로 둠: {e}")
        return {"draft": draft, "retry_count": state.get("retry_count", 0) + 1}

    fixes = {f.sid: f for f in res.fixes if f.sid in editable}
    replaced = deleted = 0
    for sec in draft["sections"]:
        kept = []
        for s in sec["sentences"]:
            f = fixes.get(s["sid"])
            if f is None:
                kept.append(s)
            elif f.action == "delete" or not f.text.strip():
                deleted += 1
            else:
                kept.append({**s, "text": f.text.strip(), "evidence_ids": list(f.evidence_ids)})
                replaced += 1
        sec["sentences"] = kept
    draft["sections"] = [sec for sec in draft["sections"] if sec["sentences"]]
    log(STEP, f"수정 {replaced}개, 삭제 {deleted}개")
    return {"draft": draft, "retry_count": state.get("retry_count", 0) + 1}
