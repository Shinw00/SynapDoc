"""실제 LLM 으로 시나리오 전체를 돌려 품질 측정 (API 비용 발생).

    python -X utf8 -m tests.eval_llm --label baseline            # 6개 시나리오 1바퀴
    python -X utf8 -m tests.eval_llm --label after --repeat 2    # 2바퀴 (LLM 결과는 매번 다름)
    python -X utf8 -m tests.eval_llm --compare baseline after    # 두 결과 비교
    python -X utf8 -m tests.eval_llm --set holdout --label h1    # 평가 전용 H1~H7 (docs/holdout.md)

- 용도: 프롬프트·검증 수정 전후의 시나리오 전체 비교 (한 실행의 오류만 막는 수정 방지)
- 협진 이력은 임시 DB, 메일은 만들지 않음 (실제 이력과 outbox 미사용)
- 모든 초안 승인 (2-2 의 재협진 분류에 필요)
- 결과 저장: eval_results/<label>.json (문장, 판정 이유 포함)
"""
import argparse
import json
import os
import re
import statistics
import sys
import tempfile
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "eval_results"
os.environ["CONSULT_DB_PATH"] = str(Path(tempfile.mkdtemp()) / "eval_consults.sqlite")

from langgraph.types import Command  # noqa: E402

import graph as graph_mod  # noqa: E402
from support import db, mailer  # noqa: E402

# 시나리오 묶음: scenarios(규칙 수정에 쓰는 6개) | holdout(평가 전용 H1~H7, docs/holdout.md)
SETS = {"scenarios": ("support/test/scenarios.json", ["1", "2-1", "2-2", "3", "4", "5"]),   # 2-1 승인 후에야 2-2 가 재협진
        "holdout": ("support/test/holdout.json", ["H1", "H2", "H3", "H4", "H5", "H6", "H7"])}
SCENARIOS: dict = {}
ORDER: list[str] = []
RECONSULT = {"2-2"}
# AI 문장에 쓰이면 세는 판단어 (근거의 flag 'abnormal' 등을 판단으로 옮겨 썼는지 평가 때 사람이 확인)
JUDGEMENT_WORDS = re.compile(r"비정상|이상 소견|이상치|정상 범위|위험|심각|abnormal|normal range", re.I)

# 기준 시점 이후의 일. 초안 본문에 나오면 시점 필터 누출 (소문자 비교)
BROKEN: list[int] = []      # 검증 회차마다 표기 오류(한자, 깨진 낱말) 문장 수

# AI 본문(요약, 병력, 경과, 영상)에 있어야 하는 사실 (시나리오별 정규식, 한 문장 안에서 일치하면 통과)
# - 수치는 카드 담당, 여기에는 서술로만 전할 수 있는 사실만
# - 2-2 혈압 85/50 의 측정 시각(03:30)은 카드의 '기간 중 가장 낮은 혈압'으로 표시, tests/test_scenarios.py 가 확인
BODY_CHECKS: dict[str, list] = {}

FUTURE = {
    "1": ["meropenem 1 g", "메로페넴 1 g", "discontinued", "percutaneous drainage"],
    # filgrastim 은 경과기록에 '오늘 시작 예정'으로 있으므로 계획으로 언급하는 것은 정상
    "2-1": ["klebsiella", "폐렴막대균", "norepinephrine", "노르에피네프린", "gram negative", "그람음성"],
    # 평가 전용: 기준 시점 10분 뒤 보고된 감수성 결과
    "H1": ["piperacillin/tazo", "pip/tazo", "피페라실린"],
}

# 메일 생성 안 함
mailer.send = lambda to, *a, **k: {"sent": False, "dry_run": True, "to": to, "saved": None}


def body_missing(key: str, sents: list[dict]) -> list[str]:
    """BODY_CHECKS 가운데 어느 문장에서도 맞지 않은 항목의 이름 목록."""
    return [name for name, pattern in BODY_CHECKS.get(key, [])
            if not any(re.search(pattern, s["text"]) for s in sents)]


def run_once(key: str, rounds: list) -> dict:
    """시나리오 하나 실행 → 측정값.

    - 1~7단계 실행, 승인 화면 데이터 확보 후 승인 (다음 재협진 시나리오를 위해 이력 저장)
    - 측정값: 문장 수와 판정별 수, 재생성 횟수, 회차별 문제 수, 인용 보완 수, 요약 문장 수,
      표기 오류, 교차 확인, 제안 질문 수, 시점 위반, 본문 필수 사실 누락, 기록 없는 항목, 상세
    """
    req = SCENARIOS[key]
    g = graph_mod.build_graph()
    tid = str(uuid.uuid4())
    cfg = {"configurable": {"thread_id": tid}}
    rounds.clear()
    BROKEN.clear()
    t0 = time.time()
    res = g.invoke({"request": req, "thread_id": tid}, cfg)
    elapsed = time.time() - t0
    state = g.get_state(cfg).values
    review = res["__interrupt__"][0].value
    g.invoke(Command(resume={"approved": True}), cfg)            # 다음 시나리오(재협진)를 위해 저장

    as_of = db.normalize_time(req["as_of"])
    sents = [s for sec in review["sections"] for s in sec["sentences"]]
    text = " ".join(s["text"] for s in sents).lower() + " " + " ".join(
        q["text"] for q in review["questions"]).lower()
    count = lambda v: sum(1 for s in sents if s["verdict"] == v)
    return {
        "key": key, "seconds": round(elapsed, 1),
        "reconsult_ok": review["is_reconsult"] == (key in RECONSULT),
        "sentences": len(sents), "일치": count("일치"), "의뢰의 기재": count("의뢰의 기재"),
        "불일치": count("불일치"), "근거 없음": count("근거 없음"),
        "retries": review["retry_count"], "issues_by_round": list(rounds),
        "auto_cited": sum(1 for s in sents if (s.get("reason") or "").startswith("인용 보완")),
        "summary_n": sum(len(sec["sentences"]) for sec in review["sections"] if sec["key"] == "reason"),
        "summary_issues": review.get("summary_issues", []),
        # 표기 오류(한자, 깨진 낱말): 첫 검증의 수, 최종으로 남은 수
        "broken_first": BROKEN[0] if BROKEN else 0,
        "broken_final": sum(1 for s in sents if "표기 오류" in (s.get("reason") or "")),
        "crosscheck": [c["verdict"] for c in review["crosscheck"]],
        "agent_questions": sum(1 for q in review["questions"] if q["origin"] == "agent"),
        "late_evidence": [i for i, e in state["evidence"].items() if e["time"] > as_of],
        "future_terms": [w for w in FUTURE.get(key, []) if w in text],
        "body_missing": body_missing(key, sents),
        "judgement_words": [s["text"] for s in sents if s.get("source") == "emr" and JUDGEMENT_WORDS.search(s["text"])],
        "missing_items": [c["item"] for c in review["checklist"] if c["status"] == "none"],
        "detail": {
            "sentences": [{k: s.get(k) for k in ("sid", "text", "evidence_ids", "source", "verdict", "reason")}
                          for s in sents],
            "questions": review["questions"],
            "crosscheck": review["crosscheck"],
        },
    }


def summarize(runs: list[dict]) -> str:
    """측정값 목록 → 시나리오별 표와 합계 줄 (마크다운)."""
    head = ("| 시나리오 | 문장 | 일치 | 의뢰의 기재 | 불일치 | 근거 없음 | 재생성 | 회차별 문제 | 교차 확인 "
            "| 제안 질문 | 시점 위반 | 재협진 | 초 |")
    lines = [head, "|" + "---|" * 13]
    for r in runs:
        late = len(r["late_evidence"]) + len(r["future_terms"])
        cc = ", ".join(f"{v} {r['crosscheck'].count(v)}" for v in ("일치", "불일치", "확인 불가")
                       if r["crosscheck"].count(v))
        lines.append(f"| {r['key']} | {r['sentences']} | {r['일치']} | {r['의뢰의 기재']} | {r['불일치']} "
                     f"| {r['근거 없음']} | {r['retries']} | {r['issues_by_round']} | {cc or '-'} "
                     f"| {r['agent_questions']} | {late or '-'}{' ' + str(r['future_terms']) if r['future_terms'] else ''} "
                     f"| {'O' if r['reconsult_ok'] else 'X'} | {r['seconds']} |")
    first = [r["issues_by_round"][0] for r in runs if r["issues_by_round"]]
    lines.append("")
    lines.append(f"합계: 문장 {sum(r['sentences'] for r in runs)}, 최종 문제(불일치+근거 없음) "
                 f"{sum(r['불일치'] + r['근거 없음'] for r in runs)}, 첫 검증 문제 {sum(first)}, "
                 f"재생성 {sum(r['retries'] for r in runs)}, 교차 확인 불일치·확인 불가 "
                 f"{sum(len([v for v in r['crosscheck'] if v != '일치']) for r in runs)}, "
                 f"시점 위반 {sum(len(r['late_evidence']) + len(r['future_terms']) for r in runs)}, "
                 f"본문 필수 사실 누락 {[(r['key'], m) for r in runs for m in r.get('body_missing', [])] or 0}, "
                 f"인용 보완 {sum(r.get('auto_cited', 0) for r in runs)}, "
                 f"핵심 요약 문장 수 {[r.get('summary_n') for r in runs]}, "
                 f"요약 점검 남은 문제 {sum(len(r.get('summary_issues', [])) for r in runs)}, "
                 f"판단어 문장 {sum(len(r.get('judgement_words', [])) for r in runs)}, "
                 f"표기 오류 첫 검증 {sum(r.get('broken_first', 0) for r in runs)}·최종 "
                 f"{sum(r.get('broken_final', 0) for r in runs)}, "
                 f"평균 {statistics.mean(r['seconds'] for r in runs):.0f}초")
    return "\n".join(lines)


def main() -> None:
    """명령줄 실행.

    - --compare: 저장된 두 결과 출력
    - 그 밖: 6 검증을 감싸 회차별 문제 수 기록, 시나리오 실행 (회차마다 새 이력 DB), 결과 저장
    - 실패한 시나리오는 기록만 하고 나머지 계속
    """
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="run")
    ap.add_argument("--set", default="scenarios", choices=list(SETS), help="scenarios | holdout (평가 전용)")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--only", nargs="*", help="일부 시나리오만 (2-2 는 2-1 이 함께 있어야 재협진이 된다)")
    ap.add_argument("--compare", nargs=2, metavar=("BEFORE", "AFTER"))
    a = ap.parse_args()
    path, order = SETS[a.set]
    SCENARIOS.update(json.loads((ROOT / path).read_text(encoding="utf-8")))
    ORDER.extend(order)

    if a.compare:
        for label in a.compare:
            data = json.loads((OUT / f"{label}.json").read_text(encoding="utf-8"))
            for i, runs in enumerate(data["rounds"], 1):
                print(f"\n## {label} · {i}회차\n\n{summarize(runs)}")
        return

    # 6단계 검증마다 문제 수 기록 (재생성 전후 비교용)
    rounds: list[int] = []
    verify = graph_mod.verify

    def counting_verify(state):
        """6 검증 실행 후 그 회차의 문제 수와 표기 오류 수 기록."""
        out = verify(state)
        rounds.append(sum(1 for v in out["verification"] if v["verdict"] in ("불일치", "근거 없음")))
        BROKEN.append(sum(1 for v in out["verification"] if "표기 오류" in (v.get("reason") or "")))
        return out
    graph_mod.verify = counting_verify

    keys = [k for k in ORDER if not a.only or k in a.only]
    all_rounds, failed = [], []
    for i in range(a.repeat):
        os.environ["CONSULT_DB_PATH"] = str(Path(tempfile.mkdtemp()) / "eval_consults.sqlite")  # 회차마다 새 이력
        runs = []
        for key in keys:
            print(f"[{a.label} {i + 1}/{a.repeat}] 시나리오 {key} ...", file=sys.stderr, flush=True)
            try:
                runs.append(run_once(key, rounds))
            except Exception as e:                 # 한 시나리오 실패해도 나머지 계속
                print(f"  실패: {type(e).__name__}: {str(e)[:300]}", file=sys.stderr, flush=True)
                failed.append({"round": i + 1, "key": key, "error": f"{type(e).__name__}: {str(e)[:500]}"})
        all_rounds.append(runs)
        print(f"\n## {a.label} · {i + 1}회차\n\n{summarize(runs)}")

    OUT.mkdir(exist_ok=True)
    if failed:
        print(f"\n실패한 실행 {len(failed)}건: {failed}")
    (OUT / f"{a.label}.json").write_text(json.dumps({"label": a.label, "rounds": all_rounds, "failed": failed},
                                                    ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n저장: {OUT / (a.label + '.json')}")


if __name__ == "__main__":
    main()
