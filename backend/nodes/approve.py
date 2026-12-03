"""8. 의뢰의 승인

- 승인 화면 데이터(build_review)를 내보내고 interrupt 로 정지
- 재개 시 이 노드는 처음부터 다시 실행 → interrupt 앞에는 되돌릴 수 없는 작업 없음
- 재개 후: AI 원안을 깊은 복사로 보관, 승인 시각 기록, 승인 내용(문장 수정·삭제, 질문 제외·추가, 수신 교수, 메모) 반영
- 취소 건도 협진 이력에 저장 (승인 건은 9 발송에서 저장)
"""
import copy
from datetime import datetime

from langgraph.types import interrupt

from logger import log
from nodes.common import build_review, consult_base
from support import consults

STEP = "8 승인"


def approve(state: dict) -> dict:
    """8단계 노드

    - draft_ai: 의뢰의 수정 전 AI 원안 (state 의 초안은 제자리에서 고치지 않음)
    - 승인 안 함 → status=cancelled, 협진 이력에 취소 건 저장 (같은 실행이 이미 저장됐으면 건너뜀)
    - 고친 문장: source=requester_edit 로 표시. 빈 글로 고친 문장과 지운 문장은 제거, 빈 섹션 제거
    - 질문: 제외한 순번 제거, 남은 질문 승인 처리, 추가 질문은 origin=added
    - 반환: approval(결정 + 승인 시각), draft_ai, draft, request(수신 교수 반영), status=approved
    """
    review = build_review(state)
    decision = interrupt(review) or {}
    draft_ai = copy.deepcopy(state["draft"])
    approved_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    approval = {**decision, "memo": (decision.get("memo") or "").strip(), "approved_at": approved_at}

    if not decision.get("approved"):
        if not consults.get_by_thread(state.get("thread_id")):
            consults.save_consult(**consult_base(state), approval_status="cancelled", approved_at=approved_at,
                                  draft_ai_json=draft_ai, verification_json=state.get("verification", []),
                                  approval_json=approval, review_json=review)
        log(STEP, "의뢰의가 승인하지 않음 → 발송하지 않고 종료 (취소 건 저장)")
        return {"approval": approval, "draft_ai": draft_ai, "status": "cancelled"}

    draft = copy.deepcopy(state["draft"])
    edits = decision.get("edits") or {}                 # {문장 ID: 고친 문장}
    deleted = set(decision.get("deleted") or [])
    for sec in draft["sections"]:
        kept = []
        for s in sec["sentences"]:
            if s["sid"] in deleted or (s["sid"] in edits and not edits[s["sid"]].strip()):
                continue
            if s["sid"] in edits and edits[s["sid"]].strip() != s["text"]:
                s = {**s, "text": edits[s["sid"]].strip(), "source": "requester_edit"}   # 의뢰의 수정 문장
            kept.append(s)
        sec["sentences"] = kept
    draft["sections"] = [sec for sec in draft["sections"] if sec["sentences"]]

    rejected = set(decision.get("rejected_questions") or [])   # 질문 목록 순번 (0부터)
    questions = []
    for i, q in enumerate(draft["questions"]):
        if i in rejected:
            continue
        questions.append({**q, "approved": True})
    for text in decision.get("added_questions") or []:
        if text.strip():
            questions.append({"text": text.strip(), "origin": "added", "reason": "", "approved": True})
    draft["questions"] = questions

    # recipient 는 프런트가 항상 현재 선택값(빈 문자열 포함)을 보내므로 그대로 반영 (지정 안 함 선택 시 해제)
    request = {**state["request"], "recipient": decision.get("recipient", "")}
    log(STEP, f"승인 (수정 {len(edits)}개, 삭제 {len(deleted)}개, 질문 추가 "
              f"{len(decision.get('added_questions') or [])}개, 질문 제외 {len(rejected)}개)")
    return {"approval": approval, "draft_ai": draft_ai, "draft": draft, "request": request, "status": "approved"}
