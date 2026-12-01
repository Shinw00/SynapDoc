"""협진 이력 고정본(fixture) 만들기: 시나리오를 실제 파이프라인으로 돌려 승인한 결과를 JSON 으로 저장 (실제 LLM 비용 발생).

    python -X utf8 -m support.test.make_fixture 2-1

- 입력: scenarios.json 의 의뢰 + 주진단(DIAGNOSIS)
- 실행: 1~7단계 → 승인(수정 없음) → 저장 (임시 협진 이력 DB, 메일은 만들지 않음)
- 출력: support/test/fixtures/consult_<키>.json
  - consult: 협진 이력 한 행 (AI 원안, 최종본, 검증 결과, 받는 화면 스냅샷, 의뢰서)
  - run: 그 실행의 검증 수치 (재생성 횟수, 판정별 문장 수, 모델, 생성 시각) → 고정본 하나에 묶인 평가를 해석할 때 참고
  - reply: 회신 (사람이 쓴 글, docs/scenario.md 의 감염내과 회신)
- 고정본 넣기: python -m support.test.seed_consults
"""
import json
import os
import sys
import tempfile
import uuid
from datetime import datetime
from pathlib import Path

os.environ["CONSULT_DB_PATH"] = str(Path(tempfile.mkdtemp()) / "fixture_consults.sqlite")

from langgraph.types import Command  # noqa: E402

import graph as graph_mod  # noqa: E402
from support import consults, mailer  # noqa: E402

HERE = Path(__file__).resolve().parent
OUT = HERE / "fixtures"
DIAGNOSIS = {"2-1": "diffuse large B-cell lymphoma (stage III), R-CHOP 3주기 후 호중구감소성 발열"}
REPLY = {"2-1": {"replier": "이서준", "replied_at": "2181-05-15 11:20:00",
                 "text": "전형적인 고위험군 호중구감소성 발열입니다. 현재의 Cefepime 단독 요법은 가이드라인에 부합하므로 "
                         "유지하십시오. 해열되지 않거나 혈압이 저하되면 즉시 재협진 바랍니다.",
                 "source": "사람이 쓴 회신 (docs/scenario.md 환자 2 1차 회신)"}}
mailer.send = lambda to, *a, **k: {"sent": False, "dry_run": True, "to": to, "saved": None}   # 메일 만들지 않음


def make(key: str) -> Path:
    """시나리오 하나를 실행·승인해 고정본 파일 저장. 반환: 파일 경로."""
    req = {**json.loads((HERE / "scenarios.json").read_text(encoding="utf-8"))[key], "diagnosis": DIAGNOSIS.get(key, "")}
    tid = f"fixture-{key}-{uuid.uuid4().hex[:8]}"
    g = graph_mod.build_graph()
    cfg = {"configurable": {"thread_id": tid}}
    review = g.invoke({"request": req, "thread_id": tid}, cfg)["__interrupt__"][0].value
    g.invoke(Command(resume={"approved": True}), cfg)
    row = consults.get_by_thread(tid)
    assert row and row["approval_status"] == "approved", row
    sents = [s for sec in review["sections"] for s in sec["sentences"]]
    run = {"generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "model": os.getenv("HAI_MODEL"),
           "retry_count": review["retry_count"],
           "verdicts": {v: sum(1 for s in sents if s["verdict"] == v) for v in ("일치", "의뢰의 기재", "불일치", "근거 없음")},
           "note": "실제 LLM 1회 실행 결과. 이 고정본에 묶인 평가(예: 2-2 재협진)는 이 한 번의 초안에 의존"}
    consult = {k: v for k, v in row.items() if k not in ("consult_id", "replies", "prior_consult_id", "created_at")}
    OUT.mkdir(exist_ok=True)
    path = OUT / f"consult_{key}.json"
    path.write_text(json.dumps({"key": key, "run": run, "consult": consult, "reply": REPLY.get(key)},
                               ensure_ascii=False, indent=1), encoding="utf-8")
    return path


if __name__ == "__main__":
    for k in sys.argv[1:] or ["2-1"]:
        print("저장:", make(k))
