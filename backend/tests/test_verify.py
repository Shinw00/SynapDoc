"""6 검증의 코드 검사 회귀 테스트 (LLM, DB 없음).

    python -m tests.test_verify

- BAD: 걸려야 하는 문장 (설계 검토에서 찾은 통과 구멍의 반례)
- GOOD: 통과해야 하는 문장 (고친 검사가 정상 문장을 잘못 거르지 않는지)
- 의뢰서 질문의 출처를 코드가 정하는지, 의미 판정이 has_mismatch 로 정해지는지
- 인용 보완이 후보가 둘 이상이면 아무것도 더하지 않는지
"""
from nodes import verify
from nodes.draft import build_questions
from nodes.verify import check_sentence, complete_citations
from schemas import Judgement, Judgements, Question


def ev(text: str, names=(), dates=("2181-05-21 04:00:00",), eid="x", table="t") -> dict:
    """시험용 근거 하나. names: 근거에 적힌 약 이름 (처방·투여·감수성 결과의 DB 값)."""
    return {"id": eid, "table": table, "kind": "k", "time": dates[0], "text": text, "dates": list(dates),
            "names": list(names)}


def cited(evidence) -> list[dict]:
    """시험 사례의 근거: 글만 있으면 글, (글, 약 이름 목록) 이면 약 이름 포함."""
    return [ev(*evidence) if isinstance(evidence, tuple) else ev(evidence)]


BAD = [
    ("앞 글자만 같은 다른 약", "Ceftriaxone 2 g 투여", "Ceftazidime 2 g IV"),
    ("복합제 이름 일부", "Ampicillin 3 g 투여", ("Ampicillin-Sulbactam 3 g IV", ["Ampicillin-Sulbactam"])),
    ("복합 이름 일부 (항균제 아님)", "Albuterol 흡입",
     ("Ipratropium-Albuterol Neb 3 mL IH, 1일 4회", ["Ipratropium-Albuterol Neb"])),
    ("시각", "5/21 10:00 마지막 투여", "Ampicillin-Sulbactam Administered (투여 2181-05-21 04:00)"),
    ("10 미만 수치", "Lactate 8 mmol/L", "Lactate 4.0 mmol/L"),
    ("용량", "Meropenem 2 g 투여", "Meropenem 1 g IV"),
    ("MSSA 를 MRSA 로", "MRSA 동정", "STAPHYLOCOCCUS AUREUS. OXACILLIN S"),
    ("근거 날짜의 숫자", "WBC 21 K/uL", "White Blood Cells 9.8 K/uL"),
    ("근거 시각의 숫자", "CRP 10 mg/L", "C-Reactive Protein 182 mg/L (채혈 2181-05-14 10:00)"),
    ("참고범위 숫자", "WBC 11 K/uL", "White Blood Cells 9.8 K/uL (채혈 2181-05-21 04:00, 현재 입원, 참고범위 4~11)"),
    ("입원 ID 숫자", "WBC 90100001", "White Blood Cells 9.8 K/uL (채혈 2181-05-21 04:00, 과거 입원 90100001)"),
    ("한국어 시각", "5/21 오전 10시 마지막 투여", "Ampicillin-Sulbactam Administered (투여 2181-05-21 04:00)"),
    ("한국어 시각 (오후)", "5/21 오후 4시 투여", "Ampicillin-Sulbactam Administered (투여 2181-05-21 04:00)"),
    ("한글 이름 뒤 수치", "젖산 8로 상승", "Lactate 4.0 mmol/L"),
    ("조사 붙은 영문 이름 뒤 수치", "WBC는 9로 감소", "White Blood Cells 9.8 K/uL"),
    ("자정을 정오로", "5/21 밤 12시 투여", "Cefepime Administered (투여 2181-05-21 12:00)"),
    ("위치 표현을 시각으로", "5/21 1:00 투여", "CT (판독 2181-05-21 09:00)\n1시 방향 병변"),
    ("미확정 근거 시각보다 구체적", "5/21 22:00 투여", "경과기록 (작성 2181-05-21 23:00)\n10시 투여"),
    ("미확정 근거 시각보다 구체적 (오전)", "5/21 오전 10시 투여", "경과기록 (작성 2181-05-21 23:00)\n10시 투여"),
    ("중환자실 주입 근거 ID", "Phenylephrine 주입(ie:2)",
     "중환자실 주입 기록: Phenylephrine 0.96 mg, 속도 1 mcg/kg/min, 시작 2181-05-12 06:00"),
    ("주입 기록 테이블 이름", "inputevents 에 Phenylephrine 기록",
     "중환자실 주입 기록: Phenylephrine 0.96 mg, 속도 1 mcg/kg/min, 시작 2181-05-12 06:00"),
]

GOOD = [
    ("복합제 전체", "분리균은 현재 투여 중인 piperacillin-tazobactam에 내성(R)입니다.",
     ("항생제: PIPERACILLIN/TAZO MIC >=128 → 판정 R | Piperacillin-Tazobactam 4.5 g IV",
      ["PIPERACILLIN/TAZO", "Piperacillin-Tazobactam"])),
    ("감수성의 단일 약", "AMPICILLIN R, AMPICILLIN/SULBACTAM R",
     ("항생제: AMPICILLIN MIC >=32 → 판정 R | 항생제: AMPICILLIN/SULBACTAM MIC >=32 → 판정 R",
      ["AMPICILLIN", "AMPICILLIN/SULBACTAM"])),
    ("MRSA", "MRSA 동정", "균: STAPHYLOCOCCUS AUREUS | 비고: METHICILLIN RESISTANT STAPHYLOCOCCUS AUREUS (MRSA)."),
    ("CRE", "CRE 동정", "비고: Carbapenem-resistant Enterobacterales (CRE). Carbapenemase producer."),
    ("한글 약 이름", "피페라실린-타조박탐 4.5 g 투여", "Piperacillin-Tazobactam 4.5 g IV, 1일 4회"),
    ("한글 균 이름", "그람양성알균이 관찰됨", "GRAM POSITIVE COCCI IN CLUSTERS."),
    ("날짜 + 시각", "5/21 04:00 마지막 투여", "Ampicillin-Sulbactam Administered (투여 2181-05-21 04:00)"),
    ("경과기록 안의 시각", "5/17 03:30 혈압 85/50", "Progress Note (작성 2181-05-17 05:00)\nBP 85/50 at 03:30, HR 128"),
    ("용량", "Meropenem 1 g 투여", "Meropenem 1 g IV"),
    ("연도", "2179년 3월 입원 당시 폐렴", "퇴원요약지 Community-acquired pneumonia"),
    ("복수형과 횟수", "Blood cultures 2세트", "BLOOD CULTURE"),
    ("횟수", "하루 4회 투여", "Piperacillin-Tazobactam 4.5 g IV, 1일 4회"),
    ("입원 일수", "입원 12일째 발열", "Progress Note\nHospital day 12. 입원 12일째 발열"),
    ("환자 나이", "환자 15세", "환자 90000001: 15세 남성"),
    ("한국어 시각 (오전)", "5/21 오전 4시 마지막 투여", "Ampicillin-Sulbactam Administered (투여 2181-05-21 04:00)"),
    ("한국어 시각 (표시 없음)", "5/21 10시 투여", "Cefepime Administered (투여 2181-05-21 22:00)"),
    ("한국어 시각 (분)", "5/17 새벽 3시 30분 혈압 85/50", "Progress Note (작성 2181-05-17 05:00)\nBP 85/50 at 03:30"),
    ("기간은 시각 아님", "3시간 간격으로 측정", "Vital signs q3h"),
    ("한글 이름 뒤 수치", "젖산 4.0으로 상승", "Lactate 4.0 mmol/L"),
    ("한글 뒤 횟수", "혈액배양 2세트 채취", "BLOOD CULTURE"),
    ("제2형", "제2형 당뇨병", "Type 2 diabetes mellitus"),
    ("근거 글의 한국어 시각", "5/21 새벽 4시 마지막 투여", "경과기록 (작성 2181-05-21 09:00)\n새벽 4시 마지막 투여 후 중단"),
    ("종류 단위", "항생제 2종 병용", "Cefepime 2 g IV, Vancomycin 1 g IV"),
    ("병기 단위", "병기 3기", "Diffuse large B-cell lymphoma, stage III"),
    ("자정", "5/21 밤 12시 투여", "Cefepime Administered (투여 2181-05-21 00:00)"),
    ("정오", "5/21 오후 12시 투여", "Cefepime Administered (투여 2181-05-21 12:00)"),
    ("표시 없는 12시", "5/21 12시 투여", "Cefepime Administered (투여 2181-05-21 00:00)"),
    ("미확정 근거 시각과 같은 표기", "5/21 10시 투여", "경과기록 (작성 2181-05-21 23:00)\n10시 투여"),
    ("위치 표현", "1시 방향 병변", "CT (판독 2181-05-21 09:00)\n1시 방향 병변"),
    ("근거 본문의 월/일 날짜", "R-CHOP 1주기를 3/29 에 시행받음",
     ("퇴원요약지 (작성 2181-04-04 14:00)\nReceived cycle 1 of R-CHOP on 3/29 without complication.", (),
      ("2181-04-04 00:00:00", "2181-04-04 14:00:00"))),
]


def test_sentences():
    """BAD 는 모두 걸림, GOOD 은 모두 통과."""
    for name, text, evidence in BAD:
        assert check_sentence({"text": text, "source": "emr"}, cited(evidence)), f"통과하면 안 됨: {name}"
    for name, text, evidence in GOOD:
        problems = check_sentence({"text": text, "source": "emr"}, cited(evidence))
        assert not problems, f"걸리면 안 됨: {name} {problems}"


def test_internal_ids():
    """환자·입원·검체 번호는 실제 번호와 같을 때만 표기 오류 (숫자 길이로 짐작하지 않음)."""
    ids = {90000005, 90500000, 90500001, 95000501}
    ds = ev("퇴원요약지 (입원 2179-11-20~2179-11-23, 작성 2179-11-23 14:00)\nLeft lower leg cellulitis treated with IV cefazolin")
    leak = check_sentence({"text": "과거 입원(90500000)에서 cellulitis로 cefazolin 치료", "source": "emr"}, [ds],
                          internal_ids=ids)
    assert any("입원·검체 번호" in p for p in leak) and not any("수치 불일치" in p for p in leak), leak
    viral = ev("HBV DNA 1200000 IU/mL (채혈 2181-05-21 04:00, 현재 입원)")
    assert not check_sentence({"text": "HBV DNA 1200000 IU/mL", "source": "emr"}, [viral], internal_ids=ids)


def test_questions():
    """의뢰의 질문은 parsed 에서 옴. ref 가 없거나 틀린 질문은 제안 질문(승인 대기)."""
    asked = ["항생제 변경 여부", "치료 기간"]
    raw = [Question(ref=1, text="권장 치료 기간에 대해 의견 부탁드립니다."),
           Question(ref=7, text="없는 번호를 단 질문"),
           Question(text="신기능을 고려한 용량 조절")]
    qs = build_questions(raw, asked)
    assert [q["origin"] for q in qs] == ["requester", "requester", "agent", "agent"], qs
    assert qs[0]["text"] == "항생제 변경 여부"                       # 다듬은 문장이 없으면 원래 문장
    assert qs[1]["text"].startswith("권장 치료 기간") and qs[1]["original"] == "치료 기간"
    assert qs[0]["approved"] is True and qs[2]["approved"] is None


def test_judge():
    """의미 판정은 has_mismatch 기준. 설명에 '일치함'이 섞여 있어도 true 면 불일치."""
    def fake(schema, system, user):
        """llm.structured 대체: 불일치(true) 1건, 메모만 있는 일치(false) 1건 반환."""
        return Judgements(results=[
            Judgement(sid="s1", mismatch="용량은 근거와 일치함. 다만 날짜가 5/15 가 아니라 5/16 임", has_mismatch=True),
            Judgement(sid="s2", mismatch="의심 표현이므로 일치", has_mismatch=False)])
    original = verify.llm.structured
    verify.llm.structured = fake
    try:
        by_sid = {"s1": {"sid": "s1", "verdict": "일치", "reason": ""},
                  "s2": {"sid": "s2", "verdict": "일치", "reason": ""}}
        verify.judge_meaning([({"sid": "s1", "text": "a"}, []), ({"sid": "s2", "text": "b"}, [])], by_sid)
    finally:
        verify.llm.structured = original
    assert by_sid["s1"]["verdict"] == "불일치", by_sid
    assert by_sid["s2"]["verdict"] == "일치" and "의미 대조 메모" in by_sid["s2"]["reason"], by_sid


def test_citation_ambiguous():
    """같은 날 같은 값의 기록이 둘이면 인용 보완 없음."""
    s = {"text": "5/21 WBC 12.5 K/uL", "evidence_ids": ["lab:a"]}
    cited = [ev("C-Reactive Protein 168 mg/L", eid="lab:a")]
    stored = {"lab:b": ev("White Blood Cells 12.5 K/uL", eid="lab:b"),
              "lab:c": ev("White Blood Cells 12.5 K/uL (재검)", eid="lab:c")}
    problems = check_sentence(s, cited)
    assert problems
    assert complete_citations(s, cited, problems, stored, 0, "2181-05-22 00:00:00") == []
    assert s["evidence_ids"] == ["lab:a"]


if __name__ == "__main__":
    for t in (test_sentences, test_internal_ids, test_questions, test_judge, test_citation_ambiguous):
        t()
        print(f"[통과] {t.__doc__.splitlines()[0]}")
