"""API 를 가짜 LLM 으로 확인.   python -m tests.test_api"""
import os
import tempfile

tmp = tempfile.mkdtemp()
os.environ["CONSULT_DB_PATH"] = os.path.join(tmp, "consults.sqlite")
os.environ["CHECKPOINT_DB_PATH"] = os.path.join(tmp, "checkpoints.sqlite")
os.environ["MAIL_DRY_RUN"] = "true"

import json
from pathlib import Path

import llm
from tests.fake_llm import FakeLLM

fake = FakeLLM()
llm.get_llm, llm.structured = fake.get_llm, fake.structured

from fastapi.testclient import TestClient

import api

client = TestClient(api.app)
request = json.loads((Path(__file__).parent.parent / "support/test/scenarios.json").read_text(encoding="utf-8"))["1"]


def main():
    """API 확인: 생성 → 조회 → 승인 → 중복 승인 차단(409) → 회신 → 이력, 입원 기록 없음(400), 없는 ID(404)."""
    assert client.get("/patients").json()[0]["subject_id"] == 90000001

    # 환자 ID + 기준 시점으로 기본 정보 조회 (시나리오와 무관)
    s = client.get(f"/patients/{request['subject_id']}/summary", params={"as_of": request["as_of"]})
    assert s.status_code == 200 and s.json()["patient"]["subject_id"] == request["subject_id"], s.text
    assert client.get(f"/patients/{request['subject_id']}/summary", params={"as_of": "2100-01-01 00:00"}).json()["patient"] is None
    assert client.get("/patients/12345/summary", params={"as_of": request["as_of"]}).status_code == 404
    assert client.get(f"/patients/{request['subject_id']}/summary", params={"as_of": "abc"}).status_code == 400
    print("[통과] 환자 ID 조회: 입원 중 / 입원 기록 없음(null) / 없는 ID(404) / 시각 오류(400)")

    r = client.post("/consults", json=request)
    assert r.status_code == 200, r.text
    body = r.json()
    tid = body["thread_id"]
    assert body["status"] == "awaiting_approval" and body["review"]["sections"]

    # 카드만 보기 (LLM 없음): 초안의 카드와 같은 함수 → 의뢰 내용과 무관한 카드 ①②④ 는 같음
    q = {"as_of": request["as_of"]}
    only = client.get(f"/patients/{request['subject_id']}/cards", params=q)
    assert only.status_code == 200, only.text
    drafted = body["review"]["cards"]
    for k in ("pathogen", "antibiotics", "safety", "periods"):
        assert only.json()[k] == drafted[k], k
    assert client.get(f"/patients/{request['subject_id']}/cards", params={"as_of": "2100-01-01 00:00"}).status_code == 409
    assert client.get("/patients/12345/cards", params=q).status_code == 404
    assert client.get(f"/patients/{request['subject_id']}/cards", params={"as_of": "abc"}).status_code == 400
    print("[통과] 카드만 보기: 초안 카드와 같음 (①②④) / 입원 중 아님(409) / 없는 ID(404) / 시각 오류(400)")

    assert client.get(f"/consults/{tid}").json()["status"] == "awaiting_approval"

    r = client.post(f"/consults/{tid}/approve", json={"approved": True, "rejected_questions": [2],
                                                      "memo": "보호자 설명 요청", "recipient": "이서준"})
    done = r.json()
    assert done["status"] == "sent", done
    assert "이서준 교수님" in done["mail"]["body"] and "용량 조절" not in done["document"]["text"]

    assert client.post(f"/consults/{tid}/approve", json={"approved": True}).status_code == 409   # 두 번 발송 방지
    assert client.post(f"/consults/{tid}/reply", json={"replier": "이서준", "text": "메로페넴으로 변경",
                                                       "replied_at": "2181-05-16 13:40:00"}).status_code == 200
    hist = client.get("/patients/90000001/consults").json()
    assert len(hist) == 1 and hist[0]["replies"][0]["replier"] == "이서준"
    assert client.post("/consults", json={**request, "as_of": "2170-01-01 00:00:00"}).status_code == 400  # 입원 기록 없음
    assert client.get("/consults/없는아이디").status_code == 404
    print("[통과] API: 생성 → 조회 → 승인 → 중복 승인 차단 → 회신 → 이력")

    # 체크포인트를 잃어도 받는 화면은 협진 이력에서 그대로
    keep = api.graph
    api.graph = api.build_graph()                                  # 빈 체크포인트 (파일을 지운 것과 같음)
    try:
        again = client.get(f"/consults/{tid}").json()
    finally:
        api.graph = keep
    assert again["status"] == "sent" and again["review"]["cards"] and again["review"]["evidence"], again.keys()
    assert again["document"]["text"] == done["document"]["text"] and again["replies"][0]["replier"] == "이서준"
    print("[통과] 체크포인트 없이 받는 화면 열림 (협진 이력의 스냅샷)")

    # 같은 thread_id 로 두 번 저장 → 오류 (한 실행에 한 행)
    import sqlite3
    from support import consults
    row = {"thread_id": tid, "subject_id": 90000001, "as_of": request["as_of"], "approval_status": "approved"}
    try:
        consults.save_consult(**row)
        raise AssertionError("중복 저장이 허용됨")
    except sqlite3.IntegrityError:
        pass
    # 없는 협진에 회신 → 외래키 오류
    try:
        consults.add_reply(999999, "이서준", "x", "2181-05-16 13:40:00")
        raise AssertionError("없는 협진에 회신이 저장됨")
    except sqlite3.IntegrityError:
        pass
    print("[통과] 중복 저장 차단 (thread_id UNIQUE), 외래키 켜짐")

    # 발송 단계가 다시 실행돼도 메일은 한 번 (발송 대기 → 메일만, 처리 완료 → 아무것도 안 함)
    from nodes import send as send_mod
    sent = []
    real = send_mod.mailer.send
    send_mod.mailer.send = lambda *a, **k: sent.append(a) or {"sent": False, "dry_run": True, "to": a[0], "saved": None}
    try:
        state = api.graph.get_state(api._cfg(tid)).values
        send_mod.send({**state, "status": "approved"})             # 이미 처리된 실행
        assert not sent, "처리된 실행에서 메일이 다시 나감"
        pending = consults.save_consult(thread_id="pending-1", subject_id=90000001, as_of=request["as_of"],
                                        approval_status="approved")
        send_mod.send({**state, "thread_id": "pending-1", "status": "approved"})   # 발송 대기 건
        assert len(sent) == 1 and consults.get_consult(pending)["mail_status"] == "sent"
    finally:
        send_mod.mailer.send = real
    print("[통과] 발송 재실행: 처리된 건은 건너뜀, 발송 대기 건은 메일만 한 번")
    print("\n" + done["mail"]["subject"] + "\n" + done["mail"]["body"] + "\n\n" + done["document"]["text"])


if __name__ == "__main__":
    main()
