"""의뢰서 카드 4장의 데이터. LLM 없이 EMR DB 를 정해진 기간(PERIOD)으로 직접 조회.

- 같은 환자, 같은 기준 시점이면 항상 같은 카드
- 에이전트 결과에서 가져오는 것: '의뢰 내용에 따라 조회한 추가 검사' 목록뿐 (기간은 카드와 같은 7일)
- 정상·비정상·위험 판단 없음. 기준값으로 거르거나 표시를 붙이지 않고 값과 시각만 기록
- 카드
  - ① 병원체: 배양, 균, 감수성 결과, 감염 부위 검체의 검사
  - ② 항생제: 항균제의 처방과 실제 투여 (현재, 최근 종료), 중환자실 항균제 주입 기록 (처방과 잇지 않음)
  - ③ 활력징후·검사: 최근 활력징후, 활력징후 추이, 승압제 처방, 중환자실 승압제 주입 기록,
    혈액 검사(WBC, CRP, Lactate), 추가 검사
  - ④ 신기능·체중·알레르기: 크레아티닌과 기저치·기저치 대비 배수, 신기능 추정치(Cockcroft-Gault), 체중, 약물 알레르기
- 데이터가 없어도 카드 유지. 화면(ConsultDoc.tsx)과 발송본(render.py)이 이 데이터를 표시
"""
from collections import Counter
import re

from support import db

# 분류 마스터(d_drug_classes.card)의 카드 역할 값 (schema.sql 의 CHECK 와 같은 값)
ANTIMICROBIAL = "antimicrobial"     # ② 항생제 카드
PRESSOR = "pressor"                 # ③ 승압제 처방
OTHER_ANTIINFECTIVE = "other_antiinfective"   # ② '그 밖의 항감염제 처방 (전신 아님)' 한 줄 (감수성 연결 없음)
BASE_LABS = ("White Blood Cells", "C-Reactive Protein", "Lactate")
# 카드별 조회 기간 (기준 시점부터 거슬러 볼 일수). 화면과 발송본에 그대로 표기
PERIOD = {"micro": 14, "abx": 14, "labs": 7, "vitals": 3}
# 활력징후: 마스터의 카드 역할(d_items.card, db.VITAL_CARDS) → 카드의 칸. 항목 이름으로 고르지 않음
#   한 칸에 항목이 여럿일 수 있음 (섭씨·화씨 체온) → 칸마다 [{value, unit}] 목록, 단위는 기록 그대로 (변환 없음)
VITALS = {"temperature": "temp", "heart_rate": "hr", "bp_systolic": "sbp", "bp_diastolic": "dbp",
          "resp_rate": "rr", "spo2": "spo2"}
VITAL_LABEL = {"temp": "체온", "hr": "맥박", "sbp": "수축기 혈압", "dbp": "이완기 혈압", "rr": "호흡", "spo2": "SpO2"}
# 기록 글의 알레르기 줄 ('Allergies:' 또는 '알레르기:' 뒤의 내용). 내용은 해석하지 않고 원문 그대로
#   - 같은 줄이나 바로 다음 줄까지만 (줄바꿈 한 번). 다음 줄이 비면 매치 없음 → 다른 항목을 읽지 않음
RE_ALLERGY = re.compile(r"(?:Allergies?|알레르기)[ \t]*:[ \t]*\n?[ \t]*([^\n]+)", re.I)
NOTE_KIND = {"progress_notes": "경과기록", "discharge": "퇴원요약지"}


def is_antimicrobial(r: dict) -> bool:
    """처방이 항균제인지 여부. 분류 마스터의 카드 역할(card)로 판단 (이름 목록 없음)."""
    return r.get("card") == ANTIMICROBIAL


def _evidence_ids(evidence: dict, prefix: str) -> list[str]:
    """수집된 근거 중 그 테이블(prefix) 근거의 행 ID 목록 ('lab:1113' → '1113')."""
    return [i.split(":", 1)[1] for i in evidence if i.startswith(prefix + ":")]


def _in(ids) -> str:
    """SQL IN 절 자리표시자 '?,?,…'. 목록이 비면 'NULL' (일치하는 행 없음)."""
    return ",".join("?" * len(ids)) or "NULL"


def _minutes(a: str, b: str) -> int:
    """두 시각 사이의 분 (b - a)."""
    from datetime import datetime
    f = db.FMT
    return int((datetime.strptime(b, f) - datetime.strptime(a, f)).total_seconds() // 60)


def _freq(n) -> str:
    """하루 투여 횟수 → 표기 (4 → 'q6h', 나누어떨어지지 않으면 '1일 n회', 없으면 '지속 주입')."""
    if n is None:
        return "지속 주입"
    return f"q{24 // int(n)}h" if int(n) and 24 % int(n) == 0 else f"1일 {n}회"


def records(subject_id: int, as_of: str, evidence: dict | None = None) -> dict:
    """카드에 쓰는 원본 행을 DB 에서 직접 조회.

    - 기간: PERIOD (배양·항생제 14일, 검사 7일, 활력징후 3일). 투여 기록과 Cr 기저치는 기간 없음
    - 모든 조회: 기준 시점까지 들어온 기록만
    - evidence: '추가 검사' 검색에만 사용 (에이전트가 조회한 혈액 검사 중 기본 목록 밖, 검사 기간 안)
    - 반환: 카드별 원본 행 dict
    """
    adm = db.current_admission(subject_id, as_of) or {}
    hadm = adm.get("hadm_id", -1)
    since = {k: db._since(as_of, d) for k, d in PERIOD.items()}
    lab_sql = """SELECT l.*, d.label, d.fluid FROM labevents l JOIN d_labitems d ON d.itemid=l.itemid
                 WHERE l.subject_id=? AND l.storetime<=? AND {} ORDER BY l.charttime"""
    base_names = (*BASE_LABS, "Creatinine")
    out = {
        "hadm": hadm,
        # 채취 시각이 없는 행은 채취일 날짜로 기간 비교 (db.MICRO_SINCE)
        "micro": db._q(f"""SELECT * FROM microbiologyevents WHERE subject_id=? AND storetime IS NOT NULL
                           AND storetime<=? AND {db.MICRO_SINCE} ORDER BY storetime, microevent_id""",
                       (subject_id, as_of, since["micro"], since["micro"])),
        # 처방 + 약품 마스터의 분류 + 분류 마스터의 카드 역할 (약품 코드로 연결, 마스터에 없으면 분류 없음)
        "rx": db._q("""SELECT p.*, d.drug_class, d.ast_name, c.card FROM prescriptions p
                       LEFT JOIN d_drugs d ON d.formulary_drug_cd = p.formulary_drug_cd
                       LEFT JOIN d_drug_classes c ON c.drug_class = d.drug_class
                       WHERE p.hadm_id=? AND p.starttime<=? AND (p.stoptime IS NULL OR p.stoptime>=?)
                       ORDER BY p.starttime, p.pharmacy_id, p.rx_row_id""",
                    (hadm, as_of, since["abx"])),
        # 투여 횟수는 처방 시작부터 세므로 기간 없음. 기준 시점은 기록 시각(storetime, 없으면 투여 시각)으로
        "emar": db._q("""SELECT * FROM emar WHERE hadm_id=? AND COALESCE(storetime, charttime)<=?
                         ORDER BY charttime, emar_id""", (hadm, as_of)),
        # 중환자실 주입 기록: 카드 역할(d_items.card)로 고름. 항균제는 항생제 기간, 승압제는 활력징후 기간
        "ie_abx": db.icu_inputs(subject_id, as_of, PERIOD["abx"], hadm_id=hadm, card=ANTIMICROBIAL),
        "ie_pressor": db.icu_inputs(subject_id, as_of, PERIOD["vitals"], hadm_id=hadm, card=PRESSOR),
        "labs": db._q(lab_sql.format("l.hadm_id=? AND l.charttime>=? AND d.fluid='Blood' "
                                     f"AND d.label IN ({_in(base_names)})"),
                      (subject_id, as_of, hadm, since["labs"], *base_names)),
        "cr_past": db._q(lab_sql.format("(l.hadm_id IS NULL OR l.hadm_id<>?) AND d.fluid='Blood' "
                                        "AND d.label='Creatinine'"), (subject_id, as_of, hadm)),
        "site_labs": db._q(lab_sql.format("l.hadm_id=? AND l.charttime>=? AND d.fluid<>'Blood'"),
                           (subject_id, as_of, hadm, since["labs"])),
        "chart": db._q(f"""SELECT c.*, d.label, d.card FROM chartevents c JOIN d_items d ON d.itemid=c.itemid
                           WHERE c.subject_id=? AND c.storetime<=? AND c.charttime>=?
                           AND d.card IN ({_in(VITALS)}) ORDER BY c.charttime, c.itemid""",
                       (subject_id, as_of, since["vitals"], *VITALS)),
        # 알레르기: 기준 시점까지 작성된 경과기록·퇴원요약지 가운데 가장 최근 기록의 알레르기 줄
        "notes": db._q("""SELECT note_id, 'progress_notes' AS source, charttime, storetime, text
                          FROM progress_notes WHERE subject_id=? AND storetime<=?
                          UNION ALL
                          SELECT note_id, 'discharge' AS source, charttime, storetime, text
                          FROM discharge WHERE subject_id=? AND storetime<=?
                          ORDER BY storetime""", (subject_id, as_of, subject_id, as_of)),
        # 알레르기 목록: 기준 시점에 유효한 행 (등록 ≤ 기준 시점 < 해제)
        "allergy_list": db._q("""SELECT * FROM allergies WHERE subject_id=? AND entered_time<=?
                                 AND (resolved_time IS NULL OR resolved_time>?) ORDER BY entered_time""",
                              (subject_id, as_of, as_of)) if db.has_table("allergies") else [],
    }
    ids = _evidence_ids(evidence or {}, "lab")
    out["extra_labs"] = [r for r in db._q(
        f"""SELECT l.*, d.label, d.fluid FROM labevents l JOIN d_labitems d ON d.itemid=l.itemid
            WHERE l.labevent_id IN ({_in(ids)}) AND l.storetime<=? AND l.hadm_id=? AND l.charttime>=?
              AND d.fluid='Blood'
            ORDER BY l.charttime""", (*ids, as_of, hadm, since["labs"])) if r["label"] not in base_names]
    return out


def build_cards(state: dict) -> dict:
    """카드 4장 데이터 생성.

    - 기준 시점 뒤에 끝난 처방: 기준 시점에는 끝나지 않은 처방으로 처리
    - 현재 항균제와 분리균 감수성 결과를 약품 마스터의 감수성 표기(ast_name)로 연결 (정확히 같은 이름만)
      ① 병원체의 '현재 투여' 줄, ② 항생제의 균별 감수성 결과에 표시
    - 반환: header, periods, pathogen, antibiotics, severity, safety
    """
    req = state["request"]
    subject_id, as_of = int(req["subject_id"]), db.normalize_time(req["as_of"])
    p = db.patient_summary(subject_id, as_of) or {}
    rec = records(subject_id, as_of, state.get("evidence"))
    rx = rec["rx"]
    for r in rx:                                 # 기준 시점 뒤에 끝난 처방 → 기준 시점에는 끝나지 않은 처방
        if r["stoptime"] and r["stoptime"] > as_of:
            r["stoptime"] = None
    active = [r for r in rx if r["stoptime"] is None]
    current_ast = {_ast(r["ast_name"]) for r in active if is_antimicrobial(r) and r.get("ast_name")}

    pathogen = _pathogen(rec["micro"], rec["site_labs"], current_ast)
    antibiotics = _antibiotics(rx, rec["emar"], as_of, pathogen["isolates"])
    antibiotics["icu_inputs"] = icu_inputs(rec["ie_abx"], as_of)
    for iso in pathogen["isolates"]:
        iso.pop("all")
    severity = _severity(active, rec["chart"], rec["labs"], rec["extra_labs"])
    severity["pressor_inputs"] = icu_inputs(rec["ie_pressor"], as_of)
    safety = _safety(rec["labs"], rec["cr_past"], rec["notes"], subject_id, as_of,
                      p.get("age"), p.get("gender"), rec["allergy_list"])
    return {"header": _header(req, subject_id, as_of, p), "periods": PERIOD,
            "pathogen": pathogen, "antibiotics": antibiotics, "severity": severity, "safety": safety}


def _header(req: dict, subject_id: int, as_of: str, p: dict) -> dict:
    """기본 정보: 환자(성별, 나이, 체중), 입원일, 진료과, 병동, 기준 시점, 응급도, 의뢰과·의뢰의·수신 교수, 주진단(의뢰의 기재)."""
    return {"subject_id": subject_id, "gender": p.get("gender"), "age": p.get("age"), "weight": p.get("weight"),
            "admittime": p.get("admittime"), "dept": p.get("dept"), "ward": p.get("ward"), "as_of": as_of,
            "urgency": req.get("urgency"), "requesting_dept": req.get("requesting_dept"),
            "requester": req.get("requester"), "recipient": req.get("recipient"), "diagnosis": req.get("diagnosis")}


def _ast(name: str | None) -> str:
    """감수성 표기 비교용 (앞뒤 공백 제거, 대문자). 이름의 일부만 비교하지 않음."""
    return (name or "").strip().upper()


def _mic(r: dict) -> str:
    """MIC 원문 표기 (비교 기호 '=' 는 생략). 값이 없으면 빈 글자."""
    if r["dilution_value"] is None:
        return ""
    comp = (r["dilution_comparison"] or "").strip()
    return f"{'' if comp == '=' else comp}{r['dilution_value']:g}"


def _pathogen(micro: list[dict], site_labs: list[dict], current_ast: set) -> dict:
    """① 병원체 카드.

    - 균마다: 검체, 보고 시각, 비고(ESBL 등), 감수성 결과
      - 감수성 줄: 항생제·판정·MIC 가 같은 행끼리만 합침. 근거 행 번호(ids) 모두
      - 같은 항생제의 결과가 검체·집락마다 다르면 줄마다 출처(sources: 검체, 채취, 집락 번호). 어느 쪽이 맞는지 고르지 않음
      - current: 현재 항균제의 감수성 표기와 정확히 같은 항생제 결과
      - s: 판정 S / r: S 가 아닌 판정 전부 (R, I, P 등, 판정 값 원문 그대로)
    - 같은 검체가 동정되면 그 검체의 그람 염색·진행 중 행 제외. 감수성까지 나온 균이 있으면 예비 동정 제외
    - 상태: identified(동정) / gram(그람 염색만) / pending(진행 중) / none(기록 없음)
    - 채취 시각(collected): 시각이 없으면 채취일 'YYYY-MM-DD' (db.micro_collected)
    - 감염 부위 검체(혈액 밖)의 검사 추이
    """
    isolates: dict[str, dict] = {}
    identified_specimens = {r["micro_specimen_id"] for r in micro if r["org_name"]}
    others = []
    for r in micro:
        if r["org_name"]:
            iso = isolates.setdefault(r["org_name"], {"organism": r["org_name"], "notes": [], "specimens": {},
                                                       "reported": r["storetime"], "all": []})
            iso["specimens"][r["micro_specimen_id"]] = {"type": r["spec_type_desc"].strip(),
                                                        "collected": db.micro_collected(r)}
            iso["reported"] = max(iso["reported"], r["storetime"])
            if r["ab_name"]:
                # 결과(판정·MIC)가 같을 때만 한 줄로 합침. 검체·집락마다 결과가 다르면 줄을 나눔 (근거 행 번호는 모두)
                mic = _mic(r)
                src = {"type": r["spec_type_desc"].strip(), "collected": db.micro_collected(r), "isolate": r["isolate_num"]}
                same = next((a for a in iso["all"] if (a["ab"], a["interp"], a["mic"]) == (r["ab_name"], r["interpretation"], mic)), None)
                if same:
                    same["ids"].append(r["microevent_id"])
                    if src not in same["sources"]:
                        same["sources"].append(src)
                else:
                    iso["all"].append({"ab": r["ab_name"], "interp": r["interpretation"], "mic": mic,
                                       "ids": [r["microevent_id"]], "sources": [src]})
            elif r["comments"] and "SUSCEPTIBILITY TESTING PERFORMED" not in r["comments"]:
                note = r["comments"].rstrip(".")
                if note not in iso["notes"]:
                    iso["notes"].append(note)
        elif r["micro_specimen_id"] in identified_specimens:
            continue                             # 같은 검체가 동정됨 → 그람 염색, '진행 중' 행 제외
        else:
            others.append({"type": r["spec_type_desc"].strip(), "test": r["test_name"], "result": (r["comments"] or "").rstrip("."),
                           "collected": db.micro_collected(r), "reported": r["storetime"]})
    # 예비 동정(감수성 없음): 같은 검체에 감수성까지 나온 균이 있으면 최종 보고로 대체된 것으로 제외
    final_specs = {sid for iso in isolates.values() if iso["all"] for sid in iso["specimens"]}
    for name in [n for n, iso in isolates.items() if not iso["all"] and set(iso["specimens"]) <= final_specs]:
        del isolates[name]
    out = []
    for iso in isolates.values():
        # 출처(검체·채취·집락)는 같은 항생제에 결과가 둘 이상일 때만 남김 (나머지 줄은 짧게)
        n = Counter(a["ab"] for a in iso["all"])
        for a in iso["all"]:
            if n[a["ab"]] < 2:
                a["sources"] = []
        current = [a for a in iso["all"] if _ast(a["ab"]) in current_ast]
        s = [a for a in iso["all"] if a["interp"] == "S" and a not in current]
        r = [a for a in iso["all"] if a["interp"] != "S" and a not in current]
        out.append({"organism": iso["organism"], "notes": iso["notes"], "reported": iso["reported"],
                    "specimens": sorted(iso["specimens"].values(), key=lambda x: x["collected"]),
                    "current": current, "s": s[:5], "s_more": s[5:], "r": r, "all": iso["all"]})
    if out:
        status = "identified"
    elif any("gram" in (o["test"] or "").lower() for o in others):
        status = "gram"
    elif any("PENDING" in o["result"].upper() for o in others):
        status = "pending"
    else:
        status = "none"
    return {"status": status, "isolates": out, "others": others, "site_labs": _series(site_labs, with_fluid=True)}


def _antibiotics(rx: list[dict], emar: list[dict], as_of: str, isolates: list[dict]) -> dict:
    """② 항생제 카드.

    - 처방 단위(pharmacy_id)로 묶음. 한 처방의 구성 행(주약, 희석 수액, 첨가제)은 행마다 분류를 봄
      - 항균제(약품 마스터 분류) 행: 처방 하나에 한 줄 (항균제 행이 둘 이상이면 이름을 ' + ' 로 나란히 표기)
      - 현재(종료 없음)와 최근 종료로 구분
    - 분류가 있는 그 밖의 진행 중 처방 (항균제·승압제·비전신 항감염제가 아닌 것): 처방 단위(pharmacy_id)로 묶어
      이름·용량·경로·시작 시각을 others 에 (승압제는 제외, ③ 카드에 표시)
    - 분류 없는 처방(약품 코드 없음, 마스터에 없음, 분류 칸 빈 값): unclassified 에 이름과 시작 시각 (버리지 않음)
    - 그 밖의 항감염제 처방 (카드 역할 other_antiinfective: 국소·안과·비흡수 경구 등): 처방마다 이름·경로·시작·종료.
      감수성 결과와 잇지 않음 (판정 기준이 전신 투여 농도 기준)
    - 처방마다: 용량, 경로, 간격, 시작·종료, 투여 기록 (admin_info), 균별 감수성 결과 (susceptibility)
      - 약품 마스터의 감수성 표기(ast_name)와 정확히 같은 이름의 결과만, 균마다 판정 값·MIC 원문
      - 표기가 비어 있으면 ast_linked=False ('감수성 표기 연결 없음'), 표기는 있는데 결과가 없으면 빈 목록
    """
    def admin_info(pid) -> dict:
        """처방 하나의 병동 투약 기록(emar) 요약.

        - 연결: pharmacy_id 가 같은 기록만 (약 이름으로 잇지 않음. 번호 없는 기록은 어느 처방에도 붙지 않음)
        - 투여 횟수(Administered 기록 수), 첫·마지막 투여 시각, 마지막 투여에서 기준 시점까지 분,
          마지막 기록이 Not Given 이면 그 시각
        """
        rows = [e for e in emar if e["pharmacy_id"] is not None and e["pharmacy_id"] == pid]
        given = [e for e in rows if e["event_txt"] == "Administered"]
        last = rows[-1] if rows else None
        return {"doses": len(given), "first_admin": given[0]["charttime"] if given else None,
                "last_admin": given[-1]["charttime"] if given else None,
                "minutes_before": _minutes(given[-1]["charttime"], as_of) if given else None,
                "held": last["charttime"] if last and last["event_txt"] == "Not Given" else None}

    current, recent, unclassified = [], [], []
    orders: dict = {}                               # pharmacy_id → 항균제 행 (처방 순서 유지)
    local: dict = {}                                # pharmacy_id → 그 밖의 항감염제 (전신 아님)
    others: dict = {}                                # pharmacy_id → 그 밖의 분류 있는 진행 중 처방 이름
    for r in rx:
        if not r.get("drug_class"):
            unclassified.append({"drug": r["drug"], "start": r["starttime"], "stop": r["stoptime"]})
        elif r.get("card") == OTHER_ANTIINFECTIVE:
            x = local.setdefault(r["pharmacy_id"], {"drug": r["drug"], "route": r["route"],
                                                    "start": r["starttime"], "stop": r["stoptime"]})
            if r["drug"] not in x["drug"].split(" + "):
                x["drug"] += " + " + r["drug"]
        elif not is_antimicrobial(r):
            if r["stoptime"] is None and r.get("card") != PRESSOR:
                x = others.setdefault(r["pharmacy_id"], {"drug": r["drug"],
                                                          "dose": f"{r['dose_val_rx']} {r['dose_unit_rx']}",
                                                          "route": r["route"], "start": r["starttime"]})
                if r["drug"] not in x["drug"].split(" + "):
                    x["drug"] += " + " + r["drug"]
        else:
            orders.setdefault(r["pharmacy_id"], []).append(r)
    for pid, parts in orders.items():
        r = parts[0]
        asts = {_ast(x.get("ast_name")) for x in parts} - {""}
        sus = [{"organism": iso["organism"], "interp": a["interp"], "mic": a["mic"], "sources": a["sources"]}
               for iso in isolates for a in iso["all"] if _ast(a["ab"]) in asts]
        item = {"pharmacy_id": pid, "drug": " + ".join(x["drug"] for x in parts),
                "dose": " + ".join(f"{x['dose_val_rx']} {x['dose_unit_rx']}" for x in parts), "route": r["route"],
                "freq": _freq(r["doses_per_24_hrs"]), "start": r["starttime"], "stop": r["stoptime"],
                "ast_linked": bool(asts), "susceptibility": sus, **admin_info(pid)}
        (current if r["stoptime"] is None else recent).append(item)
    return {"current": current, "recent": recent, "others": list(others.values()), "unclassified": unclassified,
            "other_antiinfectives": list(local.values())}


def icu_inputs(rows: list[dict], as_of: str) -> list[dict]:
    """중환자실 주입 기록 → 항목 이름별 원문 목록.

    - 반환: [{label, rows: [{id, start, end, status, amount, unit, rate, rate_unit}]}]
    - 처방과 잇지 않고 따로 보임 (잇는 번호가 없음. 같은 투여가 병동 투약 기록에도 있을 수 있음)
    - 행을 세어 투여 횟수로 만들지 않음 (지속 주입은 용량을 바꿀 때마다 행이 생김). 시각과 상태를 원문 그대로
    - 끝난 시각이 기준 시점 뒤이면 end=None ('기준 시점까지 종료 기록 없음')
    """
    out: dict[str, dict] = {}
    for r in rows:
        g = out.setdefault(r["label"], {"label": r["label"], "rows": []})
        g["rows"].append({"id": r["inputevent_id"], "start": r["starttime"],
                          "end": r["endtime"] if r["endtime"] and r["endtime"] <= as_of else None,
                          "status": r["statusdescription"], "amount": r["amount"], "unit": r["amountuom"],
                          "rate": r["rate"], "rate_unit": r["rateuom"]})
    return list(out.values())


def _series(rows: list[dict], with_fluid: bool = False) -> list[dict]:
    """검사 행 → 검사 이름별 추이 ({label, unit, values: [{time, value, id}]}). with_fluid 면 이름에 검체 추가."""
    out: dict[str, dict] = {}
    for r in rows:
        name = f"{r['label']} ({r['fluid']})" if with_fluid else r["label"]
        s = out.setdefault(name, {"label": name, "unit": r["valueuom"], "values": []})
        s["values"].append({"time": r["charttime"], "value": r["valuenum"], "id": r["labevent_id"]})
    return list(out.values())


def _vitals_series(chart: list[dict]) -> list[dict]:
    """활력징후 추이 (검사 Series 와 같은 구조: {label, unit, values: [{time, value, id}]}).

    - 역할(VITALS)마다 하나. 같은 역할에 단위가 둘이면(섭씨·화씨) 단위별로 나눠 라벨에 단위를 붙임
    - 기록 순서(charttime) 그대로, 값을 거르거나 묶지 않음
    """
    by_role: dict[str, dict[str | None, list]] = {}
    for c in chart:
        role = VITALS[c["card"]]
        unit = (c["valueuom"] or "").strip() or None
        by_role.setdefault(role, {}).setdefault(unit, []).append(
            {"time": c["charttime"], "value": c["valuenum"], "id": c["chartevent_id"]})
    out = []
    for role in VITALS.values():
        units = by_role.get(role, {})
        multi = len(units) > 1
        for unit, values in units.items():
            label = VITAL_LABEL[role] + (f" ({unit})" if multi and unit else "")
            out.append({"label": label, "unit": unit, "values": values})
    return out


def _severity(active: list[dict], chart: list[dict], labs: list[dict], extra: list[dict]) -> dict:
    """③ 활력징후·검사 카드.

    - 승압제 처방 (약품 마스터 분류), 최근 활력징후, 기간 중 가장 낮은 수축기 혈압(최근 값과 다를 때만), 가장 높은 체온
    - 활력징후 칸: [{value, unit}] 목록 (같은 시각에 같은 역할의 항목이 여럿이면 모두. 단위는 기록 그대로)
    - 가장 높은 체온: 단위마다 따로 (섭씨와 화씨를 서로 비교하거나 바꾸지 않음) → [{value, unit, time}]
    - 활력징후 추이 (vitals_series): 역할별 기간 전체 값 (검사 추이와 같은 구조, _vitals_series)
    - 혈액 검사 추이 (WBC, CRP, Lactate), 추가 검사 추이
    - 기준값으로 거르지 않음
    """
    pressors = [{"drug": r["drug"], "dose": f"{r['dose_val_rx']} {r['dose_unit_rx']}", "start": r["starttime"]}
                for r in active if r.get("card") == PRESSOR]
    sets: dict[str, dict] = {}
    for c in chart:
        unit = (c["valueuom"] or "").strip()
        sets.setdefault(c["charttime"], {"time": c["charttime"]}).setdefault(VITALS[c["card"]], []).append(
            {"value": c["valuenum"], "unit": unit if unit != "None" else ""})
    times = sorted(sets)
    latest = sets[times[-1]] if times else None
    # 기간 중 가장 낮은 수축기 혈압, 가장 높은 체온 (기준값으로 거르지 않음)
    low = lambda s: min(x["value"] for x in s["sbp"] if x["value"] is not None)
    bps = [sets[t] for t in times if any(x["value"] is not None for x in sets[t].get("sbp", []))]
    lowest = min(bps, key=low) if bps else None
    tmax: dict[str, dict] = {}                       # 단위 → 가장 높은 값
    for t in times:
        for x in sets[t].get("temp", []):
            if x["value"] is not None and (x["unit"] not in tmax or x["value"] > tmax[x["unit"]]["value"]):
                tmax[x["unit"]] = {"value": x["value"], "unit": x["unit"], "time": t}
    base = [l for l in labs if l["label"] != "Creatinine"]
    series = sorted(_series(base), key=lambda s: BASE_LABS.index(s["label"]))
    return {"pressors": pressors, "vitals": latest,
            "lowest_bp": lowest if lowest and latest and lowest["time"] != latest["time"] else None,
            "tmax": list(tmax.values()), "vitals_series": _vitals_series(chart),
            "labs": series, "extra_labs": _series(extra)}


def _crcl(age: int | None, gender: str | None, w: dict | None, cr_value: float | None) -> float | None:
    """신기능 추정치 (Cockcroft-Gault 공식, mL/min).

    - 계산값일 뿐 정상·비정상 판단 없음 (기준값으로 거르거나 표시하지 않음)
    - 나이·성별(M/F)·체중·크레아티닌이 모두 있어야 계산. 체중 단위가 'kg' 가 아니면(파운드 등) 계산하지 않음
      (단위를 짐작하거나 바꾸지 않음. 크레아티닌 단위는 mg/dL 로 기록된다는 전제)
    - 실측 체중 그대로 씀 (비만·부종 등의 보정체중은 반영하지 않음)
    """
    if age is None or gender not in ("M", "F") or not w or not cr_value:
        return None
    if (w["valueuom"] or "").strip().lower() != "kg":
        return None
    return round((140 - age) * w["valuenum"] * (0.85 if gender == "F" else 1) / (72 * cr_value), 1)


def _safety(labs: list[dict], cr_past: list[dict], notes: list[dict], subject_id: int, as_of: str,
            age: int | None = None, gender: str | None = None, allergy_list: list[dict] | None = None) -> dict:
    """④ 신기능·체중·알레르기 카드.

    - 크레아티닌: 최근 값, 추이, 기저치 (과거 입원의 마지막 값, 없으면 현재 입원의 첫 값), 최근 값 / 기저치
    - 신기능 추정치 (crcl): Cockcroft-Gault 공식 계산값, 조건이 안 맞으면 None (_crcl)
    - 체중: 기준 시점까지 가장 최근 값
    - 알레르기: 경과기록·퇴원요약지 중 가장 최근 기록의 알레르기 줄 원문, 기록 종류, 작성 시각, 기록 ID
      (내용 해석 없음: 'none', 'no known' 이 들어 있어도 원문 그대로. 줄이 없으면 None)
    - 알레르기 목록: 구조화된 알레르기 기록 (상태 ALLERGY / NKA, 원인, 반응, 등록 시각). 행이 없으면 빈 목록
      (기록 글과 나란히 표시. 두 출처가 달라도 판단하지 않음)
    """
    cur = [{"time": l["charttime"], "value": l["valuenum"], "id": l["labevent_id"]}
           for l in labs if l["label"] == "Creatinine"]
    past = [{"time": l["charttime"], "value": l["valuenum"], "id": l["labevent_id"]} for l in cr_past]
    base = past[-1] if past else (cur[0] if cur else None)
    creat = None
    if cur:
        creat = {"latest": cur[-1], "baseline": base, "baseline_past": bool(past), "trend": cur,
                 "ratio": round(cur[-1]["value"] / base["value"], 1) if base and base["value"] else None}
    w = db._weight(subject_id, as_of)
    weight = {"value": db.weight_text(w), "time": w["charttime"]} if w else None
    crcl = _crcl(age, gender, w, creat["latest"]["value"] if creat else None)
    allergy = None
    for n in notes:                                   # storetime 순서 → 가장 최근 기록의 알레르기 줄
        if (m := RE_ALLERGY.search(n["text"] or "")):
            allergy = {"text": m.group(1).strip().rstrip("."), "kind": NOTE_KIND[n["source"]],
                       "time": n["charttime"], "source": n["note_id"]}
    listed = [{"status": a["status"], "allergen": a["allergen"], "reaction": a["reaction"],
               "entered": a["entered_time"]} for a in (allergy_list or [])]
    return {"creatinine": creat, "crcl": crcl, "weight": weight, "allergy": allergy, "allergy_list": listed}

