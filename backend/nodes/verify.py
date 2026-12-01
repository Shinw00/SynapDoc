"""6. 검증: 초안 문장과 근거 원문의 대조

- 코드 검사 (LLM 없음)
  - ① 근거 ID 존재, 기준 시점 이전 기록 여부 (원본 재조회)
  - ② 문장의 수치가 인용 근거의 값에 있는지 (근거의 날짜·시각·참고범위·ID 숫자는 값에서 제외)
  - ③ 문장의 날짜·시각, 날짜+시각 짝이 인용 근거에 있는지
  - ④ '날짜 + 수치' 짝이 한 근거 안에 함께 있는지
  - ⑤ 문장의 영문 이름(4글자 이상)이 인용 근거에 낱말 단위로 있는지, 복합제 이름 일부만 쓰지 않았는지 (목록 없음)
  - 표기 오류 (한자, 깨진 낱말, 내부 테이블 이름)
- LLM 검사
  - ⑥ 코드 검사를 통과한 문장의 의미 대조 (has_mismatch 로 판정)
    한글 이름·짧은 약어(WBC, CRP 등)와 근거 영문 표기의 대응도 이 단계 담당
- 핵심 요약 길이 점검
"""
import re

import config
import llm
import prompts
from logger import log
from nodes.common import all_sentences, mentions, request_body
from schemas import Judgements
from support import db

STEP = "6 검증"

NUM = r"\d+(?:,\d{3})*(?:\.\d+)?"
RE_DATE_FULL = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})")
RE_DATE_KR = re.compile(r"(\d{1,2})월\s*(\d{1,2})일")
RE_DATE_MD = re.compile(r"(?<![\d./])(\d{1,2})/(\d{1,2})(?![\d./])")
RE_YEAR = re.compile(r"\d{4}\s*년")
RE_TIME = re.compile(r"(?<!\d)(\d{1,2}):(\d{2})(?::\d{2})?(?!\d)")
# 한국어 시각 ('오전 10시', '새벽 3시 30분', '10시'). 기간('3시간'), 위치('1시 방향')는 제외
RE_TIME_KR = re.compile(r"(오전|오후|새벽|아침|저녁|밤)?\s*(?<!\d)(\d{1,2})시(?:\s*(\d{1,2})분)?(?!간)(?!\s*방향)")
PM_WORDS = ("오후", "저녁", "밤")
MIDNIGHT_WORDS = ("오전", "새벽", "저녁", "밤")      # 이 표시가 붙은 '12시' = 자정 (00:00)
RE_NUM_SENT = re.compile(rf"(?<![A-Za-z\d.]){NUM}")
RE_NUM_ANY = re.compile(NUM)
RE_PAIR_TAIL = re.compile(rf"\s*(?:[A-Za-z가-힣·\-]{{1,12}}\s+)?({NUM})(?![\d/:])")
RE_WORD = re.compile(r"[A-Za-z]{4,}")
# 근거 글 중 값이 아닌 숫자: 참고범위, 환자·입원·검체 ID (support/db.py 의 근거 글 형식)
# ID 는 5자리 이상만 제거 ('입원 12일째', '환자 15세' 의 숫자는 값으로 유지)
RE_NOT_VALUE = re.compile(r"참고범위\s*\S*~\S*|(?:입원|환자|검체) \d{5,}")
# 10 미만 정수의 검사 조건: 뒤에 단위, 또는 앞에 검사·약 이름
RE_UNIT = re.compile(r"\s*(?:mg/dL|mg/L|mg|mcg/kg/min|mcg|μg|ug|mmol/L|mmol|mmHg|mEq|mL|ml|mm|g|L|IU|U|units?|"
                     r"K/uL|#/uL|cm|%|°C|℃)(?![A-Za-z])")
# 숫자 바로 앞의 이름: 영문 3글자 이상(조사 허용: 'WBC는'), 'Cr', 한글 2글자 이상('젖산', '맥박은')
RE_NAME_BEFORE = re.compile(r"((?:[A-Za-z]{3,}|Cr)[가-힣]{0,2}|[가-힣]{2,})\s*[:=]?\s*$")
# 숫자 뒤에 붙으면 횟수·기간·종류·병기인 한국어 단위 ('2세트', '4회', '6일간', '항생제 2종', '병기 3기')
RE_COUNTER = re.compile(r"\s*(?:세트|쌍|회|개|건|번|병|명|차|일|주|개월|시간|분|종|가지|단계|군데|곳|부위|기)")
# 복합제 이름 (예: 'ampicillin-sulbactam', 'piperacillin/tazo')
RE_COMPOUND = re.compile(r"[a-z]{3,}(?:\s*[-/]\s*[a-z]{3,})+")
# 깨진 표기: 한글 바로 뒤에 붙은 영문 ('엘ective'), 한자·가나, 깨진 문자(�)
RE_BROKEN = re.compile(r"[\uac00-\ud7a3][A-Za-z]+|[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+|\ufffd")
# 의뢰서에 새어 나온 근거 ID·테이블 이름 (테이블 이름은 소문자만 → 대소문자 구분)
RE_INTERNAL = re.compile(r"\b(?:rx|pn|emar|ie|lab|micro|rad|chart|adm|dx|ds|alg|proc|consult|reply):[\w-]+"
                         r"|(?<![A-Za-z])(?:emar|inputevents|chartevents|labevents|prescriptions|microbiologyevents|"
                         r"procedures_icd|diagnoses_icd|hadm_id|subject_id|itemid)(?![A-Za-z])")

SUMMARY_MAX = 3          # 핵심 요약 최대 문장 수
JUDGE_BATCH = 15         # 의미 판정 한 번에 보내는 문장 수
MAX_AUTO_CITE = 3        # 인용 보완으로 더할 수 있는 근거 수
_EMPTY_NOTE = re.compile(r"^\s*(없음|없습니다|해당\s*없음|none|n/?a|-|—)?\s*[.。]?\s*$", re.I)


# ── 날짜·시각·수치 뽑기 ───────────────────────────────────────────────

def _num(token: str) -> float:
    """수치 글자 → 숫자 ('1,200' → 1200.0)."""
    return float(token.replace(",", ""))


def _fmt(n: float) -> str:
    """문제 글에 쓰는 수치 표기. 정수는 그대로 ('90100001'), 소수는 짧게 ('1.5').

    - 인용 보완(complete_citations)이 이 글을 다시 숫자로 읽음 → 반올림·지수 표기 사용 안 함
    """
    return str(int(n)) if n.is_integer() else repr(n)


def _valid_md(m: int, d: int) -> bool:
    """월/일로 읽을 수 있는 숫자 쌍인지 여부 (85/50 같은 혈압은 제외)."""
    return 1 <= m <= 12 and 1 <= d <= 31


def _hhmm(h: str, m: str) -> str:
    """시각 → 'HH:MM' ('4:00' → '04:00')."""
    return f"{int(h):02d}:{m}"


def sentence_dates(text: str) -> list[tuple[int, int, int]]:
    """문장에 나온 날짜.

    - 형식: 2181-05-14, 5월 14일, 5/14
    - 반환: (월, 일, 문장 안에서 날짜가 끝나는 위치) 목록
    """
    out = []
    for m in RE_DATE_FULL.finditer(text):
        out.append((int(m.group(2)), int(m.group(3)), m.end()))
    for rx in (RE_DATE_KR, RE_DATE_MD):
        for m in rx.finditer(text):
            if _valid_md(int(m.group(1)), int(m.group(2))):
                out.append((int(m.group(1)), int(m.group(2)), m.end()))
    return out


def _kr_candidates(mark: str | None, hour: str, minute: str | None) -> set[str]:
    """한국어 시각 하나가 가리킬 수 있는 'HH:MM' 집합.

    - 오후·저녁·밤: 12 더함 ('오후 2시' → 14:00)
    - 오전·새벽·아침: 그대로
    - 표시 없음: 두 경우 모두 ('10시' → 10:00, 22:00)
    - 12시: 오전·새벽·저녁·밤이면 자정(00:00), 오후·아침이면 정오(12:00), 표시 없으면 둘 다
    """
    h, mm = int(hour), f"{int(minute or 0):02d}"
    if h == 12:
        hours = {0} if mark in MIDNIGHT_WORDS else ({12} if mark else {0, 12})
    elif mark in PM_WORDS:
        hours = {h + 12 if h < 12 else h}
    elif mark:
        hours = {h}
    else:
        hours = {h, h + 12} if h < 12 else {h}
    return {f"{x:02d}:{mm}" for x in hours if x < 24}


def time_tokens(text: str) -> list[tuple[int, int, set[str]]]:
    """문장에 나온 시각.

    - 형식: '10:00', '4:00', '오전 10시', '새벽 3시 30분', '10시'
    - 반환: (시작 위치, 끝 위치, 가리킬 수 있는 'HH:MM' 집합) 목록
    """
    out = [(m.start(), m.end(), {_hhmm(m.group(1), m.group(2))}) for m in RE_TIME.finditer(text)]
    for m in RE_TIME_KR.finditer(text):
        start = m.start(1) if m.group(1) else m.start(2)
        out.append((start, m.end(), _kr_candidates(m.group(1), m.group(2), m.group(3))))
    return sorted(out)


def sentence_times(text: str) -> list[set[str]]:
    """문장에 나온 시각마다 가리킬 수 있는 'HH:MM' 집합의 목록."""
    return [c for _, _, c in time_tokens(text)]


def sentence_date_times(text: str) -> list[tuple[int, int, set[str], str]]:
    """문장에서 날짜 바로 뒤에 시각이 붙은 짝.

    - 예: '5/21 10:00' → (5, 21, {'10:00'}, '10:00'), '5/21 오전 4시' → (5, 21, {'04:00'}, '오전 4시')
    - 반환: (월, 일, 시각 후보, 문장에 쓰인 시각 글) 목록
    """
    tokens = time_tokens(text)
    out = []
    for m, d, end in sentence_dates(text):
        pos = end
        while pos < len(text) and text[pos] == " ":
            pos += 1
        for start, stop, cands in tokens:
            if start == pos:
                out.append((m, d, cands, text[start:stop]))
    return out


def strip_dates(text: str) -> str:
    """날짜, 연도, 시각(한국어 시각 포함)을 지운 글 (수치 검사용)."""
    text = RE_DATE_FULL.sub(" ", text)
    text = RE_DATE_KR.sub(" ", text)
    text = RE_YEAR.sub(" ", text)
    text = RE_DATE_MD.sub(lambda m: " " if _valid_md(int(m.group(1)), int(m.group(2))) else m.group(0), text)
    text = RE_TIME_KR.sub(" ", text)
    return RE_TIME.sub(" ", text)


def checked_numbers(text: str) -> list[float]:
    """문장에서 검사할 수치 목록.

    - 소수, 10 이상인 수: 모두
    - 10 미만 정수: 뒤에 단위가 붙거나 ('2 g', '8 mmol/L') 앞에 이름이 있을 때만 ('Lactate 8', '젖산 8', 'WBC는 9')
    - 횟수·간격('하루 4회', 'cultures 2세트', 'q8h')은 제외
    - 날짜, 연도, 시각은 미리 제거
    """
    stripped = strip_dates(text)
    out = []
    for m in RE_NUM_SENT.finditer(stripped):
        tok = m.group(0)
        n = _num(tok)
        if "." in tok or n >= 10:
            out.append(n)
            continue
        if RE_UNIT.match(stripped, m.end()):
            out.append(n)
            continue
        before = RE_NAME_BEFORE.search(stripped[max(0, m.start() - 30):m.start()])
        name = re.sub(r"[가-힣]+$", "", before.group(1)).lower() if before else ""
        if before and name not in config.IGNORE_WORDS and not RE_COUNTER.match(stripped, m.end()):
            out.append(n)
    return out


def evidence_numbers(ev: dict) -> set[float]:
    """근거에 적힌 값의 집합.

    - 근거 글의 숫자에서 날짜, 연도, 시각, 참고범위, 환자·입원·검체 ID 제외
    - dates 칸(기록 시각)의 숫자는 제외
    """
    return {_num(t) for t in RE_NUM_ANY.findall(strip_dates(RE_NOT_VALUE.sub(" ", ev["text"])))}


def evidence_dates(ev: dict) -> set[tuple[int, int]]:
    """근거에 들어 있는 날짜 (월, 일) 집합.

    - dates 칸의 'YYYY-MM-DD'
    - 근거 글의 날짜: 'YYYY-MM-DD', '3/29', '3월 29일' (문장 쪽과 같은 판별. '85/50' 같은 값은 제외)
    """
    found = {(int(m.group(2)), int(m.group(3))) for m in RE_DATE_FULL.finditer(" ".join(ev.get("dates", [])))}
    return found | {(m, d) for m, d, _ in sentence_dates(ev["text"])}


def evidence_times(ev: dict) -> set[str]:
    """근거에 들어 있는 확정 시각 ('HH:MM') 집합.

    - dates 칸의 시각
    - 근거 글의 'HH:MM', 오전·오후 표시가 있는 한국어 시각 ('새벽 4시' → 04:00)
    - 표시 없는 '10시' 는 제외 (evidence_vague_times)
    """
    found = {_hhmm(h, m) for h, m in RE_TIME.findall(" ".join(ev.get("dates", [])))}
    return found.union(*(c for c in sentence_times(ev["text"]) if len(c) == 1))


def evidence_vague_times(ev: dict) -> list[set[str]]:
    """근거 글의 미확정 시각 (오전·오후 표시 없는 '10시' → {10:00, 22:00}) 목록."""
    return [c for c in sentence_times(ev["text"]) if len(c) > 1]


def time_supported(cands: set[str], evs: list[dict]) -> bool:
    """문장 시각(후보 집합)이 근거로 뒷받침되는지 여부.

    - 근거의 확정 시각 중 하나와 일치하면 인정
    - 근거의 미확정 시각은 문장도 같은 미확정 표기일 때만 인정 (근거 '10시' ↔ 문장 '10시')
    - 문장이 근거보다 구체적이면 불인정 (근거 '10시' ↔ 문장 '22:00', '오전 10시')
    """
    return any(cands & evidence_times(e) or any(cands == v for v in evidence_vague_times(e)) for e in evs)


# ── 이름 검사 ─────────────────────────────────────────────────────────

def partial_compound(word: str, sentence: str, cited: list[dict]) -> str | None:
    """복합 약 이름의 일부만 썼는지 여부 (목록 없음).

    - 대상: 인용 근거의 약 이름(names: 처방·투여·감수성 결과의 DB 값)에 복합 이름(예: 'Ampicillin-Sulbactam',
      'Ipratropium-Albuterol')만 있고, 문장은 그 일부('Ampicillin')만 쓴 경우
    - 근거에 같은 낱말이 단독 약 이름이나 단독 낱말로도 있으면 (감수성 결과의 'AMPICILLIN') 문제 아님
    - 문장에 나머지 성분도 함께 쓰였으면 문제 아님
    - 반환: 문제가 된 복합 이름, 없으면 None
    """
    w = word.lower()
    names = [n.lower() for e in cited for n in e.get("names", [])]
    body = " ".join(e["text"] for e in cited).lower()
    if w in names or re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z])", RE_COMPOUND.sub(" ", body)):
        return None
    for c in (c for n in names for c in RE_COMPOUND.findall(n)):
        parts = re.split(r"\s*[-/]\s*", c)
        if not any(p == w or p.startswith(w) for p in parts):
            continue
        others = [p for p in parts if not (p == w or p.startswith(w))]
        if not all(word_like(p, sentence) for p in others):
            return c
    return None


def word_like(part: str, sentence: str) -> bool:
    """복합제 성분(part)이 문장에 쓰였는지 여부. 성분이 줄임말이면 그 줄임말로 시작하는 문장 낱말도 인정."""
    return any(t == part or t.startswith(part) or (len(t) >= 4 and part.startswith(t))
               for t in re.findall(r"[a-z]+", sentence.lower()))


# ── 문장 검사 ─────────────────────────────────────────────────────────

def check_sentence(sentence: dict, cited: list[dict], request_text: str = "",
                   internal_ids: set[int] | frozenset = frozenset()) -> list[str]:
    """문장 하나의 코드 검사 (② ~ ⑤, 표기 오류).

    - 의뢰의 기재 문장(source=requester): 수치가 의뢰의 입력에 있는지만 확인
    - 기록 문장: 인용 근거와 수치·날짜·시각·이름 대조
    - internal_ids: 환자의 내부 번호 (db.internal_ids). 문장의 정수가 이 값과 같으면 표기 오류, 수치 검사에서는 제외
    - 반환: 문제 글 목록. 빈 목록이면 통과
    """
    text = sentence["text"]
    problems = [f"표기 오류: '{m}' (깨진 낱말이나 한자)" for m in RE_BROKEN.findall(text)]
    problems += [f"표기 오류: '{m}' (시스템 내부 이름은 의뢰서에 쓰지 않음)" for m in RE_INTERNAL.findall(text)]
    leaked = {int(_num(t)) for t in RE_NUM_SENT.findall(text) if "." not in t and int(_num(t)) in internal_ids}
    problems += [f"표기 오류: '{n}' (환자·입원·검체 번호는 의뢰서에 쓰지 않음)" for n in sorted(leaked)]

    if sentence.get("source") == "requester":
        allowed = {_num(t) for t in RE_NUM_ANY.findall(request_text)}
        for n in checked_numbers(text):
            if n not in allowed:
                problems.append(f"의뢰의 입력에 없는 수치 {_fmt(n)}")
        return problems

    numbers = set().union(*[evidence_numbers(e) for e in cited]) if cited else set()
    dates = set().union(*[evidence_dates(e) for e in cited]) if cited else set()
    body = " ".join(e["text"] for e in cited)

    for n in checked_numbers(text):                                   # ② 수치
        if n not in numbers and n not in leaked:
            problems.append(f"수치 불일치: {_fmt(n)} 가 인용한 근거에 없음")

    s_dates = sentence_dates(text)
    for m, d, _ in s_dates:                                           # ③ 날짜
        if (m, d) not in dates:
            problems.append(f"날짜 불일치: {m}/{d} 가 인용한 근거의 날짜가 아님")
    for start, stop, cands in time_tokens(text):                      # ③ 시각
        if not time_supported(cands, cited):
            problems.append(f"시각 불일치: {text[start:stop].strip()} 가 인용한 근거의 시각이 아님")
    for m, d, cands, written in sentence_date_times(text):            # ③ 날짜 + 시각 짝
        if (m, d) in dates and time_supported(cands, cited) and not any(
                (m, d) in evidence_dates(e) and time_supported(cands, [e]) for e in cited):
            problems.append(f"날짜-시각 불일치: {m}/{d} {written} 인 기록이 인용한 근거에 없음")

    for m, d, end in s_dates:                                         # ④ 날짜 + 수치 짝
        tail = RE_PAIR_TAIL.match(text, end)
        if not tail or (m, d) not in dates:
            continue
        tok = tail.group(1)
        if not ("." in tok or _num(tok) >= 10) or _num(tok) not in numbers:
            continue
        if not any((m, d) in evidence_dates(e) and _num(tok) in evidence_numbers(e) for e in cited):
            problems.append(f"날짜-수치 불일치: {m}/{d} 에 {tok} 인 기록이 인용한 근거에 없음")

    for word in sorted(set(RE_WORD.findall(text))):                   # ⑤ 이름 (영문 낱말, 목록 없음)
        if word.lower() in config.IGNORE_WORDS:
            continue
        if not mentions(word, body):
            problems.append(f"용어 불일치: '{word}' 가 인용한 근거에 없음")
        elif compound := partial_compound(word, text, cited):
            problems.append(f"약 이름 불완전: '{word}' (근거에는 '{compound}')")
    return problems


# ── 인용 보완 ─────────────────────────────────────────────────────────

RE_P_NUM = re.compile(r"수치 불일치: (\S+) 가")
RE_P_DATE = re.compile(r"날짜 불일치: (\d{1,2})/(\d{1,2}) 가")
RE_P_PAIR = re.compile(r"날짜-수치 불일치: (\d{1,2})/(\d{1,2}) 에 (\S+) 인")
RE_P_TERM = re.compile(r"용어 불일치: '([^']+)' 가")


def complete_citations(s: dict, cited: list[dict], problems: list[str], stored: dict,
                       subject_id: int, as_of: str) -> list[str]:
    """내용은 맞지만 그 근거를 인용하지 않은 문장에 인용 추가 (LLM 없음).

    - 대상 문제: 수치, 날짜, 날짜-수치 짝, 용어 불일치. 다른 문제가 하나라도 있으면 손대지 않음
    - 후보: 수집된 근거 중 그 값이 적힌 기록. 같은 날 → 같은 시각 → 같은 테이블 순으로 좁힘
    - 후보가 정확히 하나일 때만 추가. 하나라도 정할 수 없으면 아무것도 추가하지 않음
    - 추가한 근거도 원본 재조회로 기준 시점 이전인지 확인 (최대 MAX_AUTO_CITE 개)
    - 반환: 추가한 근거 ID 목록
    """
    kinds = (RE_P_NUM, RE_P_DATE, RE_P_PAIR, RE_P_TERM)
    if any(not any(k.match(p) for k in kinds) for p in problems):
        return []
    have = {e["id"] for e in cited}
    days = {(m, d) for m, d, _ in sentence_dates(s["text"])} or set().union(*[evidence_dates(e) for e in cited])
    pool = [e for i, e in stored.items() if i not in have and e["time"] <= as_of
            and i.split(":")[0] not in ("consult", "reply")]
    same_day = [e for e in pool if evidence_dates(e) & days] if days else pool
    times = set().union(*sentence_times(s["text"])) or {t for e in cited for t in evidence_times(e)}
    tables = {e["table"] for e in cited}

    def pick(match) -> str | None:
        """조건(match)에 맞는 후보를 같은 시각 → 같은 테이블 순으로 좁혀, 하나로 정해지면 그 근거 ID. 아니면 None."""
        found = [e for e in same_day if match(e)]
        for narrow in (lambda e: bool(evidence_times(e) & times), lambda e: e["table"] in tables):
            if len(found) > 1 and (sub := [e for e in found if narrow(e)]):
                found = sub
        return found[0]["id"] if len(found) == 1 else None

    added = []
    for p in problems:
        if m := RE_P_PAIR.match(p):
            md, n = (int(m.group(1)), int(m.group(2))), _num(m.group(3))
            eid = pick(lambda e: md in evidence_dates(e) and n in evidence_numbers(e))
        elif m := RE_P_NUM.match(p):
            n = _num(m.group(1))
            eid = pick(lambda e: n in evidence_numbers(e))
        elif m := RE_P_DATE.match(p):
            # 같은 날 기록이 여럿 → 문장의 영문 이름이나 수치가 함께 적힌 기록만 후보
            md = (int(m.group(1)), int(m.group(2)))
            words = [w for w in RE_WORD.findall(s["text"]) if w.lower() not in config.IGNORE_WORDS]
            nums = set(checked_numbers(s["text"]))
            found = [e["id"] for e in pool if md in evidence_dates(e)
                     and (any(mentions(w, e["text"]) for w in words) or nums & evidence_numbers(e))]
            eid = found[0] if len(found) == 1 else None
        else:
            term = RE_P_TERM.match(p).group(1)
            eid = pick(lambda e: mentions(term, e["text"]))
        if eid is None:
            return []
        if eid not in added:
            added.append(eid)
    if not added or len(added) > MAX_AUTO_CITE or any(db.refetch(i, subject_id, as_of) is None for i in added):
        return []
    s["evidence_ids"] = list(s.get("evidence_ids", [])) + added
    return added


# ── 노드 ──────────────────────────────────────────────────────────────

def verify(state: dict) -> dict:
    """6단계 노드: 초안의 모든 문장 검증.

    - 의뢰의가 승인 화면에서 고친 문장: '의뢰의 기재'로 표시, 검사 없음
    - 의뢰의 기재 문장: 수치가 의뢰의 입력에 있는지 확인
    - 기록 문장: ① 근거 재조회 → ②~⑤ 코드 검사 → (문제 있으면) 인용 보완 후 재검사 → ⑥ LLM 의미 판정
    - 핵심 요약 길이 점검
    - 반환: 문장별 판정(verification), 인용이 보완된 초안, 요약 문제
    """
    req = state["request"]
    subject_id, as_of = int(req["subject_id"]), req["as_of"]
    stored = state["evidence"]
    ids = db.internal_ids(subject_id)
    results, to_judge = [], []

    for s in all_sentences(state["draft"]):
        if s.get("source") == "requester_edit":
            results.append({"sid": s["sid"], "verdict": "의뢰의 기재", "reason": "의뢰의가 직접 수정"})
            continue
        if s.get("source") == "requester":
            problems = check_sentence(s, [], request_body(req))
            results.append({"sid": s["sid"], "verdict": "불일치" if problems else "의뢰의 기재",
                            "reason": "; ".join(problems) or "기록에는 없고 의뢰의가 말한 내용"})
            continue

        # ① 근거 존재, 기준 시점 이전 여부: 원본 재조회
        cited, missing = [], []
        for eid in s.get("evidence_ids", []):
            if eid.split(":")[0] in ("consult", "reply"):
                ev = stored.get(eid)
                ev = ev if ev and ev["time"] <= as_of else None
            else:
                ev = db.refetch(eid, subject_id, as_of)
            (cited if ev else missing).append(ev or eid)
        if not s.get("evidence_ids"):
            results.append({"sid": s["sid"], "verdict": "근거 없음", "reason": "근거 ID 가 지정되지 않음"})
            continue
        if missing:
            results.append({"sid": s["sid"], "verdict": "근거 없음",
                            "reason": f"기준 시점 이전 기록에서 찾을 수 없는 근거: {missing}"})
            continue

        problems = check_sentence(s, cited, internal_ids=ids)
        added = []
        if problems:
            added = complete_citations(s, cited, problems, stored, subject_id, as_of)
            if added:
                cited += [db.refetch(i, subject_id, as_of) for i in added]
                problems = check_sentence(s, cited, internal_ids=ids)
        if problems:
            results.append({"sid": s["sid"], "verdict": "불일치", "reason": "; ".join(problems)})
        else:
            results.append({"sid": s["sid"], "verdict": "일치",
                            "reason": f"인용 보완: {added}" if added else ""})
            to_judge.append((s, cited))

    judge_meaning(to_judge, {r["sid"]: r for r in results})

    bad = [r for r in results if r["verdict"] in ("불일치", "근거 없음")]
    log(STEP, f"문장 {len(results)}개 중 문제 {len(bad)}개 (재생성 {state.get('retry_count', 0)}회차)")
    for r in bad:
        log(STEP, f"  {r['sid']} {r['verdict']}: {r['reason']}")
    issues = summary_issues(state)
    for i in issues:
        log(STEP, f"  요약 {i}")
    return {"verification": results, "draft": state["draft"], "summary_issues": issues}


def judge_meaning(to_judge: list[tuple[dict, list[dict]]], by_sid: dict[str, dict]) -> None:
    """⑥ 코드 검사를 통과한 문장의 의미 대조 (LLM).

    - JUDGE_BATCH 문장씩 나누어 요청
    - has_mismatch=true → '불일치', 다른 부분(mismatch)을 이유로 기록
    - has_mismatch=false 인데 메모 있음 → 판정은 '일치' 유지, 메모를 이유에 기록
    - LLM 호출 실패한 묶음 → 코드 검사 결과만 유지
    - by_sid 의 판정을 제자리에서 수정
    """
    for i in range(0, len(to_judge), JUDGE_BATCH):
        blocks = []
        for s, cited in to_judge[i:i + JUDGE_BATCH]:
            src = "\n".join(f"  [{e['id']}] {e['text']}" for e in cited)
            blocks.append(f"문장 {s['sid']}: {s['text']}\n인용한 근거:\n{src}")
        try:
            res = llm.structured(Judgements, prompts.JUDGE, "\n\n".join(blocks))
        except llm.PromptTooLarge:   # 상한 초과는 다음 단계로 넘기지 않음 (또 큰 요청)
            raise
        except Exception as e:
            log(STEP, f"LLM 판정 실패, 코드 검사 결과만 사용: {e}")
            continue
        for j in res.results:
            r = by_sid.get(j.sid)
            if not r or r["verdict"] != "일치":
                continue
            note = (j.mismatch or "").strip()
            if j.has_mismatch:
                r["verdict"], r["reason"] = "불일치", f"의미 불일치: {note or '(설명 없음)'}"
            elif note and not _EMPTY_NOTE.match(note):
                r["reason"] = "; ".join(x for x in (r["reason"], f"의미 대조 메모: {note}") if x)


def summary_issues(state: dict) -> list[str]:
    """핵심 요약(reason 섹션)의 형식 점검.

    - 문장 수가 SUMMARY_MAX 를 넘는지만 확인
    - 무엇이 중요한 사실인지는 코드가 판단하지 않음
    """
    summary = [s for sec in state["draft"].get("sections", []) if sec["key"] == "reason"
               for s in sec["sentences"]]
    issues = []
    if len(summary) > SUMMARY_MAX:
        issues.append(f"요약이 {len(summary)}문장으로 {SUMMARY_MAX}문장을 넘음")
    return issues


def has_issues(state: dict) -> bool:
    """재생성 필요 여부: 불일치·근거 없음 문장이나 핵심 요약 문제가 있으면 True (graph.py 의 분기)."""
    return (any(v["verdict"] in ("불일치", "근거 없음") for v in state.get("verification", []))
            or bool(state.get("summary_issues")))
