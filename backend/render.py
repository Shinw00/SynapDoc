"""승인된 초안과 카드로 발송본 생성 (LLM 없음).

- 메일 제목, 의뢰서 글 판, 메일 첨부 HTML, 메일 본문
- 순서와 내용은 화면(frontend/src/ConsultDoc.tsx)과 동일: 기본 정보 → 요약 → 카드 4장 → 질문 → 메모 → 자세히
- 카드 표시를 바꾸면 ConsultDoc.tsx 도 함께 수정
"""
import html
import os

import config

MARK = {"requester": " (의뢰의 기재)", "requester_edit": " (의뢰의 수정)"}


def _labeled(label: str, items: list[str], indent: str = "  ") -> list[str]:
    """라벨 한 줄 + 항목마다 들여쓴 한 줄 (여러 항목을 ' · '로 안 묶음). 항목이 없으면 빈 리스트(라벨도 안 붙음)."""
    return [label] + [f"{indent}{x}" for x in items] if items else []


def subject(state: dict) -> str:
    """메일 제목: '[협진의뢰 또는 재협진의뢰][응급도] 의뢰과 → 감염내과 | 환자 ID'."""
    r = state["request"]
    head = "재협진의뢰" if state.get("is_reconsult") else "협진의뢰"
    return f"[{head}][{r.get('urgency', '일반')}] {r.get('requesting_dept')} → {config.TARGET_DEPT} | 환자 {r['subject_id']}"


def _sentences(sec: dict) -> str:
    """섹션 문장 → 한 문단. 의뢰의 기재·수정 문장에는 표시(MARK) 추가."""
    return " ".join(s["text"] + MARK.get(s.get("source"), "") for s in sec["sentences"])


def _questions(draft: dict) -> list[str]:
    """승인된 질문만 선택. 승인 단계에서 의뢰의가 추가한 질문에는 표시 추가."""
    out = []
    for q in draft["questions"]:
        if q.get("approved"):
            out.append(q["text"] + (" (승인 단계에서 의뢰의가 추가)" if q["origin"] == "added" else ""))
    return out


def _split(draft: dict) -> tuple[list[dict], list[dict]]:
    """섹션 → (앞에 펼칠 요약 섹션, 뒤에 접을 세부 섹션). 요약 섹션은 config.SUMMARY_KEYS."""
    head = [s for s in draft["sections"] if s["key"] in config.SUMMARY_KEYS]
    return head, [s for s in draft["sections"] if s["key"] not in config.SUMMARY_KEYS]


# --- 카드 4장: 화면(ConsultDoc.tsx)과 같은 순서·내용의 글 줄 ---
# frontend/src/ConsultDoc.tsx 의 LAB_SHORT 와 같은 값. 거기를 바꾸면 여기도 같이
LAB_SHORT = {"White Blood Cells": "WBC", "C-Reactive Protein": "CRP", "Absolute Neutrophil Count": "ANC",
             "Lactate": "Lactate", "Platelet Count": "PLT", "Procalcitonin": "PCT"}


def _md(t: str | None) -> str:
    """시각 → '월/일' ('2181-05-16 …' → '5/16'). 없으면 빈 글자."""
    return f"{int(t[5:7])}/{int(t[8:10])}" if t else ""


def _mdhm(t: str | None) -> str:
    """시각 → '월/일 시:분' ('5/16 10:00'). 날짜만 있으면 '월/일' (시각을 만들지 않음). 없으면 빈 글자."""
    if not t:
        return ""
    return f"{_md(t)} {t[11:16]}" if len(t) > 10 else _md(t)


def _ie_rows(groups: list[dict]) -> list[str]:
    """중환자실 주입 기록 → 항목별 한 줄 (시작~종료, 상태, 양, 속도 원문. 세지 않음). ConsultDoc.tsx 의 IcuInputs 와 같음."""
    def one(x: dict) -> str:
        end = _mdhm(x["end"]) if x["end"] else "종료 기록 없음"
        rate = f" · 속도 {_n(x['rate'])} {x['rate_unit'] or ''}".rstrip() if x["rate"] is not None else ""
        amount = f" {_n(x['amount'])} {x['unit'] or ''}".rstrip() if x["amount"] is not None else ""
        return f"{_mdhm(x['start'])}~{end} {x['status'] or '-'}{amount}{rate}"
    return [f"  {g['label']}: " + " / ".join(one(x) for x in g["rows"]) for g in groups]


def _n(v) -> str:
    """수치 표기 (1.0 → '1', 1.5 → '1.5'). 숫자가 아니면 그대로."""
    return f"{v:g}" if isinstance(v, (int, float)) else str(v)


def _unit(u: str | None) -> str:
    """값 뒤의 단위 표기 (기록 그대로). '%' 는 붙여 쓰고, 그 밖은 한 칸 띄움. 없으면 빈 글자."""
    return "" if not u else u if u == "%" else f" {u}"


def _vital(v: dict, key: str, unit: bool = True, old_suffix: str = "") -> str:
    """활력징후 한 칸 → 글자. ConsultDoc.tsx 의 vital 과 같음.

    - 칸은 [{value, unit}] 목록 (같은 역할의 항목이 여럿이면 ' / ' 로 모두, 단위는 기록 그대로)
    - 옛 저장본(숫자 하나)은 그 숫자에 old_suffix. 값이 없으면 '-'
    """
    x = v.get(key)
    if x is None:
        return "-"
    if not isinstance(x, list):
        return _n(x) + old_suffix
    return " / ".join(_n(r["value"]) + (_unit(r["unit"]) if unit else "") for r in x) or "-"


def _tmax(t) -> str:
    """기간 중 가장 높은 체온 (단위마다 하나, 서로 비교하지 않음). 옛 저장본은 {value, time} 하나."""
    rows = t if isinstance(t, list) else [t] if t else []
    return " · ".join(f"{_n(r['value'])}{_unit(r.get('unit'))} ({_mdhm(r['time'])})" for r in rows)


def _ago(m: int | None) -> str:
    """분 → '○분 전', '○시간 ○분 전', '○일 ○시간 전'. 없으면 빈 글자."""
    if m is None:
        return ""
    if m < 60:
        return f"{m}분 전"
    h = m // 60
    if h < 24:
        return f"{h}시간 {m % 60}분 전" if m % 60 else f"{h}시간 전"
    return f"{h // 24}일 {h % 24}시간 전" if h % 24 else f"{h // 24}일 전"


def _trend(label: str, s: dict, indent: str = "") -> list[str]:
    """검사·활력징후 추이 → 줄 목록. 값을 생략하지 않고, 날짜가 같은 값은 한 줄에 모아 날짜마다 새 줄
    (하루에 여러 번 재는 활력징후도 한 줄로 길어지지 않음). 단위는 마지막 줄 끝에.

    - 예: ['WBC 5/9: 4100', '  5/13: 900 #/uL']. ConsultDoc.tsx 의 Trend 와 같음
    """
    groups: list[tuple[str, list[dict]]] = []
    for v in s["values"]:
        d = _md(v["time"])
        if groups and groups[-1][0] == d:
            groups[-1][1].append(v)
        else:
            groups.append((d, [v]))
    unit = f" {s['unit']}" if s.get("unit") else ""
    lines = []
    for i, (d, vals) in enumerate(groups):
        vals_text = " ".join(_n(v["value"]) + (f"({v['time'][11:16]})" if len(v["time"]) > 10 else "") for v in vals)
        prefix = f"{indent}{label} " if i == 0 else f"{indent}  "
        lines.append(f"{prefix}{d}: {vals_text}" + (unit if i == len(groups) - 1 else ""))
    return lines


def _specimens(specs: list[dict]) -> str:
    """같은 종류의 검체 묶음 표기 ('혈액배양 2세트 5/15 08:30 채취')."""
    groups: dict[str, list[str]] = {}
    for x in specs:
        groups.setdefault(x["type"].strip(), []).append(x["collected"])
    return " · ".join(f"{k} {str(len(v)) + '세트 ' if len(v) > 1 else ''}{_mdhm(v[0])} 채취" for k, v in groups.items())


def _src(x: dict) -> str:
    """감수성 줄의 출처 (같은 항생제의 결과가 검체·집락마다 다를 때만): ' [SPUTUM 7/4 03:00 채취 · 집락 2]'. 없으면 빈 글자."""
    if not x.get("sources"):
        return ""
    return " [" + " / ".join(f"{s['type']} {_mdhm(s['collected'])} 채취 · 집락 {s['isolate']}" for s in x["sources"]) + "]"


def _susceptibility(x: dict) -> str:
    """처방 하나의 균별 감수성 결과 표기 (판정 값·MIC 원문).

    - 예: 'ESCHERICHIA COLI R >=128 · KLEBSIELLA PNEUMONIAE S <=4'
    - 약품 마스터에 감수성 표기가 없으면 '감수성 표기 연결 없음 (약품 마스터)', 연결됐지만 결과가 없으면 '결과 없음'
    """
    if not x.get("ast_linked"):
        return "감수성 표기 연결 없음 (약품 마스터)"
    if not x.get("susceptibility"):
        return "결과 없음"
    return " · ".join(f"{s['organism']} {s['interp'] or '-'} {s['mic']}".strip() + _src(s) for s in x["susceptibility"])


def _allergy_list(rows: list[dict]) -> list[str]:
    """알레르기 목록 행 → 행마다 한 줄 ('Penicillins (rash) (2180-01-10 등록)', 'NKA (2181-03-28 등록)'). 없으면 ['기록 없음']."""
    if not rows:
        return ["기록 없음"]
    return [f"{a['allergen'] if a['status'] == 'ALLERGY' else a['status']}"
            f"{' (' + a['reaction'] + ')' if a.get('reaction') else ''} ({a['entered'][:10]} 등록)" for a in rows]


def card_blocks(cards: dict) -> list[tuple[str, list[str]]]:
    """카드 4장 → 글 줄.

    - 반환: [(카드 제목과 조회 기간, 줄 목록)] 4개
    - 데이터가 없어도 카드는 유지, '기록 없음' 줄 표시
    - ② 현재 항생제의 감수성 결과: 균별로, 판정 값 원문 (R, S 외의 판정도 그대로)
    - ① 감수성 표: S 와 'S 이외'(R, I, P 등 원문)로 구분
    - ② 최근 종료 항생제: 처방 시작·종료와 실제 투여(횟수, 마지막 투여)를 나란히 표기
    - ② 약품 마스터에 분류 없는 처방: 이름과 시작 시각 (버리지 않음)
    - ② 그 밖의 항감염제 처방(전신 아님): 이름·경로·시작·종료 (감수성 연결 없음)
    - ①② 같은 항생제의 결과가 검체·집락마다 다르면 줄마다 출처 [검체 채취 · 집락]
    - ① 검체 이름: EMR 원문 그대로
    - ④ 알레르기: 알레르기 목록과 기록 글의 알레르기 줄을 나란히, 원문 그대로 (두 출처의 차이는 판단하지 않음)
    """
    p, a, sv, sf = cards["pathogen"], cards["antibiotics"], cards["severity"], cards["safety"]

    one = []
    for iso in p["isolates"]:
        one.append(iso["organism"] + "".join(f" [{n}]" for n in iso["notes"]))
        one.append(f"{_specimens(iso['specimens'])} · {_mdhm(iso['reported'])} 보고")
        one += [f"  {x['ab']} {x['interp'] or '-'} {x['mic']}{_src(x)}  ◀ 현재 투여" for x in iso["current"]]
        one += [f"  {x['ab']} S {x['mic']}{_src(x)}" for x in iso["s"]]
        one += _labeled("  S 그 외:", [f"{x['ab']} {x['mic']}".strip() + _src(x) for x in iso["s_more"]], "    ")
        one += _labeled("  S 이외:", [f"{x['ab']} {x['interp'] or '-'} {x['mic']}".strip() + _src(x) for x in iso["r"]], "    ")
        if not (iso["current"] or iso["s"] or iso["r"]):
            one.append("  감수성 결과 대기")
    pending = [o for o in p["others"] if "PENDING" in o["result"].upper()]
    if p["status"] == "gram":
        one += [f"동정 전: {o['type'].strip()} {_mdhm(o['collected'])} 채취 · {o['result']}"
                for o in p["others"] if "gram" in (o["test"] or "").lower()]
    elif p["status"] == "pending":
        one.append(f"배양 진행 중 · {pending[0]['type'].strip()} {len(pending)}건 ({_md(pending[0]['collected'])} 채취), "
                   "아직 균이 보고되지 않음")
    elif p["status"] == "none":
        one.append("배양 기록 없음")
    one += [x for s in p["site_labs"] for x in _trend(s["label"], s)]
    neg = [o for o in p["others"] if "PENDING" not in o["result"].upper() and "GRAM" not in o["result"].upper()
           and "gram" not in (o["test"] or "").lower()]
    one += [f"{o['type'].strip()}({_md(o['collected'])}) {o['result']}" for o in neg]

    two = []
    for x in a["current"]:
        two.append(f"{x['drug']} {x['dose']} {x['route']} {x['freq']}")
        two.append(f"  시작 {_mdhm(x['start'])} · 투여 기록(eMAR) {x['doses']}회")
        two.append(f"  마지막 투여(eMAR) {_mdhm(x['last_admin'])} ({_ago(x['minutes_before'])})" if x["last_admin"]
                   else "  마지막 투여(eMAR): 투여 기록 없음")
        if x["held"]:
            two.append(f"  보류: {_mdhm(x['held'])} 투여 안 함 (Not Given)")
        two.append(f"  분리균 감수성 결과: {_susceptibility(x)}")
    if not a["current"]:
        two.append("현재 투여 중인 항생제 없음")
    two += _labeled("분류 없는 처방 (약품 마스터에 분류 없음):",
                    [f"{x['drug']} ({_mdhm(x['start'])} 시작)" for x in a.get("unclassified") or []])
    two += _labeled("그 밖의 항감염제 처방 (전신 아님, 감수성 연결 없음):",
                    [f"{x['drug']} {x['route'] or ''} ({_mdhm(x['start'])} 시작{' ~ ' + _mdhm(x['stop']) + ' 종료' if x['stop'] else ''})"
                     for x in a.get("other_antiinfectives") or []])
    if a["recent"]:
        two.append("최근 종료:")
        for x in a["recent"]:
            given = (f"투여 기록(eMAR) {x['doses']}회 · 마지막 투여 {_mdhm(x['last_admin'])}" if x["last_admin"]
                     else "투여 기록(eMAR) 없음")
            two.append(f"  {x['drug']} · 처방 {_mdhm(x['start'])}~{_mdhm(x['stop'])} · {given}")
    # 중환자실 주입 기록: 처방과 잇지 않고 따로 (옛 저장본에는 칸이 없음)
    if "icu_inputs" not in a:
        two.append("중환자실 주입 기록: (옛 저장본에는 없음)")
    elif a["icu_inputs"]:
        two.append("중환자실 주입 기록 (처방과 따로 기록됨):")
        two += _ie_rows(a["icu_inputs"])
    else:
        two.append("중환자실 항균제 주입 기록 없음")
    # 분류는 있지만 항균제·승압제·비전신 항감염제가 아닌 진행 중 처방. 항생제 관련 내용이 끝난 뒤 맨 끝에 (ConsultDoc.tsx 와 같은 순서)
    # 옛 저장본(문자열 하나)은 이름만 보임
    two += _labeled("그 밖의 투여 중인 약:", [
        x if isinstance(x, str) else f"{x['drug']} {x['dose']} {x['route'] or ''} ({_mdhm(x['start'])} 시작)"
        for x in a.get("others") or []])

    three = [f"승압제 처방 {x['drug']} {x['dose']} ({_mdhm(x['start'])} 시작)" for x in sv["pressors"]]
    vdays = (cards.get("periods") or {}).get("vitals")
    if "pressor_inputs" not in sv:                 # 옛 저장본에는 칸이 없음
        three.append("중환자실 승압제 주입 기록: (옛 저장본에는 없음)")
    elif sv["pressor_inputs"]:
        three.append(f"중환자실 승압제 주입 기록 (최근 {vdays}일):")
        three += _ie_rows(sv["pressor_inputs"])
    else:
        three.append(f"중환자실 승압제 주입 기록 없음 (최근 {vdays}일)")
    v = sv["vitals"]
    if v:
        three.append(f"체온 {_vital(v, 'temp')} · 맥박 {_vital(v, 'hr')} · "
                     f"혈압 {_vital(v, 'sbp', False)}/{_vital(v, 'dbp', False)} · 호흡 {_vital(v, 'rr')} · "
                     f"SpO2 {_vital(v, 'spo2', old_suffix='%')}")
    else:
        three.append("활력징후 기록 없음")
    # 측정 시각·최저 혈압·최고 체온·승압제 없음을 한 줄로. 추이·검사 값(아래, 줄 수가 많음)보다 먼저 보이게
    # (ConsultDoc.tsx 의 VitalGrid 바로 다음, 추이 앞 Muted 줄과 같은 내용·순서)
    note = []
    if v:
        note.append(f"{_mdhm(v['time'])} 측정")
    if sv["lowest_bp"]:
        lo = sv["lowest_bp"]
        note.append(f"기간 중 가장 낮은 혈압 {_vital(lo, 'sbp', False)}/{_vital(lo, 'dbp', False)} ({_mdhm(lo['time'])})")
    if sv["tmax"]:
        note.append(f"기간 중 가장 높은 체온 {_tmax(sv['tmax'])}")
    if not sv["pressors"]:
        note.append("승압제 처방 없음")
    three += note
    # 활력징후 추이: 역할별 기간 전체 값 (옛 저장본에는 칸이 없음)
    if "vitals_series" not in sv:
        three.append("활력징후 추이: (옛 저장본에는 없음)")
    elif sv["vitals_series"]:
        three.append(f"활력징후 추이 (최근 {vdays}일):")
        three += [x for s in sv["vitals_series"] for x in _trend(s["label"], s, indent="  ")]
    else:
        three.append("활력징후 추이 기록 없음")
    three += ([x for s in sv["labs"] for x in _trend(LAB_SHORT.get(s["label"], s["label"]), s)]
              or ["혈액 검사 기록 없음"])
    if sv["extra_labs"]:
        three.append("의뢰 내용에 따라 조회한 추가 검사:")
        three += [x for s in sv["extra_labs"] for x in _trend(LAB_SHORT.get(s["label"], s["label"]), s, indent="  ")]

    four = []
    cr = sf["creatinine"]
    if cr:
        ratio = f" (기저치의 {cr['ratio']}배)" if cr["ratio"] is not None else ""
        four.append(f"Cr {_n(cr['latest']['value'])} mg/dL{ratio}")
        base = "기저(과거 입원)" if cr["baseline_past"] else "기저(입원 시)"
        four.append(f"  {base} {cr['baseline']['time'][:10]} {_n(cr['baseline']['value'])} → "
                    + " → ".join(f"{_md(x['time'])} {_n(x['value'])}" for x in cr["trend"]))
    else:
        four.append("Creatinine 기록 없음")
    # 신기능 추정치 (Cockcroft-Gault). 옛 저장본에는 칸이 없음
    if "crcl" not in sf:
        four.append("신기능 추정치 (Cockcroft-Gault): (옛 저장본에는 없음)")
    elif sf["crcl"] is None:
        four.append("신기능 추정치 (Cockcroft-Gault): 계산 불가 (나이·성별·체중(kg)·크레아티닌 중 누락)")
    else:
        four.append(f"신기능 추정치 (Cockcroft-Gault, 실측 체중 기준): {sf['crcl']} mL/min")
    four.append(f"체중: {sf['weight']['value']} ({_md(sf['weight']['time'])})" if sf["weight"] else "체중: 기록 없음")
    al_list = sf.get("allergy_list")                 # 옛 저장본(칸 자체가 없음)과 빈 목록을 구분
    if al_list is None:
        four.append("알레르기 목록: (옛 저장본에는 없음)")
    else:
        four += _labeled("알레르기 목록:", _allergy_list(al_list))
    al = sf.get("allergy")
    four.append(f"알레르기 (기록 글): {al['text']} ({al['kind']} {al['time'][:10]})" if al
                else "알레르기 (기록 글): 기록 없음")
    d = cards.get("periods") or {}
    per = lambda k: f" (최근 {d[k]}일)" if d.get(k) else ""
    return [(f"① 병원체{per('micro')}", one), (f"② 항생제{per('abx')}", two),
            (f"③ 활력징후{per('vitals')}·검사{per('labs')}", three), (f"④ 신기능{per('labs')}·체중·알레르기", four)]


def _header_lines(state: dict) -> list[str]:
    """기본 정보 줄: 기준 시점·응급도, 환자(성별, 나이, 체중, 입원일, 진료과, 병동), 의뢰과·의뢰의 → 수신, 주진단(의뢰의 기재)."""
    r, h = state["request"], (state.get("cards") or {}).get("header") or {}
    lines = [f"기준 시점: {r['as_of'][:16]} / 응급도: {r.get('urgency')}"]
    if h:
        lines.append(f"환자: {r['subject_id']} / {h.get('gender')} · {h.get('age')}세 / "
                     f"{h.get('weight') or '체중 기록 없음'} / 입원 {_md(h.get('admittime'))} "
                     f"({h.get('dept')}{', ' + h['ward'] if h.get('ward') else ''})")
    lines.append(f"의뢰: {r.get('requesting_dept')} / {r.get('requester')} 교수 → 피의뢰: {config.TARGET_DEPT} / "
                 + (f"{r['recipient']} 교수" if r.get("recipient") else "지정 안 함"))
    if r.get("diagnosis"):
        lines.append(f"주진단 (의뢰의 기재): {r['diagnosis']}")
    return lines


def document_text(state: dict) -> str:
    """발송 의뢰서의 글 판 (협진 이력에 저장, 재협진 때 이전 의뢰서로 사용).

    - 순서: 제목 → 기본 정보 → 요약 섹션 → 카드 4장 → 의뢰 질문 → 의뢰의 추가 메모 → 자세히 보기
    """
    draft, cards = state["draft"], state.get("cards")
    lines = [subject(state)] + _header_lines(state) + [""]
    head, detail = _split(draft)
    for sec in head:
        lines += [f"■ {sec['title']}", _sentences(sec), ""]
    if cards:
        for title, rows in card_blocks(cards):
            lines += [f"■ {title} (EMR 원자료)"] + rows + [""]
    qs = _questions(draft)
    if qs:
        lines += ["■ 의뢰 질문"] + [f"{i}. {q}" for i, q in enumerate(qs, 1)] + [""]
    memo = state.get("approval", {}).get("memo")
    if memo:
        lines += ["■ 의뢰의 추가 메모", memo, ""]
    if detail:
        lines += ["─" * 30, "자세히 보기", ""]
        for sec in detail:
            lines += [f"■ {sec['title']}", _sentences(sec), ""]
    return "\n".join(lines).strip()


def document_html(state: dict) -> str:
    """메일 첨부용 HTML.

    - 배치는 document_text, 화면과 동일
    - 메일 프로그램에서 깨지지 않도록 표와 인라인 스타일만 사용
    - 자세히 보기는 접힌 상태 (details)
    """
    draft, cards = state["draft"], state.get("cards")
    e = html.escape
    box = "border:1px solid #cbd5e1;border-radius:8px;padding:10px 12px;background:#fff"
    parts = [f"<h2 style='margin:0 0 8px'>{e(subject(state))}</h2>",
             f"<div style='{box};font-size:13px;font-weight:600'>"
             + "<br>".join(e(x) for x in _header_lines(state)) + "</div>"]
    head, detail = _split(draft)
    summary = "".join(f"<div style='font-size:11px;font-weight:800;color:#6d28d9'>{e(s['title'])} · AI 작성</div>"
                      f"<p style='margin:2px 0 8px'>{e(_sentences(s))}</p>" for s in head)
    parts.append(f"<div style='{box};margin-top:10px;background:#f5f3ff;border-color:#ddd6fe'>{summary}</div>")
    if cards:
        rows_html = [f"<tr><td style='vertical-align:top;padding:4px'><div style='{box};font-size:12px'>"
                     f"<div style='font-weight:800;font-size:13px;margin-bottom:4px'>{e(t)} "
                     f"<span style='font-size:10px;color:#64748b'>EMR 원자료</span></div>"
                     + "<br>".join(e(x).replace("  ", "&nbsp;&nbsp;") for x in rows) + "</div></td></tr>"
                     for t, rows in card_blocks(cards)]
        parts.append("<table style='width:100%;border-collapse:collapse;margin-top:6px'>"
                     + "".join(rows_html) + "</table>")
    qs = _questions(draft)
    if qs:
        parts.append("<h3 style='margin:12px 0 4px'>의뢰 질문</h3><ol>"
                     + "".join(f"<li>{e(q)}</li>" for q in qs) + "</ol>")
    memo = state.get("approval", {}).get("memo")
    if memo:
        parts.append(f"<h3 style='margin:12px 0 4px'>의뢰의 추가 메모</h3><p>{e(memo)}</p>")
    if detail:                                   # 자세히 보기: 접힌 상태 (클릭하면 펼침)
        parts.append(f"<details style='{box};margin-top:10px'><summary><b>자세히 보기</b> "
                     f"<span style='color:#64748b'>{e(' · '.join(s['title'] for s in detail))} · AI 작성</span>"
                     "</summary>"
                     + "".join(f"<p><b>{e(s['title'])}</b><br>{e(_sentences(s))}</p>" for s in detail)
                     + "</details>")
    return ("<!DOCTYPE html><html lang='ko'><head><meta charset='utf-8'><title>협진 의뢰서</title></head>"
            "<body style='font-family:sans-serif;max-width:820px;margin:24px auto;line-height:1.6;color:#1e293b'>"
            + "".join(parts) + "</body></html>")


def mail_body(state: dict) -> str:
    """메일 본문.

    - 인사, 핵심 요약 문장(초안 그대로), 받은 의뢰서 화면 링크(UI_URL/?received=thread_id)
    - 새 내용 생성 없음
    """
    r = state["request"]
    to = f"{r['recipient']} 교수님" if r.get("recipient") else f"{config.TARGET_DEPT} 교수님"
    reason = next((_sentences(s) for s in state["draft"]["sections"] if s["key"] == "reason"), "")
    link = f"{os.getenv('UI_URL', 'http://localhost:5173').rstrip('/')}/?received={state.get('thread_id')}"
    return (f"{to}, {r.get('requesting_dept')} {r.get('requester')}입니다.\n\n{reason}\n\n"
            f"의뢰서 보기와 회신: {link}\n"
            "(첨부 파일은 같은 내용의 사본입니다.)").replace("\n\n\n\n", "\n\n")
