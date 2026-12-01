"""React 화면이 호출하는 API (FastAPI)

    uvicorn api:app --reload --port 8000        (문서: http://localhost:8000/docs)

- POST /consults: 의뢰 입력 → 1~7단계 실행 → 승인 대기 초안 반환
- GET  /consults/{thread_id}: 현재 상태 (승인 대기 중이면 초안, 끝났으면 결과)
- POST /consults/{thread_id}/approve: 승인·수정 내용 반영 → 8~9단계 실행
- POST /consults/{thread_id}/reply: 감염내과 회신 저장
- GET  /patients: 환자 목록
- GET  /patients/{subject_id}/summary?as_of=: 기준 시점의 환자 기본 정보 (환자 ID 로 조회)
- GET  /patients/{subject_id}/cards?as_of=: 카드 4장만 (LLM 없음, 초안 아님)
- GET  /patients/{subject_id}/consults: 환자의 협진 이력
- GET  /scenarios: 시나리오별 의뢰 입력과 환자 기본 정보 (화면 입력 채우기용)
- GET  /health: 서버 상태, 엑셀 미적재 경고
"""
import json
import os
import sqlite3
import uuid
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command
from pydantic import BaseModel, Field

import llm
from graph import build_graph
from nodes.common import build_review
from support import cards as card_data, consults, db
from support.test import load_test

load_dotenv()
ROOT = Path(__file__).resolve().parent

app = FastAPI(title="SynapDoc 협진 의뢰서 에이전트")
app.add_middleware(CORSMiddleware,
                   allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:5173").split(","),
                   allow_methods=["*"], allow_headers=["*"])

# 그래프 상태 저장소 (SQLite 파일). 서버 재시작 뒤에도 승인 대기 건 유지
_cp = Path(os.getenv("CHECKPOINT_DB_PATH", "support/checkpoints.sqlite"))
_cp = _cp if _cp.is_absolute() else ROOT / _cp
graph = build_graph(SqliteSaver(sqlite3.connect(_cp, check_same_thread=False)))


class ConsultRequest(BaseModel):
    """의뢰 생성 요청."""
    subject_id: int
    requesting_dept: str = Field(examples=["외과"])
    requester: str = Field(examples=["박도윤"])
    request_text: str
    diagnosis: str = Field(default="", description="의뢰의가 적은 주진단 (선택). 의뢰 내용의 일부로 교차 확인한다.")
    urgency: str = "일반"
    recipient: str = ""
    as_of: str | None = Field(default=None, description="기준 시점. 비우면 현재 시각. 가상 데이터는 2181년이므로 꼭 넣는다.")


class Approval(BaseModel):
    """승인 단계의 의뢰의 결정 (승인 여부, 문장 수정·삭제, 질문 제외·추가, 메모, 수신 교수)."""
    approved: bool
    edits: dict[str, str] = Field(default_factory=dict, description="{문장 ID: 고친 문장}")
    deleted: list[str] = Field(default_factory=list, description="지울 문장 ID")
    rejected_questions: list[int] = Field(default_factory=list, description="뺄 질문의 순번 (0부터)")
    added_questions: list[str] = Field(default_factory=list)
    memo: str = ""
    recipient: str = ""


class Reply(BaseModel):
    """감염내과 회신 (회신의, 내용, 회신 시각. 시각이 없으면 현재 시각)."""
    replier: str
    text: str
    replied_at: str | None = None


def _cfg(thread_id: str) -> dict:
    """그래프 실행 설정 (thread_id 로 상태 구분)."""
    return {"configurable": {"thread_id": thread_id}}


def _view(thread_id: str) -> dict:
    """의뢰 한 건의 화면용 응답.

    - 끝난 건(승인·취소): 협진 이력(consults)에서 읽음 → 체크포인트를 지워도 받는 화면 유지
      - status: 메일 결과(sent | mail_failed), 발송 대기면 mail_pending, 취소 건은 cancelled
      - consult_id, 메일, 발송본(text, html), review(저장된 스냅샷), 메모, 발송 시각, 회신
    - 승인 대기 중: 체크포인트에서 읽음 → {status: awaiting_approval, review}
    - 둘 다 없으면 404
    """
    c = consults.get_by_thread(thread_id)
    if c:
        status = "cancelled" if c["approval_status"] == "cancelled" else (c["mail_status"] or "mail_pending")
        return {"thread_id": thread_id, "status": status, "consult_id": c["consult_id"], "mail": c["mail_json"],
                "document": {"text": c["document_text"], "html": c["document_html"]} if c["document_text"] else None,
                "review": c["review_json"], "memo": (c["approval_json"] or {}).get("memo", ""),
                "sent_at": c["created_at"], "replies": c["replies"]}
    snap = graph.get_state(_cfg(thread_id))
    if not snap.values:
        raise HTTPException(404, "해당 의뢰를 찾을 수 없습니다.")
    v = snap.values
    if snap.next:                                   # 8단계에서 멈춘 상태
        return {"thread_id": thread_id, "status": "awaiting_approval", "review": build_review(v)}
    return {"thread_id": thread_id, "status": v.get("status"), "consult_id": v.get("consult_id"),   # 저장 전 종료 (오류)
            "mail": v.get("mail"), "document": v.get("document"), "review": build_review(v), "memo": "",
            "sent_at": None, "replies": []}


def _status(e: BaseException | None) -> int | None:
    """LLM 호출 오류의 HTTP 상태 코드. 감싼 예외의 원인(__cause__, __context__)까지 확인. 없으면 None."""
    while e is not None:
        if isinstance(getattr(e, "status_code", None), int):
            return e.status_code
        e = e.__cause__ or e.__context__
    return None


def _run(fn):
    """그래프 실행. 예외 → 원인 문구를 담은 HTTP 오류로 변환.

    - ValueError → 400
    - LLM 게이트웨이 402·401·403·429 → 503 (원인 안내 문구)
    - 그 밖 → 500
    - 변환 이유: 처리되지 않은 500 은 CORS 헤더가 없어 화면에 'Failed to fetch' 만 표시됨
    """
    try:
        return fn()
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(400, str(e))
    except llm.PromptTooLarge as e:
        print(f"[멈춤] {e}", flush=True)
        raise HTTPException(413, str(e))
    except Exception as e:
        code = _status(e)
        print(f"[오류] {type(e).__name__}: {e}", flush=True)
        if code == 402:
            raise HTTPException(503, "LLM 게이트웨이가 결제 필요(402)로 요청을 거절했습니다. "
                                     "HAI 크레딧이나 사용 한도를 확인해 주세요.")
        if code in (401, 403):
            raise HTTPException(503, f"LLM 게이트웨이 인증 오류({code})입니다. .env 의 API 키를 확인해 주세요.")
        if code == 429:
            raise HTTPException(503, "LLM 게이트웨이 요청 한도(429)에 걸렸습니다. 잠시 뒤 다시 시도해 주세요.")
        raise HTTPException(500, f"에이전트 실행 중 오류: {type(e).__name__}: {e}"[:500])


if (_stale := load_test.stale_warning()):    # 엑셀 수정 후 미적재 → 서버 시작 시 경고
    print(f"\n[경고] {_stale}\n", flush=True)


@app.get("/health")
def health():
    """서버 상태. data_warning: 엑셀 미적재 경고 (화면 위쪽 띠로 표시)."""
    return {"ok": True, "data_warning": load_test.stale_warning()}


@app.get("/patients")
def patients():
    """환자 목록."""
    return db.list_patients()


@app.get("/scenarios")
def scenarios():
    """시나리오별 의뢰 입력(scenarios.json)과 기준 시점의 환자 기본 정보."""
    data = json.loads((ROOT / "support/test/scenarios.json").read_text(encoding="utf-8"))
    return [{"key": key, "request": req,
             "patient": db.patient_summary(req["subject_id"], db.normalize_time(req["as_of"]))}
            for key, req in data.items()]


@app.get("/patients/{subject_id}/summary")
def patient_summary(subject_id: int, as_of: str):
    """환자 ID + 기준 시점 → 화면의 환자 기본 정보 (EMR 조회).

    - 없는 환자 404, 기준 시점 형식 오류 400
    - 기준 시점에 입원 중이 아니면 patient 가 null (기준 시점 이후의 입원은 알려 주지 않음)
    """
    try:
        t = db.normalize_time(as_of)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not any(p["subject_id"] == subject_id for p in db.list_patients()):
        raise HTTPException(404, f"환자 {subject_id} 를 EMR 에서 찾을 수 없습니다.")
    return {"subject_id": subject_id, "as_of": t, "patient": db.patient_summary(subject_id, t)}


@app.get("/patients/{subject_id}/cards")
def patient_cards(subject_id: int, as_of: str):
    """환자 ID + 기준 시점 → 카드 4장만 (LLM 없음, 초안 아님). 초안 생성과 같은 cards.build_cards.

    - 의뢰 내용이 없으므로 '의뢰 내용에 따라 조회한 추가 검사'는 없음
    - 없는 환자 404, 기준 시점 형식 오류 400, 기준 시점에 입원 중이 아니면 409
    """
    summary = patient_summary(subject_id, as_of)
    if summary["patient"] is None:
        raise HTTPException(409, f"환자 {subject_id} 는 기준 시점 {summary['as_of']} 에 입원 중인 기록이 없습니다.")
    return card_data.build_cards({"request": {"subject_id": subject_id, "as_of": summary["as_of"]}, "evidence": {}})


@app.get("/patients/{subject_id}/consults")
def patient_consults(subject_id: int):
    """환자의 승인된 협진 이력 (회신 포함)."""
    return consults.list_for_patient(subject_id)


@app.post("/consults")
def create_consult(body: ConsultRequest):
    """의뢰 생성. 1~7단계 실행 후 승인 대기 상태 반환 (수십 초 소요). 기준 시점 없으면 현재 시각."""
    thread_id = str(uuid.uuid4())
    request = body.model_dump()
    try:
        request["as_of"] = db.normalize_time(request["as_of"] or datetime.now().strftime(db.FMT))
    except ValueError as e:
        raise HTTPException(400, str(e))
    _run(lambda: graph.invoke({"request": request, "thread_id": thread_id}, _cfg(thread_id)))
    return _view(thread_id)


@app.get("/consults/{thread_id}")
def get_consult(thread_id: str):
    """의뢰 한 건의 현재 상태."""
    return _view(thread_id)


@app.post("/consults/{thread_id}/approve")
def approve_consult(thread_id: str, body: Approval):
    """승인·거절 반영 → 8~9단계 실행. 없는 의뢰 404, 이미 처리된 의뢰 409 (중복 발송 방지)."""
    snap = graph.get_state(_cfg(thread_id))
    if not snap.values:
        raise HTTPException(404, "해당 의뢰를 찾을 수 없습니다.")
    if not snap.next:
        raise HTTPException(409, "이미 처리된 의뢰입니다.")
    _run(lambda: graph.invoke(Command(resume=body.model_dump()), _cfg(thread_id)))
    return _view(thread_id)


@app.post("/consults/{thread_id}/reply")
def reply_consult(thread_id: str, body: Reply):
    """감염내과 회신 저장. 발송된 의뢰서가 없으면 404, 취소된 의뢰면 409."""
    c = consults.get_by_thread(thread_id)
    if not c:
        raise HTTPException(404, "발송된 의뢰서가 없습니다.")
    if c["approval_status"] != "approved":
        raise HTTPException(409, "취소된 의뢰에는 회신할 수 없습니다.")
    replied_at = db.normalize_time(body.replied_at or datetime.now().strftime(db.FMT))
    reply_id = consults.add_reply(c["consult_id"], body.replier, body.text, replied_at)
    return {"reply_id": reply_id, "consult_id": c["consult_id"]}
