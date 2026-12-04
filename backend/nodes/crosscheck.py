"""4. 교차 확인

- 의뢰의 진술(1단계의 사실 진술)과 수집된 기록의 대조 (LLM)
- 판정: 일치 / 불일치 / 확인 불가. 근거 ID 없는 '일치' → 확인 불가
- 진단명 진술: 소견별 판정을 코드가 종합
- 설명 글의 표기 오류(한자·깨진 낱말) 확인
"""
import llm
import prompts
from logger import log
from nodes.common import catalog
from nodes.verify import RE_BROKEN
from schemas import CrossCheck

STEP = "4 교차 확인"


def _combine_findings(r: dict, evidence: dict) -> None:
    """진단명 진술의 소견별 판정 종합 (r 을 제자리에서 수정).

    - 근거 ID 없는 소견의 '일치' → 확인 불가
    - 불일치 소견 하나라도 있음 → 불일치
    - 확인된 소견이 있고 확인 불가 소견 없음 → 일치
    - 그 밖 → 확인 불가 (확인하지 못한 소견은 note 에 기록)
    """
    fs = r["findings"]
    for f in fs:
        f["evidence_ids"] = [i for i in f["evidence_ids"] if i in evidence]
        if f["verdict"] == "일치" and not f["evidence_ids"]:
            f["verdict"] = "확인 불가"
    by = {v: [f["finding"] for f in fs if f["verdict"] == v] for v in ("일치", "불일치", "확인 불가")}
    if by["불일치"]:
        r["verdict"] = "불일치"
        r["note"] = "; ".join(f"{f['finding']}: {f['note']}" for f in fs if f["verdict"] == "불일치")
    elif by["일치"] and not by["확인 불가"]:
        r["verdict"], r["note"] = "일치", f"소견별 일치: {', '.join(by['일치'])}"
    else:
        r["verdict"] = "확인 불가"
        r["note"] = (f"확인된 소견: {', '.join(by['일치']) or '없음'} / "
                     f"기록에서 확인하지 못한 소견: {', '.join(by['확인 불가'])}")
    r["evidence_ids"] = sorted({i for f in fs for i in f["evidence_ids"]})


def _broken(results: list[dict]) -> list[str]:
    """설명 글(note, 소견별 note)에 섞인 한자·깨진 낱말 목록."""
    notes = [r.get("note") or "" for r in results] + [f.get("note") or "" for r in results
                                                      for f in r.get("findings") or []]
    return [m for n in notes for m in RE_BROKEN.findall(n)]


def crosscheck(state: dict) -> dict:
    """4단계 노드.

    - 사실 진술이 없으면 빈 결과
    - 설명 글에 표기 오류 → 한 번 다시 요청, 오류가 적은 쪽 사용. 남은 오류는 설명 끝에 표시
    - LLM 실패 → 모든 진술을 '확인 불가'로
    - 없는 근거 ID 제거
    - 반환: {"crosscheck": [{fact, verdict, evidence_ids, note, findings}]}
    """
    facts = state["parsed"]["facts"]
    evidence = state["evidence"]
    if not facts:
        return {"crosscheck": []}
    user = (f"기준 시점: {state['request']['as_of']}\n\n사실 진술:\n"
            + "\n".join(f"- {f}" for f in facts) + f"\n\n수집된 근거:\n{catalog(evidence)}")
    try:
        results = [r.model_dump() for r in llm.structured(CrossCheck, prompts.CROSSCHECK, user).results]
        # 설명 글 표기 검사 (화면에 그대로 표시됨). 한자·깨진 낱말 → 한 번 재요청
        if _broken(results):
            log(STEP, f"설명 글 표기 오류 {_broken(results)} → 다시 요청")
            retry = [r.model_dump() for r in llm.structured(
                CrossCheck, prompts.CROSSCHECK + "\n\n설명(note)에 한자나 일본어 문자를 쓰지 않습니다.", user).results]
            results = retry if len(_broken(retry)) < len(_broken(results)) else results
    except llm.PromptTooLarge:   # 상한 초과는 다음 단계로 넘기지 않음 (또 큰 요청)
        raise
    except Exception as e:
        log(STEP, f"교차 확인 실패: {e}")
        results = [{"fact": f, "verdict": "확인 불가", "evidence_ids": [], "note": "교차 확인을 수행하지 못함"}
                   for f in facts]

    for r in results:
        if r.get("findings"):
            _combine_findings(r, evidence)
        r["evidence_ids"] = [i for i in r["evidence_ids"] if i in evidence]   # 없는 근거 ID 제거
        if r["verdict"] == "일치" and not r["evidence_ids"]:
            r["verdict"], r["note"] = "확인 불가", "뒷받침하는 근거가 지정되지 않음"
        bad = RE_BROKEN.findall(r.get("note") or "")   # 남은 표기 오류 → 설명 끝에 표시 (findings 종합 뒤 최종 note 기준)
        if bad:
            r["note"] += f" (표기 오류: {', '.join(bad)})"
    log(STEP, ", ".join(f"{r['verdict']}" for r in results))
    for r in results:
        if r["verdict"] != "일치":
            log(STEP, f"  {r['verdict']}: {r['fact']} — {r['note']}")
    return {"crosscheck": results}
