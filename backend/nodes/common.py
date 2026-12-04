"""여러 노드의 공용 함수

- LLM 에 넘길 글: 근거 목록, 체크리스트, 의뢰 내용
- 초안 구조: 문장 목록, 섹션 목록
- 이름 대조: 근거에 영문 이름이 낱말 단위로 적혀 있는지 확인 (6 검증, 7 재생성)
- 승인 화면 데이터, 협진 이력 행의 공통 칸
"""
import re

import config


def catalog(evidence: dict[str, dict]) -> str:
    """근거 목록 → LLM 에 보여 줄 글.

    - 한 줄에 근거 하나: '[근거 ID] 내용'
    - 근거 없음 → '(수집된 근거 없음)'
    """
    if not evidence:
        return "(수집된 근거 없음)"
    return "\n".join(f"[{e['id']}] {e['text']}" for e in evidence.values())


def checklist_text(checklist: list[dict]) -> str:
    """체크리스트 → LLM 에 보여 줄 글.

    - 한 줄에 항목 하나: '- [확보/기록 없음/미탐색] 항목 (필수·선택; 도구, 검사, 검색어)'
    """
    label = {"pending": "미탐색", "found": "확보", "none": "기록 없음"}
    lines = []
    for c in checklist:
        hint = f"도구 {c['tool']}"
        if c.get("labs"):
            hint += f", 검사 {c['labs']}, 범위 {c.get('scope', 'current')}"
        if c.get("keyword"):
            hint += f", 검색어 {c['keyword']}"
        need = "필수" if c["required"] else "선택"
        lines.append(f"- [{label[c['status']]}] {c['item']} ({need}; {hint})")
    return "\n".join(lines)


def request_text(state: dict) -> str:
    """의뢰 기본 정보와 의뢰 내용 → 한 덩어리 글.

    - 의뢰과, 의뢰의, 수신과, 응급도, 기준 시점, 신규·재협진 구분
    - 의뢰의 입력 (request_body)
    """
    r = state["request"]
    kind = "재협진" if state.get("is_reconsult") else "신규 협진"
    return (f"의뢰과: {r.get('requesting_dept')} / 의뢰의: {r.get('requester')} / 수신과: {config.TARGET_DEPT}\n"
            f"응급도: {r.get('urgency')} / 기준 시점: {r['as_of']} / 구분: {kind}\n"
            f"의뢰의 입력:\n{request_body(r)}")


def request_body(r: dict) -> str:
    """의뢰의가 쓴 내용.

    - 주진단(diagnosis)이 있으면 맨 앞에 '주진단: …' 줄 추가
    """
    dx = (r.get("diagnosis") or "").strip()
    return f"주진단: {dx}\n{r.get('request_text')}" if dx else r.get("request_text") or ""


def all_sentences(draft: dict) -> list[dict]:
    """초안의 모든 섹션 문장 → 한 목록.

    - 섹션 순서, 섹션 안의 문장 순서 유지
    """
    return [s for sec in draft.get("sections", []) for s in sec["sentences"]]


def section_titles(is_reconsult: bool) -> list[tuple[str, str]]:
    """초안에 쓸 수 있는 섹션 (key, 제목) 목록.

    - 기본: config.SECTIONS
    - 재협진이면 맨 앞에 '이전 협진 요약' 섹션
    """
    return ([config.PRIOR_SECTION] if is_reconsult else []) + config.SECTIONS


# ── 이름 대조 ─────────────────────────────────────────────────────────

def word_in(word: str, text: str) -> bool:
    """영문 낱말(word)이 글(text)에 낱말 단위로 있는지 여부.

    - 같은 낱말, 단수·복수 차이(culture / cultures): 일치
    - 문장 쪽 줄임말 (문장 'Vanco', 근거 'vancomycin'): 일치
    - 근거 쪽 슬래시 뒤 줄임말 (문장 'tazobactam', 근거 'PIPERACILLIN/TAZO'): 일치
    - 앞 글자만 같은 다른 낱말 (문장 'ceftriaxone', 근거 'ceftazidime'): 불일치
    """
    w = word.lower()
    low = text.lower()
    for t in re.findall(r"[a-z]+", low):
        if t == w or t in (w + "s", w + "es") or w in (t + "s", t + "es"):
            return True
        if len(w) >= 4 and t.startswith(w):
            return True
    slash_parts = re.findall(r"/\s*([a-z]{4,})", low)
    return any(w.startswith(p) for p in slash_parts)


def mentions(term: str, text: str) -> bool:
    """이름(term)이 근거 글(text)에 적혀 있는지 여부. 검증과 재생성의 공통 기준 (목록 없음).

    - 영문 이름: word_in 기준 (낱말 단위)
    - 한글: 글자 포함이면 일치
    - 한글 이름 ↔ 영문 표기의 대응은 코드가 판단하지 않음 (6 검증의 LLM 의미 대조 담당)
    """
    if term.isascii():
        return word_in(term, text)
    return term in text


# ── 승인 화면 ─────────────────────────────────────────────────────────

def consult_base(state: dict) -> dict:
    """협진 이력 한 행의 공통 칸 (8 승인의 취소 건, 9 발송의 승인 건이 같이 씀).

    - thread_id, 환자·입원, 의뢰과·의뢰의·수신과·수신 교수·응급도, 기준 시점, 의뢰 내용, 주진단
    - prior_consult_id: 재협진이면 1단계 prior_consults 의 마지막 건
    """
    r = state["request"]
    prior = state.get("prior_consults") or []
    return {"thread_id": state.get("thread_id"), "prior_consult_id": prior[-1]["consult_id"] if prior else None,
            "subject_id": int(r["subject_id"]), "hadm_id": state.get("hadm_id"),
            "requesting_dept": r.get("requesting_dept"), "requester": r.get("requester"),
            "target_dept": config.TARGET_DEPT, "recipient": r.get("recipient"), "urgency": r.get("urgency"),
            "as_of": r["as_of"], "request_text": r.get("request_text"), "diagnosis": r.get("diagnosis")}


def build_review(state: dict) -> dict:
    """승인 화면 데이터. 8단계 interrupt 와 API 조회가 같은 형식 사용.

    - 섹션별 문장 + 문장마다 검증 판정(verdict)과 이유(reason)
    - 카드, 질문, 교차 확인 결과, 체크리스트, 경고(불일치·근거 없음)
    - 근거 원문: 문장이나 교차 확인이 실제로 인용한 것만
    - 재생성 횟수, 재생성 뒤에도 남은 핵심 요약 문제
    """
    ver = {v["sid"]: v for v in state.get("verification", [])}
    sections = []
    for sec in state.get("draft", {}).get("sections", []):
        sections.append({"key": sec["key"], "title": sec["title"], "sentences": [
            {**s, "verdict": ver.get(s["sid"], {}).get("verdict"),
             "reason": ver.get(s["sid"], {}).get("reason", "")} for s in sec["sentences"]]})
    used = {i for s in all_sentences(state.get("draft", {})) for i in s.get("evidence_ids", [])}
    used |= {i for c in state.get("crosscheck", []) for i in c.get("evidence_ids", [])}
    evidence = state.get("evidence", {})
    return {
        "request": state.get("request"),
        "is_reconsult": state.get("is_reconsult", False),
        "sections": sections,
        "cards": state.get("cards"),
        "questions": state.get("draft", {}).get("questions", []),
        "crosscheck": state.get("crosscheck", []),
        "checklist": [{k: c.get(k) for k in ("key", "item", "required", "status", "evidence_ids")}
                      for c in state.get("checklist", [])],
        "warnings": [v for v in state.get("verification", []) if v["verdict"] in ("불일치", "근거 없음")],
        "evidence": {i: evidence[i] for i in used if i in evidence},
        "retry_count": state.get("retry_count", 0),
        "summary_issues": state.get("summary_issues", []),
    }
