"""3단계(수집) 에이전트의 EMR 조회 도구.

- 조회 쿼리: support/db.py. 이 파일은 그 함수를 도구로 감싸는 역할
- 환자 ID, 기준 시점: 도구 생성 시 Scope 로 고정 (LLM 변경 불가)
- @tool 함수의 docstring: LLM 에 보내는 도구 설명 (지시문의 일부)
"""
from dataclasses import dataclass, field
from typing import Literal

from langchain_core.tools import tool

from support import db


@dataclass
class Scope:
    """이번 의뢰의 조회 허용 범위 (환자, 기준 시점)."""
    subject_id: int
    as_of: str


@dataclass
class EvidenceStore:
    """수집 중 모인 근거(evidence)와 도구 호출 기록(calls)."""
    evidence: dict[str, dict] = field(default_factory=dict)
    calls: list[dict] = field(default_factory=list)

    def add(self, tool_name: str, args: dict, rows: list[dict]) -> str:
        """조회 결과 저장, 호출 기록 추가.

        - 반환: 에이전트에게 보여 줄 결과 글 ('[근거 ID] 내용' 줄). 결과 없으면 '기록 없음' 안내
        """
        for ev in rows:
            self.evidence[ev["id"]] = ev
        self.calls.append({"tool": tool_name, "args": args, "ids": [ev["id"] for ev in rows]})
        if not rows:
            return "기록 없음 (기준 시점 이전에 해당하는 기록이 없습니다)."
        return "\n".join(f"[{ev['id']}] {ev['text']}" for ev in rows)


def run_tool(name: str, args: dict, scope: Scope, store: EvidenceStore) -> str:
    """도구 이름으로 조회 실행.

    - 에이전트 호출과 코드의 보충 조회(3 수집)가 같은 경로 사용
    - 결과는 store 에 저장, 반환은 결과 글
    - 모르는 도구 이름 → ValueError
    """
    s, t = scope.subject_id, scope.as_of
    if name == "get_microbiology":
        rows = db.microbiology(s, t, args.get("days", 14))
    elif name == "get_prescriptions":
        rows = db.prescriptions(s, t, args.get("days", 14))
    elif name == "get_administrations":
        rows = db.administrations(s, t, args.get("days", 14), args.get("medication"))
    elif name == "get_labs":
        rows = db.labs(s, t, args.get("names") or [], args.get("days", 7), args.get("scope", "current"))
    elif name == "get_radiology":
        rows = db.radiology(s, t, args.get("days", 14))
    elif name == "get_past_records":
        rows = db.past_records(s, t)
    elif name == "get_admission_info":
        rows = db.admission_info(s, t)
    elif name == "get_vitals":
        rows = db.vitals(s, t, args.get("days", 3))
    elif name == "get_procedures":
        rows = db.procedures(s, t)
    elif name == "get_progress_notes":
        rows = db.progress_notes(s, t)
    else:
        raise ValueError(f"알 수 없는 도구: {name}")
    return store.add(name, args, rows)


def make_tools(scope: Scope, store: EvidenceStore) -> list:
    """에이전트용 도구 11개 생성 (scope, store 고정).

    - 아래 @tool 함수의 docstring 은 LLM 에 보내는 도구 설명
    """
    @tool
    def get_microbiology(days: int = 14) -> str:
        """배양 결과와 항생제 감수성을 조회한다. 기준 시점까지 보고된 결과만 나온다 (중간 보고, 최종 보고, 무성장 포함)."""
        return run_tool("get_microbiology", {"days": days}, scope, store)

    @tool
    def get_prescriptions(days: int = 14) -> str:
        """현재 입원의 처방 내역(약물, 용량, 경로, 횟수, 시작·종료)을 조회한다."""
        return run_tool("get_prescriptions", {"days": days}, scope, store)

    @tool
    def get_administrations(days: int = 14, medication: str | None = None) -> str:
        """실제 투여 기록을 조회한다. 처방대로 투여됐는지, 마지막 투여가 언제인지 확인할 때 쓴다. medication 은 약물 영문명의 일부.
        병동 투약 기록('병동 투약 기록:' 으로 시작, 처방 하나에 한 줄로 결과별 횟수와 모든 투여 시각)과 중환자실 주입 기록('중환자실 주입 기록:' 으로 시작)이 함께 나온다.
        두 기록은 서로 연결되어 있지 않아 같은 투여가 양쪽에 있을 수 있다.
        중환자실 주입 기록은 용량을 바꿀 때마다 줄이 생기므로 줄 수가 투여 횟수가 아니다."""
        return run_tool("get_administrations", {"days": days, "medication": medication}, scope, store)

    @tool
    def get_labs(names: list[str], days: int = 7,
                 admission_scope: Literal["current", "past", "all"] = "current") -> str:
        """검사 수치를 조회한다. names 는 검사 영문 이름이나 검체 종류의 일부 (예: ["Creatinine"], ["White Blood Cells", "C-Reactive Protein", "Lactate"], ["Joint Fluid"]).
        admission_scope: current=현재 입원(최근 days 일), past=과거 입원 전체(기저치 확인용), all=전부."""
        return run_tool("get_labs", {"names": names, "days": days, "scope": admission_scope}, scope, store)

    @tool
    def list_lab_items() -> str:
        """조회할 수 있는 검사 이름 목록을 검체 종류별로 본다. 검사 이름을 모를 때 먼저 쓴다."""
        return "\n".join(db.lab_items())

    @tool
    def get_radiology(days: int = 14) -> str:
        """영상 판독문 원문을 조회한다."""
        return run_tool("get_radiology", {"days": days}, scope, store)

    @tool
    def get_past_records() -> str:
        """과거 입원의 퇴원요약지와 진단을 조회한다. 약물 알레르기, 기저질환, 과거력의 출처다."""
        return run_tool("get_past_records", {}, scope, store)

    @tool
    def get_admission_info() -> str:
        """현재 입원 정보(입원일, 진료과, 나이, 성별, 체중)를 조회한다."""
        return run_tool("get_admission_info", {}, scope, store)

    @tool
    def get_vitals(days: int = 3) -> str:
        """활력징후(체온, 혈압, 맥박, 호흡수, 산소포화도)를 조회한다."""
        return run_tool("get_vitals", {"days": days}, scope, store)

    @tool
    def get_procedures() -> str:
        """시행한 수술과 시술(날짜, 이름)을 조회한다. 현재 입원과 과거 입원을 모두 보여 준다."""
        return run_tool("get_procedures", {}, scope, store)

    @tool
    def get_progress_notes() -> str:
        """현재 입원의 입원기록과 경과기록 원문을 조회한다. 입원 진단, 임상 경과, 카테터 제거 같은 처치 내용의 출처다."""
        return run_tool("get_progress_notes", {}, scope, store)

    return [get_microbiology, get_prescriptions, get_administrations, get_labs, list_lab_items,
            get_radiology, get_past_records, get_admission_info, get_vitals, get_procedures,
            get_progress_notes]
