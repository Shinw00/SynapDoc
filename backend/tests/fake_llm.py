"""API 키 없이 흐름을 확인하는 가짜 LLM.

- 실제 모델 대신 미리 정한 답 반환
- 확인 대상: 그래프 연결, 시점 필터, 보충 조회, 검증, 재생성, 승인, 발송 (글 품질은 대상 아님)
- 초안에 일부러 틀린 문장 포함 (검증·재생성 동작 확인용)
"""
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

import schemas as S


class FakeToolModel(BaseChatModel):
    """3단계 에이전트 역할의 가짜 모델.

    - 1회차: 도구 3개 호출 (금지 인자 포함), 2회차: 과거 입원 Cr, 과거 기록 조회, 3회차: 종료
    - 일부 항목은 일부러 조회하지 않음 (보충 조회 확인용)
    """
    step: int = 0

    @property
    def _llm_type(self) -> str:
        """모델 종류 이름 ('fake')."""
        return "fake"

    def bind_tools(self, tools, **kwargs):
        """도구 연결 (가짜 모델이므로 자기 자신 반환)."""
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        """회차별로 정해 둔 도구 호출 또는 종료 메시지 반환."""
        self.step += 1
        if self.step == 1:
            calls = [
                {"name": "get_microbiology", "args": {"days": 14, "subject_id": 12345}, "id": "c1"},  # 금지 인자
                {"name": "get_prescriptions", "args": {"days": 14}, "id": "c2"},
                {"name": "get_labs", "args": {"names": ["White Blood Cells", "C-Reactive Protein", "Lactate",
                                                        "Creatinine"], "days": 7}, "id": "c3"},
            ]
            msg = AIMessage(content="", tool_calls=calls)
        elif self.step == 2:
            calls = [  # 기저치 확인용 과거 입원 재조회
                {"name": "get_labs", "args": {"names": ["Creatinine"], "admission_scope": "past"}, "id": "c4"},
                {"name": "get_past_records", "args": {}, "id": "c5"},
            ]
            msg = AIMessage(content="", tool_calls=calls)
        else:
            msg = AIMessage(content="수집 완료")
        return ChatResult(generations=[ChatGeneration(message=msg)])


class FakeLLM:
    """llm 모듈 대체용 가짜 LLM (get_llm, structured)."""
    def __init__(self):
        """호출된 스키마 이름 기록용 목록 생성."""
        self.calls = []

    def get_llm(self):
        """3단계 에이전트용 가짜 모델."""
        return FakeToolModel()

    def structured(self, schema, system, user):
        """스키마 이름별 정해 둔 답 반환 (_스키마이름 메서드)."""
        self.calls.append(schema.__name__)
        return getattr(self, f"_{schema.__name__}")(user)

    def _ParsedRequest(self, user):
        """1 요청 해석의 답: 사실 진술 4개, 질문 2개."""
        return S.ParsedRequest(
            facts=["수술 후 4일째부터 발열이 있다", "혈액배양에서 ESBL 대장균이 나왔다",
                   "현재 피페라실린-타조박탐을 투여 중이다", "CT에서 문합부 옆 액체 저류가 있다"],
            questions=["항생제 변경 여부", "치료 기간"])

    def _PlanAdjust(self, user):
        """2 체크리스트의 답: imaging 을 필수로, 추가 항목 없음."""
        return S.PlanAdjust(promote=["imaging"], extras=[])

    def _CrossCheck(self, user):
        """4 교차 확인의 답: 확인 불가 1개, 일치 3개 (없는 근거 ID 포함)."""
        return S.CrossCheck(results=[
            S.FactCheck(fact="수술 후 4일째부터 발열이 있다", verdict="확인 불가", note="체온 기록이 없음",
                        evidence_ids=[]),
            S.FactCheck(fact="혈액배양에서 ESBL 대장균이 나왔다", verdict="일치", evidence_ids=["micro:8002"]),
            S.FactCheck(fact="현재 피페라실린-타조박탐을 투여 중이다", verdict="일치",
                        evidence_ids=["rx:5005", "emar:rx5005", "없는:ID"]),
            S.FactCheck(fact="CT에서 문합부 옆 액체 저류가 있다", verdict="일치", evidence_ids=["rad:90000001-RR-12"]),
        ])

    def _Draft(self, user):
        """5 초안의 답.

        - 정상 문장, 의뢰의 기재 문장
        - 일부러 틀린 문장: 지어낸 내용, 날짜 오류, 없는 근거
        - 질문: 의뢰의 질문 2개(ref 0, 1), 제안 질문 1개
        """
        sen = S.Sentence
        return S.Draft(sections=[
            S.Section(key="reason", sentences=[
                sen(text="수술 후 발열과 함께 혈액배양에서 ESBL 생성 대장균이 확인되어, 항생제 변경 여부와 치료 기간에 대한 감염내과 의견을 요청드립니다.",
                    evidence_ids=["micro:8002"]),
                # 핵심 요약 예시 문장 (3문장 이내)
                sen(text="분리균은 현재 투여 중인 piperacillin-tazobactam에 내성(R)입니다.",
                    evidence_ids=["micro:8008", "rx:5005"]),
                sen(text="Creatinine은 기저치 0.8에서 5/16 1.5 mg/dL로 상승했습니다.",
                    evidence_ids=["lab:1001", "lab:1113"])]),
            S.Section(key="course", sentences=[
                sen(text="수술 후 4일째부터 발열이 있었습니다.", source="requester"),
                sen(text="5/14 피페라실린-타조박탐 4.5 g 정맥주사를 하루 4회로 시작하여 현재까지 투여 중이며, 마지막 투여는 5/16 10:00입니다.",
                    evidence_ids=["rx:5005", "emar:rx5005"])]),
            # 검증·재생성 시험용 문장 묶음 (경과, 병력 섹션)
            S.Section(key="course", sentences=[
                sen(text="5/14 채취한 혈액배양 한 세트에서 5/16 ESCHERICHIA COLI(ESBL 생성균)가 최종 동정되었습니다.",
                    evidence_ids=["micro:8002"]),
                sen(text="PIPERACILLIN/TAZO(MIC ≥128)에 내성(R)이며, MEROPENEM(MIC ≤0.25), ERTAPENEM에는 감수성(S)입니다.",
                    evidence_ids=["micro:8008", "micro:8009", "micro:8010"]),
                sen(text="혈액배양에서 반코마이신 내성 장알균도 함께 동정되었습니다.", evidence_ids=["micro:8002"])]),   # 지어낸 문장
            S.Section(key="course", sentences=[
                sen(text="CRP는 5/14 182 → 5/16 215 mg/L로 상승하였습니다.", evidence_ids=["lab:1106", "lab:1110"]),  # 날짜 오류
                sen(text="Creatinine은 이전 입원 시 기저치 0.8 mg/dL에서 5/14 1.3 → 5/15 1.6 → 5/16 1.5 mg/dL로 상승한 상태입니다.",
                    evidence_ids=["lab:1001", "lab:1107", "lab:1111", "lab:1113"])]),
            S.Section(key="imaging", sentences=[
                sen(text="5/14 복부·골반 CT에서 문합부 인접 3.2 x 2.8 cm 크기의 액체 저류가 확인되어 농양이 의심됩니다.",
                    evidence_ids=["rad:90000001-RR-12"])]),
            S.Section(key="history", sentences=[
                sen(text="약물 알레르기: Sulfa (Sulfonamide Antibiotics).", evidence_ids=["ds:90000001-DS-3"]),
                sen(text="5/17 메로페넴으로 변경되었습니다.", evidence_ids=["rx:9999"])]),                       # 없는 근거
        ], questions=[
            S.Question(ref=0, text="피페라실린-타조박탐에 내성인 ESBL 대장균 균혈증에 대해 항생제 변경이 필요한지 의견 부탁드립니다."),
            S.Question(ref=1, text="권장 치료 기간에 대해 의견 부탁드립니다."),
            S.Question(text="현재 신기능을 고려한 항생제 용량 조절에 대해 의견 부탁드립니다.",
                       reason="크레아티닌이 기저치 0.8 에서 1.5 로 상승"),
        ])

    def _Judgements(self, user):
        """6 검증 의미 판정의 답.

        - 한글 약 이름이 근거의 영문 표기에 없으면 불일치 (실제 LLM 이 맡는 한글 이름 대조의 흉내)
        - 그 밖의 문장: 불일치 없음
        """
        import re
        korean = {"반코마이신": "vancomycin", "피페라실린": "piperacillin", "메로페넴": "meropenem"}
        out = []
        for sid, block in re.findall(r"문장 (s\d+): (.*?)(?=\n\n문장 s\d+:|\Z)", user, re.S):
            sentence, _, cited = block.partition("\n인용한 근거:")
            bad = [k for k, v in korean.items() if k in sentence and v not in cited.lower()]
            out.append(S.Judgement(sid=sid, mismatch=f"문장의 {bad[0]} ↔ 근거에 없음" if bad else "",
                                   has_mismatch=bool(bad)))
        return S.Judgements(results=out)

    def _Revision(self, user):
        """7 재생성의 답: CRP 문장은 날짜를 고쳐 replace, 나머지는 delete."""
        import re
        fixes = []
        for sid, text in re.findall(r"- (s\d+) \| 문장: (.*?) \| 인용", user):
            if "CRP" in text:
                fixes.append(S.Fix(sid=sid, action="replace", text="CRP는 5/14 182 → 5/15 215 mg/L로 상승하였습니다.",
                                   evidence_ids=["lab:1106", "lab:1110"]))
            else:
                fixes.append(S.Fix(sid=sid, action="delete"))
        return S.Revision(fixes=fixes)
