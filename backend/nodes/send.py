"""9. 저장과 발송

- 승인된 의뢰서 → 협진 이력 저장 → 메일 발송 → 메일 결과 기록 (저장을 메일보다 먼저)
- 이 노드로 오는 경로: 승인(approved) 하나뿐 (graph.py 의 route_after_approve)
- 다시 실행될 때 (메일 전후 중단 뒤 재개): 같은 실행의 행이 있으면 새로 저장하지 않음
  - 메일 결과가 비어 있으면(발송 대기) 저장된 글·메일 그대로 재전송만, 이미 있으면 아무것도 하지 않음
"""
import os

import config
import render
from logger import log
from nodes.common import build_review, consult_base
from support import consults, mailer

STEP = "9 발송"


def send(state: dict) -> dict:
    """9단계 노드.

    - 승인 상태가 아니면 RuntimeError (그래프 분기와 이중 확인)
    - 저장 칸: AI 원안, 최종본, 검증 결과, 승인 결정, 받는 화면 스냅샷(build_review), 글 판, HTML, 메일
    - 수신 주소: config.RECIPIENTS → .env 의 MAIL_TO_DEFAULT 순
    - 메일 실패 → mail_status=mail_failed (승인 이력은 유지)
    - 반환: document, mail, consult_id, status(메일 결과)
    """
    if state.get("status") != "approved":            # 승인 없이 발송 금지
        raise RuntimeError("승인되지 않은 의뢰서는 발송할 수 없습니다.")
    r = state["request"]
    saved = consults.get_by_thread(state.get("thread_id"))
    if saved and saved["mail_status"]:               # 이미 저장·발송된 실행 → 아무것도 하지 않음
        log(STEP, f"이미 처리된 실행: 협진 이력 #{saved['consult_id']} ({saved['mail_status']})")
        return {"document": {"text": saved["document_text"], "html": saved["document_html"]},
                "mail": saved["mail_json"], "consult_id": saved["consult_id"], "status": saved["mail_status"]}

    if saved:
        consult_id = saved["consult_id"]
    if saved and saved.get("document_text") and saved.get("mail_json"):
        # 발송 대기 건, 저장된 글·메일이 있음 → 그대로 재전송 (다시 렌더링하면 저장본과 달라질 수 있음)
        text, html = saved["document_text"], saved["document_html"]
        mail = {k: saved["mail_json"].get(k) for k in ("to", "subject", "body")}
    else:
        text, html = render.document_text(state), render.document_html(state)
        to = config.RECIPIENTS.get(r.get("recipient") or "") or os.getenv("MAIL_TO_DEFAULT") or None
        mail = {"to": to, "subject": render.subject(state), "body": render.mail_body(state)}
        if not saved:
            consult_id = consults.save_consult(
                **consult_base(state), approval_status="approved",
                approved_at=(state.get("approval") or {}).get("approved_at"),
                draft_ai_json=state.get("draft_ai"), draft_final_json=state["draft"],
                verification_json=state.get("verification", []), approval_json=state.get("approval"),
                review_json=build_review(state), document_text=text, document_html=html, mail_json=mail)
    to = mail["to"]

    try:
        result = mailer.send(to, mail["subject"], mail["body"], f"consult_{r['subject_id']}.html", html)
        status = "sent"
    except Exception as e:
        log(STEP, f"메일 발송 실패: {e}")
        result, status = {"sent": False, "error": str(e)}, "mail_failed"
    mail["result"] = result
    consults.set_mail_result(consult_id, status, mail)

    how = "시험 모드 (outbox 에 저장)" if result.get("dry_run") else ("발송 완료" if result.get("sent") else "실패")
    log(STEP, f"{mail['subject']} → {to or '수신 주소 없음'} : {how}, 협진 이력 #{consult_id}")
    return {"document": {"text": text, "html": html}, "mail": mail, "consult_id": consult_id, "status": status}
