"""5. 초안 생성: 수집한 근거만으로 의뢰서 문장 작성, 문장마다 근거 ID 부착

- LLM 담당: 섹션 문장 (핵심 요약, 병력, 경과, 영상·시술, 재협진이면 이전 협진 요약), 질문 문체 다듬기, 제안 질문
- 코드 담당: 섹션 순서, 문장 ID, 질문의 출처 (의뢰의 질문은 1단계 parsed.questions 그대로)
"""
import llm
import prompts
from logger import log
from nodes.common import catalog, checklist_text, request_text, section_titles
from schemas import Draft

STEP = "5 초안"


def draft(state: dict) -> dict:
    """5단계 노드

    - LLM 입력: 의뢰 내용, 번호 붙인 의뢰의 질문, 쓸 수 있는 섹션, 체크리스트 상태, 교차 확인 결과, 근거 목록
    - 재협진: 이전 협진 요약 섹션, '새로 생긴 변화만 요약' 지시 추가
    - 반환: {"draft": {"sections": [...], "questions": [...]}}
    """
    titles = dict(section_titles(state.get("is_reconsult", False)))
    asked = state["parsed"]["questions"]
    cross = "\n".join(f"- [{c['verdict']}] {c['fact']} {c['note']}" for c in state.get("crosscheck", [])) or "(없음)"
    user = (f"{request_text(state)}\n\n의뢰의의 질문 (번호: 질문):\n"
            + ("\n".join(f"- {i}: {q}" for i, q in enumerate(asked)) or "(없음)")
            + f"\n\n쓸 수 있는 섹션 (key: 제목):\n" + "\n".join(f"- {k}: {v}" for k, v in titles.items())
            + f"\n\n체크리스트 상태:\n{checklist_text(state['checklist'])}"
            + f"\n\n의뢰의 진술의 교차 확인 결과:\n{cross}"
            + f"\n\n수집된 근거:\n{catalog(state['evidence'])}")
    if state.get("is_reconsult"):
        user += ("\n\n재협진입니다. prior 섹션에 이전 의뢰와 회신을 2~3문장으로 요약하고 "
                 "(근거: consult:, reply: ID), 그 이후 새로 생긴 경과를 이어서 씁니다."
                 "\n핵심 요약(reason)에는 이전 협진 내용을 다시 쓰지 않습니다. prior 섹션 바로 아래에 보이기 때문입니다. "
                 "핵심 요약은 이전 협진 이후 새로 생긴 변화(새 배양 결과와 내성, 악화, 현재 항생제의 문제)만 씁니다.")
    res = llm.structured(Draft, prompts.DRAFT, user)

    sections, n = build_sections(res.sections, titles)
    questions = build_questions(res.questions, asked)
    log(STEP, f"섹션 {len(sections)}개, 문장 {n}개, 질문 {len(questions)}개 "
              f"(제안 {sum(q['origin'] == 'agent' for q in questions)}개)")
    return {"draft": {"sections": sections, "questions": questions}}


def build_sections(raw: list, titles: dict[str, str]) -> tuple[list[dict], int]:
    """LLM 이 준 섹션을 정해진 순서로 정리.

    - 같은 key 가 여러 번이면 한 섹션으로 병합
    - 정해진 key(titles) 밖의 섹션은 제외, 로그 기록
    - 문장 ID: s1, s2 … 순번. 문장 없는 섹션 제외
    - 반환: (섹션 목록, 문장 수)
    """
    by_key: dict[str, list] = {}
    for sec in raw:
        if sec.key in titles:
            by_key.setdefault(sec.key, []).extend(sec.sentences)
        else:
            log(STEP, f"정해지지 않은 섹션 '{sec.key}' 의 문장 {len(sec.sentences)}개 제외")
    sections, n = [], 0
    for key in titles:
        sentences = []
        for s in by_key.get(key, []):
            n += 1
            sentences.append({"sid": f"s{n}", "text": s.text.strip(), "evidence_ids": list(s.evidence_ids),
                              "source": s.source})
        if sentences:
            sections.append({"key": key, "title": titles[key], "sentences": sentences})
    return sections, n


def build_questions(raw: list, asked: list[str]) -> list[dict]:
    """질문 목록 생성. 출처는 코드가 결정.

    - 의뢰의 질문: 1단계 parsed.questions 의 모든 질문, 순서 유지
      - LLM 이 ref 로 가리켜 다듬은 문장이 있으면 그 문장, 없으면 원래 문장
      - origin="requester", 승인 상태(approved=True), 원래 문장은 original 에 보관
    - 제안 질문: ref 가 비었거나, 없는 번호이거나, 이미 다른 질문이 쓴 번호인 것
      - origin="agent", 의뢰의 승인 대기(approved=None)
    """
    polished: dict[int, str] = {}
    proposals = []
    for q in raw:
        text = q.text.strip()
        if not text:
            continue
        if q.ref is not None and 0 <= q.ref < len(asked) and q.ref not in polished:
            polished[q.ref] = text
        else:
            proposals.append(q)
    questions = [{"text": polished.get(i, a), "origin": "requester", "reason": "", "approved": True, "original": a}
                 for i, a in enumerate(asked)]
    questions += [{"text": q.text.strip(), "origin": "agent", "reason": q.reason, "approved": None}
                  for q in proposals]
    return questions
