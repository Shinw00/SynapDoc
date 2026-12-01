"""그래프 노드 사이에서 오가는 데이터 형식.

- ConsultInput: 의뢰의 입력값
- State: 그래프 전체 상태. 노드는 바꾼 칸만 반환, 반환한 칸은 기존 값을 덮어씀 (합치는 규칙 없음)
"""
from typing import Any, TypedDict


class ConsultInput(TypedDict, total=False):
    """의뢰의가 화면에서 입력하는 값."""
    subject_id: int
    requesting_dept: str      # 의뢰과 (예: 외과)
    requester: str            # 의뢰의 (예: 박도윤)
    urgency: str              # 일반 | 긴급 | 응급
    request_text: str         # 자유 텍스트 의뢰 내용
    recipient: str            # 받는 교수 (빈 값 가능)
    as_of: str                # 기준 시점 'YYYY-MM-DD HH:MM:SS'


class State(TypedDict, total=False):
    """그래프 전체 상태. 단계별 칸 묶음."""
    request: ConsultInput
    thread_id: str

    # 1. 요청 해석
    hadm_id: int | None
    is_reconsult: bool
    prior_consults: list[dict]
    parsed: dict                      # {"facts": [...], "questions": [...]}

    # 2~3. 체크리스트, 수집 근거, 카드
    checklist: list[dict]             # {key, item, required, tool, status, evidence_ids, ...}
    evidence: dict[str, dict]         # 근거 ID → {id, table, kind, time, text, dates}
    tool_log: list[dict]              # 도구 호출 기록 {tool, args, ids}
    cards: dict                       # 카드 4장 데이터 (support/cards.py, DB 값 그대로)

    # 4. 의뢰의 진술과 기록의 교차 확인
    crosscheck: list[dict]            # {fact, verdict, evidence_ids, note}

    # 5~7. 초안, 검증, 재생성
    draft: dict                       # {"sections": [...], "questions": [...]}
    verification: list[dict]          # {sid, verdict, reason}
    summary_issues: list[str]         # 핵심 요약 점검 결과 (문장 수 초과)
    retry_count: int                  # 재생성 횟수

    # 8~9. 승인, 발송
    approval: dict                    # 의뢰의 결정 (승인 여부, 수정, 질문, 메모, 승인 시각 approved_at)
    draft_ai: dict                    # 의뢰의 수정 전 AI 원안 (8단계에서 깊은 복사)
    document: dict                    # {"text": ..., "html": ...}
    mail: dict                        # {to, subject, body, result}
    consult_id: int | None            # 협진 이력 ID
    status: str                       # running | approved | cancelled | sent | mail_failed
    extra: dict[str, Any]             # 현재 사용처 없음
