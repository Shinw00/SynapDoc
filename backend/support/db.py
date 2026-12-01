"""EMR 조회 계층 (읽기 전용 SQLite).

- 모든 조회에 기준 시점(as_of) 필터
  - 기준: 측정 시각이 아니라 결과가 들어온 시각 (검사·배양·판독문·경과기록은 storetime)
- 사용처: 조회 도구(tools.py), 검증의 원본 재조회(nodes/verify.py), 카드(support/cards.py), API
- 조회 결과 형식: 근거(evidence)
  - id: '테이블 약어:행 ID' (예: lab:1113)
  - table, kind: 원래 테이블, 체크리스트 항목 종류
  - time: 기록이 들어온 시각 (시점 필터 기준)
  - dates: 기록에 들어 있는 모든 시각
  - text: 사람이 읽는 글 (LLM 과 화면에 그대로 표시)
  - names: 문장에 쓰인 약 이름
- DB 위치: .env 의 EMR_DB_PATH (없으면 support/test/test.sqlite)
"""
import os
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv


load_dotenv()
ROOT = Path(__file__).resolve().parent.parent
FMT = "%Y-%m-%d %H:%M:%S"


def _db_path() -> Path:
    """EMR DB 파일 경로. 상대 경로면 backend 폴더 기준."""
    p = Path(os.getenv("EMR_DB_PATH", "support/test/test.sqlite"))
    return p if p.is_absolute() else ROOT / p


def connect() -> sqlite3.Connection:
    """EMR DB 읽기 전용 연결.

    - 시험 DB 파일이 없으면 test.xlsx 로 생성
    - 그 밖의 DB 가 없으면 FileNotFoundError
    """
    path = _db_path()
    if not path.exists():
        # 시험 DB 가 없으면 xlsx 로 생성
        from support.test import load_test
        if path == load_test.DB and load_test.XLSX.exists():
            load_test.build()
        else:
            raise FileNotFoundError(f"EMR DB 가 없습니다: {path}")
    con = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)   # 경로의 특수문자 escape (공백, #, % 등)
    con.row_factory = sqlite3.Row
    return con


def _q(sql: str, params: tuple = ()) -> list[dict]:
    """SQL 실행 → 행 dict 목록. 호출마다 연결을 열고 닫음."""
    con = connect()
    try:
        return [dict(r) for r in con.execute(sql, params).fetchall()]
    finally:
        con.close()


def has_table(name: str) -> bool:
    """DB 에 그 테이블이 있는지 여부."""
    return bool(_q("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)))


def normalize_time(value: str) -> str:
    """시각 → 'YYYY-MM-DD HH:MM:SS'.

    - 허용 형식: 초 생략, 날짜만, 'T' 구분자
    - 읽을 수 없으면 ValueError
    """
    value = str(value).strip().replace("T", " ")
    for fmt in (FMT, "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt).strftime(FMT)
        except ValueError:
            pass
    raise ValueError(f"시각 형식을 읽을 수 없습니다: {value}")


def _since(as_of: str, days: int | None) -> str:
    """조회 기간의 시작 시각 (기준 시점 - days 일). days 가 없거나 0이면 처음부터."""
    if not days:
        return "0000-00-00 00:00:00"
    return (datetime.strptime(as_of, FMT) - timedelta(days=days)).strftime(FMT)


def _short(t) -> str:
    """근거 글의 시각 표기 'YYYY-MM-DD HH:MM'. 값이 없으면 '-'."""
    return str(t)[:16] if t else "-"


def _ev(eid, table, kind, time, text, dates, names=None) -> dict:
    """근거(evidence) dict 생성.

    - dates, names: 빈 값 제외한 목록
    """
    return {"id": eid, "table": table, "kind": kind, "time": time, "text": text,
            "dates": [str(d) for d in dates if d], "names": [n for n in (names or []) if n]}


# ── 환자, 입원 ────────────────────────────────────────────────────────

def _adm_span(hadm_id) -> str:
    """입원 기간 표기 'YYYY-MM-DD~YYYY-MM-DD' (퇴원 전이면 'YYYY-MM-DD~')."""
    rows = _q("SELECT admittime, dischtime FROM admissions WHERE hadm_id=?", (hadm_id,))
    if not rows:
        return "기간 미상"
    a, b = rows[0]["admittime"], rows[0]["dischtime"]
    return f"{str(a)[:10]}~{str(b)[:10] if b else ''}"


def internal_ids(subject_id: int) -> set[int]:
    """환자·입원·미생물 검체 내부 번호 집합 (의뢰서 문장에 쓰면 안 되는 값)."""
    ids = {int(subject_id)}
    ids |= {int(r["hadm_id"]) for r in _q("SELECT hadm_id FROM admissions WHERE subject_id=?", (subject_id,))}
    ids |= {int(r["micro_specimen_id"]) for r in _q(
        "SELECT DISTINCT micro_specimen_id FROM microbiologyevents WHERE subject_id=?", (subject_id,))}
    return ids


def list_patients() -> list[dict]:
    """환자 목록 (ID, 성별, 기준 나이, 기준 연도)."""
    return _q("SELECT subject_id, gender, anchor_age, anchor_year FROM patients ORDER BY subject_id")


def current_admission(subject_id: int, as_of: str) -> dict | None:
    """기준 시점에 입원 중인 입원 건.

    - 입원 시각 ≤ 기준 시점 < 퇴원 시각 (퇴원 전이면 퇴원 시각 없음)
    - 여럿이면 가장 최근 입원. 없으면 None
    """
    rows = _q("""SELECT * FROM admissions
                 WHERE subject_id=? AND admittime<=? AND (dischtime IS NULL OR dischtime>?)
                 ORDER BY admittime DESC LIMIT 1""", (subject_id, as_of, as_of))
    return rows[0] if rows else None


def _service(hadm_id: int, as_of: str) -> tuple[str | None, str]:
    """기준 시점의 진료과.

    - services 테이블에서 기준 시점까지 가장 최근 기록, 이름은 진료과 마스터(d_services)
    - 반환: (코드, 이름). 마스터에 없으면 이름 자리에 코드, 기록이 없으면 (None, '-')
    """
    svc = _q("""SELECT s.curr_service, d.name FROM services s
                LEFT JOIN d_services d ON d.service = s.curr_service
                WHERE s.hadm_id=? AND s.transfertime<=?
                ORDER BY s.transfertime DESC LIMIT 1""", (hadm_id, as_of)) if has_table("services") else []
    if not svc:
        return None, "-"
    return svc[0]["curr_service"], svc[0]["name"] or svc[0]["curr_service"]


def _weight(subject_id: int, as_of: str) -> dict | None:
    """기준 시점까지 기록된 가장 최근 체중. 없으면 None.

    - 항목: 마스터의 카드 역할 d_items.card = 'weight' (이름으로 고르지 않음: 'Weight Bearing Status',
      'Unintentional weight loss' 처럼 이름에 Weight 가 든 다른 항목이 있음)
    - 값이 숫자가 아닌 행은 제외
    """
    rows = _q("""SELECT c.valuenum, c.valueuom, c.charttime, d.label FROM chartevents c
                 JOIN d_items d ON d.itemid=c.itemid
                 WHERE c.subject_id=? AND c.storetime<=? AND d.card=? AND c.valuenum IS NOT NULL
                 ORDER BY c.charttime DESC LIMIT 1""", (subject_id, as_of, WEIGHT)) if has_table("chartevents") else []
    return rows[0] if rows else None


def unit_or_label(r: dict) -> str:
    """측정값 뒤에 붙일 표기: 기록된 단위. 단위가 비어 있으면 항목 이름을 괄호로 (단위를 짐작하거나 바꾸지 않음).

    - 예: '82.2 kg', '170.3 (Admission Weight (lbs.))'
    """
    unit = (r.get("valueuom") or "").strip()
    return unit if unit and unit != "None" else f"({r['label']})"


def weight_text(w: dict) -> str:
    """체중 표기 '값 단위' (단위가 비면 항목 이름, unit_or_label)."""
    return f"{w['valuenum']:g} {unit_or_label(w)}"


def admission_info(subject_id: int, as_of: str) -> list[dict]:
    """현재 입원 정보 → 근거 하나.

    - 나이(기준 시점 연도로 계산), 성별, 입원 시각·유형, 진료과, 최근 체중 (환자·입원 번호는 글에 넣지 않음)
    - 입원 중이 아니면 빈 목록
    """
    adm = current_admission(subject_id, as_of)
    pat = _q("SELECT * FROM patients WHERE subject_id=?", (subject_id,))
    if not adm or not pat:
        return []
    p = pat[0]
    age = int(p["anchor_age"]) + int(as_of[:4]) - int(p["anchor_year"])
    code, dept = _service(adm["hadm_id"], as_of)
    sex = {"M": "남성", "F": "여성"}.get(p["gender"], p["gender"])
    text = (f"{age}세 {sex}. 현재 입원 "
            f"(입원 {_short(adm['admittime'])}, 유형 {adm['admission_type']}, 진료과 {dept}/{code}).")
    dates = [adm["admittime"]]
    w = _weight(subject_id, as_of)
    if w:
        text += f" 체중 {weight_text(w)} (측정 {_short(w['charttime'])})."
        dates.append(w["charttime"])
    return [_ev(f"adm:{adm['hadm_id']}", "admissions", "admission", adm["admittime"], text, dates)]


# 수술·시술의 기준 시점 조건 (자리표시자 2개: 기준 시점, 기준 시점 날짜. patient_summary·procedures 공용)
#   - 기록 시각(storetime)이 있으면 그 시각까지, 없으면 시행일(chartdate)이 기준 시점보다 이전 날짜까지
#     (날짜만 있는 기록은 기준 시점과 같은 날이면 제외 → 같은 날 기준 시점 뒤에 한 시술일 수 있음)
PROC_AS_OF = "((p.storetime IS NOT NULL AND p.storetime<=?) OR (p.storetime IS NULL AND p.chartdate<?))"


def patient_summary(subject_id: int, as_of: str) -> dict | None:
    """화면 상단의 환자 기본 정보.

    - 나이, 성별, 체중, 입원일, 진료과, 병동, 현재 입원의 수술·시술
    - 수술·시술 이름은 쉼표 앞만 (name), 전체는 full
    - 입원 중이 아니면 None
    """
    adm = current_admission(subject_id, as_of)
    pat = _q("SELECT * FROM patients WHERE subject_id=?", (subject_id,))
    if not adm or not pat:
        return None
    p, w = pat[0], _weight(subject_id, as_of)
    procs = _q(f"""SELECT p.chartdate, d.long_title FROM procedures_icd p
                  LEFT JOIN d_icd_procedures d ON d.icd_code=p.icd_code AND d.icd_version=p.icd_version
                  WHERE p.hadm_id=? AND {PROC_AS_OF} ORDER BY p.chartdate, p.seq_num""",
               (adm["hadm_id"], as_of, as_of[:10])) if has_table("procedures_icd") else []
    ward = _q("""SELECT careunit FROM transfers WHERE hadm_id=? AND intime<=? AND careunit IS NOT NULL
                 ORDER BY intime DESC LIMIT 1""", (adm["hadm_id"], as_of)) if has_table("transfers") else []
    return {"subject_id": subject_id, "gender": p["gender"],
            "age": int(p["anchor_age"]) + int(as_of[:4]) - int(p["anchor_year"]),
            "weight": weight_text(w) if w else None,
            "admittime": adm["admittime"], "dept": _service(adm["hadm_id"], as_of)[1],
            "ward": ward[0]["careunit"] if ward else None,
            # ICD 처치명은 '무엇, 접근법' 순 → 화면에는 쉼표 앞만
            "procedures": [{"date": str(r["chartdate"])[:10], "name": (r["long_title"] or "").split(",")[0],
                            "full": r["long_title"]} for r in procs]}


# ── 미생물 ────────────────────────────────────────────────────────────

def microbiology(subject_id: int, as_of: str, days: int | None = 14) -> list[dict]:
    """배양 결과·감수성 조회 → 근거 목록.

    - 보고 시각(storetime)이 기준 시점 이전인 행만
    - 채취 시각이 최근 days 일 안인 행만 (days 가 없으면 전부). 채취 시각이 없으면 채취일로 (MICRO_SINCE)
    """
    since = _since(as_of, days)
    rows = _q(f"""SELECT * FROM microbiologyevents
                  WHERE subject_id=? AND storetime IS NOT NULL AND storetime<=? AND {MICRO_SINCE}
                  ORDER BY COALESCE(charttime, chartdate), micro_specimen_id, storetime, microevent_id""",
              (subject_id, as_of, since, since))
    return [_micro_ev(r) for r in rows]


# 배양의 조회 기간 조건 (자리표시자 2개: 기간 시작 시각 두 번)
#   - 채취 시각이 있으면 그 시각, 없으면 채취일(chartdate)의 날짜로 비교 (같은 날이면 포함)
#   - 00:00 같은 시각을 만들어 비교하지 않음 → 시각 없는 행을 놓치지 않는 쪽으로
MICRO_SINCE = ("(charttime >= ? OR (charttime IS NULL AND chartdate IS NOT NULL "
               "AND substr(chartdate, 1, 10) >= substr(?, 1, 10)))")


def micro_collected(r: dict) -> str | None:
    """배양 채취 시각. 없으면 채취일 'YYYY-MM-DD' (시각을 만들지 않음)."""
    return r.get("charttime") or (str(r["chartdate"])[:10] if r.get("chartdate") else None)


def _micro_ev(r: dict) -> dict:
    """미생물 행 하나 → 근거. 글: 검체·채취·보고 | 검사 | 균 | 항생제 MIC → 판정 | 비고.

    - 채취 시각이 없으면 '채취 YYYY-MM-DD (시각 기록 없음)'
    """
    got = _short(r["charttime"]) if r.get("charttime") else f"{micro_collected(r)} (시각 기록 없음)"
    parts = [f"{r['spec_type_desc']} (검체 {r['micro_specimen_id']}, 채취 {got}, "
             f"보고 {_short(r['storetime'])})", f"검사: {r['test_name']}"]
    if r.get("org_name"):
        parts.append(f"균: {r['org_name']}")
    if r.get("ab_name"):
        parts.append(f"항생제: {r['ab_name']} MIC {r.get('dilution_text') or '-'} → 판정 {r.get('interpretation') or '-'}")
    if r.get("comments"):
        parts.append(f"비고: {r['comments']}")
    return _ev(f"micro:{r['microevent_id']}", "microbiologyevents", "microbiology", r["storetime"],
               " | ".join(parts), [micro_collected(r), r["storetime"]], [r.get("ab_name")])


# ── 검사 ──────────────────────────────────────────────────────────────

def lab_items() -> list[str]:
    """조회할 수 있는 검사 이름 목록. 검체 종류(fluid)마다 한 줄."""
    rows = _q("""SELECT fluid, group_concat(label, ', ') AS labels
                 FROM (SELECT * FROM d_labitems ORDER BY label) GROUP BY fluid ORDER BY fluid""")
    return [f"{r['fluid']}: {r['labels']}" for r in rows]


def labs(subject_id: int, as_of: str, names: list[str], days: int | None = 7,
         scope: str = "current") -> list[dict]:
    """검사 수치 조회 → 근거 목록.

    - names: 검사 이름이나 검체 종류의 일부 (예: 'Creatinine', 'Joint Fluid'). 비우면 전부
    - scope: current(현재 입원, 최근 days 일) | past(과거 입원 전체) | all(전부)
    - 보고 시각(storetime)이 기준 시점 이전인 행만
    """
    adm = current_admission(subject_id, as_of)
    hadm = adm["hadm_id"] if adm else -1
    where, params = ["l.subject_id=?", "l.storetime<=?"], [subject_id, as_of]
    if names:
        where.append("(" + " OR ".join("d.label LIKE ? OR d.fluid LIKE ?" for _ in names) + ")")
        params += [p for n in names for p in (f"%{n}%", f"%{n}%")]
    if scope == "current":
        where += ["l.hadm_id=?", "l.charttime>=?"]
        params += [hadm, _since(as_of, days)]
    elif scope == "past":
        where.append("(l.hadm_id IS NULL OR l.hadm_id<>?)")
        params.append(hadm)
    rows = _q(f"""SELECT l.*, d.label, d.fluid FROM labevents l JOIN d_labitems d ON d.itemid=l.itemid
                  WHERE {' AND '.join(where)} ORDER BY d.label, l.charttime""", tuple(params))
    return [_lab_ev(r, hadm) for r in rows]


def _lab_ev(r: dict, current_hadm) -> dict:
    """검사 행 하나 → 근거.

    - kind: 검체가 혈액(Blood)일 때만 renal(현재 Cr) / renal_baseline(과거 Cr) / inflammation(WBC, CRP, Lactate),
      그 밖은 lab_other (같은 이름의 혈액 아닌 검사와 구분)
    - 글: 검사명(혈액 밖이면 검체) 값 단위 (채혈 시각, 현재 입원 또는 과거 입원 기간, 참고범위, flag)
    """
    past = r["hadm_id"] != current_hadm
    label = r["label"]
    blood = r.get("fluid") == "Blood"
    if blood and "creatinine" in label.lower():
        kind = "renal_baseline" if past else "renal"
    elif blood and any(k in label.lower() for k in ("white blood", "c-reactive", "lactate")):
        kind = "inflammation"
    else:
        kind = "lab_other"
    flag = f", {r['flag']}" if r.get("flag") else ""
    where = f"과거 입원 {_adm_span(r['hadm_id'])}" if past else "현재 입원"
    if r.get("fluid") and r["fluid"] != "Blood":
        label = f"{label} ({r['fluid']})"
    text = (f"{label} {r['value']} {r.get('valueuom') or ''} (채혈 {_short(r['charttime'])}, {where}, "
            f"참고범위 {r.get('ref_range_lower')}~{r.get('ref_range_upper')}{flag})")
    return _ev(f"lab:{r['labevent_id']}", "labevents", kind, r["storetime"], text,
               [r["charttime"], r["storetime"]])


# ── 활력징후 ──────────────────────────────────────────────────────────

# 활력징후·체중 항목의 카드 역할 (마스터 d_items.card 의 값, schema.sql 의 CHECK 와 같은 값).
#   카드 ③(cards.VITALS)과 근거 조회(vitals)가 같은 역할 목록을 씀. 항목 이름으로 고르지 않음
VITAL_CARDS = ("temperature", "heart_rate", "bp_systolic", "bp_diastolic", "resp_rate", "spo2")
WEIGHT = "weight"


def vitals(subject_id: int, as_of: str, days: int | None = 3) -> list[dict]:
    """활력징후(체온, 혈압, 맥박, 호흡수, 산소포화도, 체중) 조회 → 근거 목록.

    - 기록 시각(storetime)이 기준 시점 이전, 측정 시각이 최근 days 일 안인 행만
    - 항목: 카드 역할(d_items.card)이 VITAL_CARDS 또는 체중인 것 (이름으로 고르지 않음:
      중환자실 chartevents 의 다른 항목(인공호흡기 설정, 알람 기준값, 간호 기록 등 수백 종)은 제외)
    """
    if not has_table("chartevents"):
        return []
    roles = (*VITAL_CARDS, WEIGHT)
    rows = _q(f"""SELECT c.*, d.label FROM chartevents c JOIN d_items d ON d.itemid=c.itemid
                  WHERE c.subject_id=? AND c.storetime<=? AND c.charttime>=?
                    AND d.card IN ({",".join("?" * len(roles))})
                  ORDER BY c.charttime, d.label""", (subject_id, as_of, _since(as_of, days), *roles))
    return [_ev(f"chart:{r['chartevent_id']}", "chartevents", "vitals", r["storetime"],
                f"{r['label']} {r['value']} {r.get('valueuom') or ''} (측정 {_short(r['charttime'])})",
                [r["charttime"]]) for r in rows]


# ── 처방, 투여 ────────────────────────────────────────────────────────

def prescriptions(subject_id: int, as_of: str, days: int | None = 14) -> list[dict]:
    """현재 입원의 처방 조회 → 근거 목록.

    - 시작 시각이 기준 시점 이전, 종료가 최근 days 일 안이거나 종료 시각이 없는 처방
    - 기준 시점 뒤에 끝나는 처방: 종료 시각을 숨기고 '기준 시점까지 종료 기록 없음'으로 표기
    - 실제 투여 여부는 이 근거로 알 수 없음 (administrations 참고)
    - 근거 하나 = 처방 하나 (pharmacy_id). 구성 행(주약, 희석 수액, 첨가제)을 한 글에 '+' 로 나란히
      (행마다 근거를 만들면 같은 ID 끼리 덮어써서 수집본과 재조회 결과가 다른 행이 될 수 있음)
    """
    adm = current_admission(subject_id, as_of)
    if not adm:
        return []
    rows = _q("""SELECT * FROM prescriptions
                 WHERE subject_id=? AND hadm_id=? AND starttime<=?
                   AND (stoptime IS NULL OR stoptime>=?)
                 ORDER BY starttime, pharmacy_id, rx_row_id""",
              (subject_id, adm["hadm_id"], as_of, _since(as_of, days)))
    orders: dict[int, list[dict]] = {}
    for r in rows:
        orders.setdefault(r["pharmacy_id"], []).append(r)
    out = []
    for pid, parts in orders.items():
        r = parts[0]
        active = r["stoptime"] is None or r["stoptime"] > as_of
        stop = "기준 시점까지 종료 기록 없음" if active else f"종료 {_short(r['stoptime'])}"
        freq = f"1일 {r['doses_per_24_hrs']}회" if r["doses_per_24_hrs"] is not None else "지속 주입"
        drugs = " + ".join(f"{x['drug']} {x['dose_val_rx']} {x['dose_unit_rx']}" for x in parts)
        text = f"{drugs} {r['route']}, {freq}, 시작 {_short(r['starttime'])}, {stop}"
        out.append(_ev(f"rx:{pid}", "prescriptions", "antibiotics", r["starttime"], text,
                       [r["starttime"], None if active else r["stoptime"]], [x["drug"] for x in parts]))
    return out


def administrations(subject_id: int, as_of: str, days: int | None = 14,
                    medication: str | None = None) -> list[dict]:
    """실제 투여 기록 조회 → 근거 목록. 병동 투약 기록(emar)과 중환자실 주입 기록(inputevents).

    - emar: 기록 시각(storetime, 없으면 투여 시각)이 기준 시점 이전인 행
      - 근거 하나 = 처방 하나 (pharmacy_id 가 같은 행을 묶음, 근거 ID 'emar:rx<pharmacy_id>').
        처방 번호가 없는 행은 행마다 근거 하나 ('emar:<emar_id>', 약 이름으로 묶지 않음)
      - 묶음 안의 투여 시각이 하나라도 최근 days 일 안이면 그 처방의 기록 전부 (수집본·재조회 글의 일치)
      - 투여 시각은 하나도 버리지 않음. 행마다 약 이름·근거 ID 를 반복하지 않아 글이 짧아짐
    - inputevents: icu_inputs 참고. 두 기록은 서로 잇지 않음 (같은 투여가 양쪽에 있을 수 있음)
    - medication: 약 이름의 일부로 거름
    """
    out = []
    if has_table("emar"):
        where = ["subject_id=?", "COALESCE(storetime, charttime)<=?"]
        params = [subject_id, as_of]
        if medication:
            where.append("medication LIKE ?")
            params.append(f"%{medication}%")
        rows = _q(f"SELECT * FROM emar WHERE {' AND '.join(where)} ORDER BY charttime, emar_id", tuple(params))
        groups: dict[str, list[dict]] = {}
        for r in rows:
            key = f"rx{r['pharmacy_id']}" if r["pharmacy_id"] is not None else str(r["emar_id"])
            groups.setdefault(key, []).append(r)
        since = _since(as_of, days)
        out += [_emar_ev(k, g) for k, g in groups.items() if any(r["charttime"] >= since for r in g)]
    return out + [_ie_ev(r, as_of) for r in icu_inputs(subject_id, as_of, days, medication=medication)]


def _emar_ev(key: str, rows: list[dict]) -> dict:
    """병동 투약 기록 묶음(처방 하나, 또는 처방 번호 없는 행 하나) → 근거.

    - 글: '병동 투약 기록: 약 이름 | 결과 N회: 투여 시각, …' (결과는 기록 원문: Administered, Not Given 등.
      결과마다 처음 나온 순서, 시각은 시간 순)
    """
    meds = list(dict.fromkeys(r["medication"] or "-" for r in rows))
    by_event: dict[str, list[str]] = {}
    for r in rows:
        by_event.setdefault(r["event_txt"] or "-", []).append(_short(r["charttime"]))
    events = " | ".join(f"{e} {len(ts)}회: {', '.join(ts)}" for e, ts in by_event.items())
    return _ev(f"emar:{key}", "emar", "administration", max(r["storetime"] or r["charttime"] for r in rows),
               f"병동 투약 기록: {' + '.join(meds)} | {events}", [r["charttime"] for r in rows], meds)


# 중환자실 주입 기록의 기준 시점 조건 (자리표시자 2개: 기준 시점 두 번)
#   - 기록 시각(없으면 시작 시각) ≤ 기준 시점, 그리고 시작 시각 ≤ 기준 시점
#     (MIMIC 은 주입을 미리 적어 두는 경우가 있어 기록 시각만 보면 기준 시점 뒤의 주입이 보임)
IE_AS_OF = "COALESCE(i.storetime, i.starttime) <= ? AND i.starttime <= ?"


def icu_inputs(subject_id: int, as_of: str, days: int | None = 14, hadm_id: int | None = None,
               card: str | None = None, medication: str | None = None) -> list[dict]:
    """중환자실 주입 기록(inputevents) 원본 행 조회 (항목 이름 label, 카드 역할 card 포함).

    - 기준 시점: IE_AS_OF. 기간: 주입이 최근 days 일 안에 걸친 행 (끝난 시각 ≥ 기간 시작, 끝난 시각이 없으면 포함)
    - hadm_id: 그 입원만, card: d_items.card 가 그 값인 항목만, medication: 항목 이름의 일부
    - 처방과 잇지 않음 (잇는 번호가 없음)
    """
    if not has_table("inputevents"):
        return []
    where = ["i.subject_id=?", IE_AS_OF, "(i.endtime IS NULL OR i.endtime>=?)"]
    params: list = [subject_id, as_of, as_of, _since(as_of, days)]
    if hadm_id is not None:
        where.append("i.hadm_id=?")
        params.append(hadm_id)
    if card is not None:
        where.append("d.card=?")
        params.append(card)
    if medication:
        where.append("d.label LIKE ?")
        params.append(f"%{medication}%")
    return _q(f"""SELECT i.*, d.label, d.card FROM inputevents i JOIN d_items d ON d.itemid=i.itemid
                  WHERE {' AND '.join(where)} ORDER BY i.starttime, i.inputevent_id""", tuple(params))


def _num(v) -> str:
    """수치 표기 (1.0 → '1', 0.5 → '0.5'). 없으면 빈 글자."""
    return "" if v is None else f"{v:g}" if isinstance(v, (int, float)) else str(v)


def _ie_ev(r: dict, as_of: str) -> dict:
    """중환자실 주입 기록 한 행 → 근거.

    - 글: '중환자실 주입 기록: 항목 양 단위, 속도 …, 시작 …, 종료 …, 상태 …'
    - 끝난 시각이 기준 시점 뒤이면 숨기고 '기준 시점까지 종료 기록 없음'
    """
    rate = f", 속도 {_num(r['rate'])} {r['rateuom'] or ''}".rstrip() if r.get("rate") is not None else ""
    end = r.get("endtime")
    end_text = f"종료 {_short(end)}" if end and end <= as_of else "기준 시점까지 종료 기록 없음"
    text = (f"중환자실 주입 기록: {r['label']} {_num(r['amount'])} {r['amountuom'] or ''}{rate}, "
            f"시작 {_short(r['starttime'])}, {end_text}, 상태 {r['statusdescription'] or '-'}")
    return _ev(f"ie:{r['inputevent_id']}", "inputevents", "administration", r["storetime"] or r["starttime"],
               text, [r["starttime"], end if end and end <= as_of else None], [r["label"]])


# ── 판독문, 과거 기록 ─────────────────────────────────────────────────

def radiology(subject_id: int, as_of: str, days: int | None = 14) -> list[dict]:
    """영상 판독문 조회 → 근거 목록.

    - 판독 시각(storetime)이 기준 시점 이전, 촬영 시각이 최근 days 일 안인 것만
    - 글: 촬영·판독 시각 + 판독문 원문
    """
    if not has_table("radiology"):
        return []
    rows = _q("""SELECT * FROM radiology WHERE subject_id=? AND storetime<=? AND charttime>=?
                 ORDER BY charttime""", (subject_id, as_of, _since(as_of, days)))
    return [_ev(f"rad:{r['note_id']}", "radiology", "imaging", r["storetime"],
                f"영상 판독문 (촬영 {_short(r['charttime'])}, 판독 {_short(r['storetime'])})\n{r['text']}",
                [r["charttime"], r["storetime"]]) for r in rows]


def progress_notes(subject_id: int, as_of: str) -> list[dict]:
    """현재 입원의 입원기록·경과기록 조회 → 근거 목록.

    - 작성 완료 시각(storetime)이 기준 시점 이전인 것만
    - 글: 기록 종류, 작성 시각 + 원문
    """
    adm = current_admission(subject_id, as_of)
    if not adm or not has_table("progress_notes"):
        return []
    rows = _q("""SELECT * FROM progress_notes WHERE subject_id=? AND hadm_id=? AND storetime<=?
                 ORDER BY charttime""", (subject_id, adm["hadm_id"], as_of))
    return [_ev(f"pn:{r['note_id']}", "progress_notes", "progress", r["storetime"],
                f"{r['note_type']} (작성 {_short(r['charttime'])})\n{r['text']}",
                [r["charttime"], r["storetime"]]) for r in rows]


def procedures(subject_id: int, as_of: str) -> list[dict]:
    """수술·시술 조회 → 근거 목록.

    - 기준 시점 조건: PROC_AS_OF
    - 현재 입원과 과거 입원 모두
    - 글: 시행일, 처치명, ICD 코드, 현재·과거 입원
    """
    if not has_table("procedures_icd"):
        return []
    adm = current_admission(subject_id, as_of)
    hadm = adm["hadm_id"] if adm else -1
    rows = _q(f"""SELECT p.*, d.long_title FROM procedures_icd p
                 LEFT JOIN d_icd_procedures d ON d.icd_code=p.icd_code AND d.icd_version=p.icd_version
                 WHERE p.subject_id=? AND {PROC_AS_OF}
                 ORDER BY p.chartdate, p.seq_num""", (subject_id, as_of, as_of[:10]))
    out = []
    for r in rows:
        where = "현재 입원" if r["hadm_id"] == hadm else f"과거 입원 {_adm_span(r['hadm_id'])}"
        out.append(_ev(f"proc:{r['hadm_id']}-{r['seq_num']}", "procedures_icd", "procedure",
                       r["storetime"] or r["chartdate"],
                       f"시술/수술 {str(r['chartdate'])[:10]}: {r['long_title'] or r['icd_code']} "
                       f"({r['icd_code']}, {where})", [r["chartdate"]]))
    return out


def past_records(subject_id: int, as_of: str) -> list[dict]:
    """과거 기록 조회 → 근거 목록. 알레르기와 기저질환의 출처.

    - 퇴원요약지: 작성 시각이 기준 시점 이전인 것
    - 진단 코드: 기준 시점 전에 퇴원한 입원의 것만 (진단 코드는 퇴원 후에 부여)
    - 알레르기 목록: 기준 시점에 유효한 행 (등록 ≤ 기준 시점 < 해제)
    """
    out = []
    if has_table("discharge"):
        for r in _q("""SELECT * FROM discharge WHERE subject_id=? AND storetime<=?
                       ORDER BY charttime""", (subject_id, as_of)):
            out.append(_ev(f"ds:{r['note_id']}", "discharge", "history", r["storetime"],
                           f"퇴원요약지 (입원 {_adm_span(r['hadm_id'])}, 작성 {_short(r['storetime'])})\n{r['text']}",
                           [r["charttime"], r["storetime"]]))
    if has_table("diagnoses_icd"):
        # 진단 코드는 퇴원 후에 부여 → 기준 시점 전에 퇴원한 입원 것만
        for r in _q("""SELECT x.hadm_id, x.seq_num, x.icd_code, d.long_title, a.dischtime
                       FROM diagnoses_icd x
                       JOIN admissions a ON a.hadm_id=x.hadm_id
                       LEFT JOIN d_icd_diagnoses d ON d.icd_code=x.icd_code AND d.icd_version=x.icd_version
                       WHERE x.subject_id=? AND a.dischtime IS NOT NULL AND a.dischtime<=?
                       ORDER BY x.hadm_id, x.seq_num""", (subject_id, as_of)):
            out.append(_ev(f"dx:{r['hadm_id']}-{r['seq_num']}", "diagnoses_icd", "history", r["dischtime"],
                           f"과거 입원 {_adm_span(r['hadm_id'])} 진단: {r['long_title'] or r['icd_code']} ({r['icd_code']})",
                           [r["dischtime"]]))
    if has_table("allergies"):
        for r in _q("""SELECT * FROM allergies WHERE subject_id=? AND entered_time<=?
                       AND (resolved_time IS NULL OR resolved_time>?) ORDER BY entered_time""",
                    (subject_id, as_of, as_of)):
            what = " ".join(x for x in (r["status"], r["allergen"], f"({r['reaction']})" if r["reaction"] else "") if x)
            out.append(_ev(f"alg:{r['allergy_id']}", "allergies", "allergy", r["entered_time"],
                           f"알레르기 목록: {what} (등록 {_short(r['entered_time'])})", [r["entered_time"]]))
    return out


# ── 검증용 재조회 ─────────────────────────────────────────────────────

def refetch(evidence_id: str, subject_id: int, as_of: str) -> dict | None:
    """근거 ID 로 원본 행 재조회.

    - 테이블 약어(micro, lab, rx, emar, ie, rad, chart, pn, proc, ds, dx, alg, adm)에 맞는 조회를 기간 제한 없이 다시 실행
    - 기준 시점 이후에 들어온 기록이거나 찾을 수 없으면 None
    """
    table, _, key = evidence_id.partition(":")
    pool: list[dict]
    if table == "micro":
        pool = microbiology(subject_id, as_of, None)
    elif table == "lab":
        pool = labs(subject_id, as_of, [], None, "all")
    elif table == "rx":
        pool = prescriptions(subject_id, as_of, None)
    elif table in ("emar", "ie"):
        pool = administrations(subject_id, as_of, None)
    elif table == "rad":
        pool = radiology(subject_id, as_of, None)
    elif table == "chart":
        pool = vitals(subject_id, as_of, None)
    elif table == "pn":
        pool = progress_notes(subject_id, as_of)
    elif table == "proc":
        pool = procedures(subject_id, as_of)
    elif table in ("ds", "dx", "alg"):
        pool = past_records(subject_id, as_of)
    elif table == "adm":
        pool = admission_info(subject_id, as_of)
    else:
        return None
    for ev in pool:
        if ev["id"] == evidence_id and ev["time"] <= as_of:
            return ev
    return None
