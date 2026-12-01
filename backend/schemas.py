"""LLM 답의 형식 (llm.structured 에 넘기는 pydantic 모델).

- 단계별 모델: 1 요청 해석, 2 체크리스트, 4 교차 확인, 5 초안, 6 검증(의미 판정), 7 재생성
- 클래스 설명은 docstring 대신 # 주석 (docstring 은 LLM 에 보내는 도구 설명에 포함됨)
- 필드의 description 은 LLM 에 보내는 지시의 일부
"""
from typing import Literal

from pydantic import BaseModel, Field

ToolName = Literal["get_microbiology", "get_prescriptions", "get_administrations", "get_labs",
                   "get_radiology", "get_past_records", "get_admission_info", "get_vitals",
                   "get_procedures", "get_progress_notes"]


# ── 1. 요청 해석 ──────────────────────────────────────────────────────
# - 의뢰의 입력을 사실 진술과 질문으로 나눈 결과
class ParsedRequest(BaseModel):
    facts: list[str] = Field(description="의사가 사실로 말한 내용. 한 문장에 하나씩.")
    questions: list[str] = Field(description="의사가 감염내과에 묻는 질문. 한 문장에 하나씩.")


# ── 2. 체크리스트 ─────────────────────────────────────────────────────
# - 항목표에 없지만 이 환자에게 필요한 항목 하나
class ExtraItem(BaseModel):
    item: str = Field(description="추가로 확인할 항목 이름 (예: 호중구 수)")
    tool: ToolName
    keyword: str = Field(description="조회·판정에 쓸 영문 검색어 (예: Neutrophil). 검사면 검사 이름.")
    reason: str


# - 고정 항목표의 조정: 필수로 올릴 선택 항목, 추가 항목
class PlanAdjust(BaseModel):
    promote: list[str] = Field(default_factory=list, description="이 환자에서 필수로 올릴 선택 항목의 key")
    extras: list[ExtraItem] = Field(default_factory=list, description="항목표에 없지만 이 환자에게 필요한 항목. 없으면 빈 목록.")


# ── 4. 교차 확인 ──────────────────────────────────────────────────────
# - 진단명 진술을 이루는 소견 하나의 대조 결과
# - 필드 순서: 설명(note) → 근거 ID → 판정 (판정에 앞서 이유)
class Finding(BaseModel):
    finding: str = Field(description="진단명을 이루는 소견 하나 (병명, 수술, 균, 영상 소견 등)")
    note: str = Field(default="", description="대조 결과. 판정보다 먼저 쓴다.")
    evidence_ids: list[str] = Field(description="대조한 근거 ID. 근거가 없으면 빈 목록 []")
    verdict: Literal["일치", "불일치", "확인 불가"]


# - 의뢰의 진술 하나의 대조 결과
# - 필드 순서: 설명(note) → 근거 ID → 판정 (판정에 앞서 이유)
class FactCheck(BaseModel):
    fact: str
    findings: list[Finding] = Field(default_factory=list,
                                    description="진단명 진술일 때만 소견별로 나누어 채운다. 그 밖에는 비워 둔다.")
    note: str = Field(default="", description="대조 결과를 한 문장으로. 판정보다 먼저 쓴다.")
    evidence_ids: list[str] = Field(description="대조한 근거 ID. 일치·불일치면 반드시 적는다. 근거가 없으면 []")
    verdict: Literal["일치", "불일치", "확인 불가"]


class CrossCheck(BaseModel):
    results: list[FactCheck]


# ── 5. 초안 ───────────────────────────────────────────────────────────
# - 초안 문장 하나와 그 근거
class Sentence(BaseModel):
    text: str
    evidence_ids: list[str] = Field(default_factory=list, description="이 문장을 뒷받침하는 근거 ID")
    source: Literal["emr", "requester"] = Field(
        default="emr", description="emr: 기록에 근거 / requester: 기록에는 없고 의뢰의가 말한 내용")


class Section(BaseModel):
    key: str
    sentences: list[Sentence]


# - 의뢰서 질문 하나
# - 출처(의뢰의 질문 / 에이전트 제안)는 LLM 이 아니라 코드가 ref 로 결정 (nodes/draft.py)
class Question(BaseModel):
    ref: int | None = Field(default=None, description=(
        "의뢰의 질문을 다듬은 것이면 그 질문의 번호 (0부터). 에이전트가 새로 제안한 질문이면 null."))
    text: str
    reason: str = Field(default="", description="에이전트 제안일 때 그 이유")


class Draft(BaseModel):
    sections: list[Section]
    questions: list[Question]


# ── 6. 검증 (의미 판정) ───────────────────────────────────────────────
# - 문장 하나의 의미 판정
# - 필드 순서: 대조 메모(check) → 다른 부분(mismatch) → 판정(has_mismatch) (판정에 앞서 이유)
# - 판정은 has_mismatch 로만 결정 (nodes/verify.py 의 judge_meaning)
class Judgement(BaseModel):
    sid: str
    check: str = Field(default="", description="문장의 내용을 근거와 하나씩 대조한 메모")
    mismatch: str = Field(default="", description=(
        "문장에서 근거와 다른 부분. '문장의 X ↔ 근거의 Y' 처럼 문장 쪽 낱말과 근거 쪽 낱말을 짝지어 적는다. "
        "다른 부분이 없으면 빈 문자열."))
    has_mismatch: bool = Field(description="mismatch 에 적은 것이 근거와 실제로 다른 내용이면 true, 아니면 false")


class Judgements(BaseModel):
    results: list[Judgement]


# ── 7. 재생성 ─────────────────────────────────────────────────────────
# - 문장 하나의 수정 지시. 출처(source) 변경 불가 (원래 문장의 값을 코드가 유지)
class Fix(BaseModel):
    sid: str = Field(description="고칠 문장 ID")
    action: Literal["replace", "delete"] = Field(description="replace: 고쳐 쓰기 / delete: 지우기")
    text: str = ""
    evidence_ids: list[str] = Field(default_factory=list)


class Revision(BaseModel):
    fixes: list[Fix]
