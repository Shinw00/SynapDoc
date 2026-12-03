"""시나리오별 EMR 데이터 확인 (LLM 없음).   python -m tests.test_scenarios

- 각 시나리오의 기준 시점으로 체크리스트 기본 조회 실행 후 확인
  - 정답 의뢰서의 값이 근거 원문에 있는지
  - 기준 시점 이후 기록이 보이지 않는지
  - 모든 근거 ID 가 검증 단계의 재조회(refetch)로 다시 찾아지는지
  - 카드 값이 시나리오 문서와 같은지, 카드에 DB 기록이 빠짐없이 들어갔는지
  - 수집한 근거와 재조회한 근거의 글이 같은지 (같은 ID 가 다른 행을 가리키지 않는지)
  - 처방 단위 묶음, 시각 없는 배양, 중환자실 주입 기록 (시험 DB 의 임시 사본·다른 기준 시점으로)
"""
import json
from pathlib import Path

import config
from nodes.collect import _default_args, update_checklist
from support import cards, db
from tools import EvidenceStore, Scope, run_tool

SCENARIOS = json.loads((Path(__file__).parent.parent / "support/test/scenarios.json").read_text(encoding="utf-8"))

# 2단계에서 LLM 이 더하는 항목 (기본 체크리스트에 없는 검사)
EXTRA = {
    "2-1": [("get_labs", {"names": ["Neutrophil"], "days": 7, "scope": "current"})],
    "2-2": [("get_labs", {"names": ["Neutrophil"], "days": 7, "scope": "current"})],
    "5": [("get_labs", {"names": ["Joint Fluid"], "days": 7, "scope": "current"})],
}

# (근거에 있어야 하는 글자, 기준 시점에서 보이면 안 되는 글자)
EXPECT = {
    "1": (["Sulfa", "16.8", "182", "1.5 mg/dL", "PIPERACILLIN/TAZO", "MEROPENEM", "ESBL", "3.2 x 2.8",
           "Sigmoid", "Temperature Celsius 38.5", "2181-05-16 10:00"],
          ["Meropenem 1 g", "discontinued"]),
    "2-1": (["Absolute Neutrophil Count 150", "White Blood Cells 0.4", "C-Reactive Protein 45", "Cefepime 2 g",
             "PENDING", "Temperature Celsius 39.2", "lymphoma"],
            ["KLEBSIELLA", "GRAM NEGATIVE", "Norepinephrine", "No acute cardiopulmonary"]),
    "2-2": (["KLEBSIELLA", "CRE", "COLISTIN", "TIGECYCLINE", "MEROPENEM", "Norepinephrine 0.1",
             "systolic 85", "diastolic 50", "drowsy", "2181-05-17 08:00"],
            []),
    "3": (["PSEUDOMONAS", "CEFTRIAXONE", "LEVOFLOXACIN", "CEFEPIME", "AMIKACIN", "15.8", "194", "Not Given",
           "Interval worsening", "COPD"],
          []),
    "4": (["MRSA", "OXACILLIN", "VANCOMYCIN", "LINEZOLID", "CENTRAL VENOUS CATHETER", "PERIPHERAL",
           "Creatinine 0.8", "removed", "Superior Vena Cava", "체중 78", "Temperature Celsius 39.0",
           "Aspiration pneumonia suspected", "Completed 6-day course", "2181-05-21 04:00",
           "중환자실 주입 기록: Ampicillin/Sulbactam (Unasyn) 1 dose", "Phenylephrine 0.96 mg, 속도 1 mcg/kg/min",
           "NaCl 0.9% 500 mL"],
          ["NaCl 0.9% 250 mL", "NaCl 0.9% 50 mL"]),       # 기준 시점 뒤 기록, 기준 시점 뒤 시작
    "5": (["EPIDERMIDIS", "CEFAZOLIN", "RIFAMPIN", "WBC (Joint Fluid) 65000", "Polys (Joint Fluid) 92",
           "CeFAZolin 1 g", "KNEE", "Codeine"],
          []),
}


def _card_summary(c: dict) -> dict:
    """카드 값 → 시나리오 문서와 대조하기 쉬운 형태로 축약."""
    p, a, sv, sf = c["pathogen"], c["antibiotics"], c["severity"], c["safety"]
    lab = lambda name: next((s["values"][-1]["value"] for s in sv["labs"] + sv["extra_labs"]
                             if name in s["label"]), None)
    return {
        "status": p["status"],
        "organisms": [i["organism"] for i in p["isolates"]],
        "current_R": [x["ab"] for i in p["isolates"] for x in i["current"] if x["interp"] == "R"],
        "site_labs": {s["label"]: s["values"][-1]["value"] for s in p["site_labs"]},
        "current": [(x["drug"], x["doses"], (x["last_admin"] or "")[5:16], x["held"] is not None) for x in a["current"]],
        "recent": [x["drug"] for x in a["recent"]],
        "pressor": [x["drug"] for x in sv["pressors"]],
        "lactate": lab("Lactate"), "anc": lab("Neutrophil"),
        "added": [s["label"] for s in sv["extra_labs"]],
        "cr": sf["creatinine"] and (sf["creatinine"]["latest"]["value"], sf["creatinine"]["baseline"]["value"],
                                    sf["creatinine"]["ratio"]),
        "allergy": (sf["allergy"] or {}).get("text"),
        "allergy_list": [(x["status"], x["allergen"]) for x in sf["allergy_list"]],
        "lowest_bp": sv["lowest_bp"] and (sv["lowest_bp"]["time"][5:16], sv["lowest_bp"]["sbp"][0]["value"],
                                          sv["lowest_bp"]["dbp"][0]["value"]),
        "icu_abx": [(g["label"], [x["id"] for x in g["rows"]]) for g in a["icu_inputs"]],
        "pressor_inputs": [(g["label"], [x["id"] for x in g["rows"]]) for g in sv["pressor_inputs"]],
    }


# 시나리오 문서(docs/scenario.md)의 값. 카드 값과 같아야 함
CARD_EXPECT = {
    "1": {"status": "identified", "organisms": ["ESCHERICHIA COLI"], "current_R": ["PIPERACILLIN/TAZO"],
          "current": [("Piperacillin-Tazobactam", 10, "05-16 10:00", False)], "recent": ["CeFAZolin"],
          "pressor": [], "lactate": 1.9, "cr": (1.5, 0.8, 1.9), "allergy": "Sulfa (Sulfonamide Antibiotics)"},
    "2-1": {"status": "pending", "organisms": [], "current": [("Cefepime", 1, "05-15 09:00", False)],
            "pressor": [], "anc": 150, "added": ["Absolute Neutrophil Count"], "cr": (0.7, 0.7, 1.0),
            "allergy": "no known drug allergies", "allergy_list": [("NKA", None)]},
    "2-2": {"status": "identified", "organisms": ["KLEBSIELLA PNEUMONIAE"], "current_R": ["CEFEPIME"],
            "current": [("Cefepime", 7, "05-17 08:00", False)], "pressor": ["Norepinephrine"],
            "lactate": 4.1, "anc": 80, "lowest_bp": ("05-17 03:30", 85, 50), "cr": (1.4, 0.7, 2.0)},
    "3": {"status": "identified", "organisms": ["PSEUDOMONAS AERUGINOSA"], "current_R": ["CEFTRIAXONE"],
          "current": [("CefTRIAXone", 5, "05-12 09:00", True)], "recent": ["Azithromycin"],
          "pressor": [], "cr": (1.0, 1.0, 1.0), "allergy": "no known drug allergies",
          "allergy_list": [("ALLERGY", "Penicillins")]},    # 두 출처가 다른 사례 (목표 2번)
    "4": {"status": "identified", "organisms": ["STAPHYLOCOCCUS AUREUS"], "current": [],
          "recent": ["Ampicillin-Sulbactam"], "pressor": [], "cr": (0.8, 0.9, 0.9),
          # 중환자실 주입 기록: 항균제 4행 (병동 투약 기록과 같은 시각). 승압제는 5/13 에 끝나 최근 3일 밖
          "icu_abx": [("Ampicillin/Sulbactam (Unasyn)", [5, 6, 7, 8])], "pressor_inputs": []},
    "5": {"status": "identified", "organisms": ["STAPHYLOCOCCUS EPIDERMIDIS"], "current_R": ["CEFAZOLIN"],
          "site_labs": {"WBC (Joint Fluid)": 65000, "Polys (Joint Fluid)": 92},
          "current": [("CeFAZolin", 27, "05-22 08:00", False)], "recent": ["CeFAZolin"],
          "allergy": "codeine (nausea, vomiting)"},
}


def _mic_text(r: dict) -> str:
    """MIC 원문 (카드 코드와 따로 씀): 비교 기호 '=' 생략, 값 없으면 빈 글자."""
    comp = (r["dilution_comparison"] or "").strip()
    return "" if r["dilution_value"] is None else f"{'' if comp == '=' else comp}{r['dilution_value']:g}"


def completeness(req: dict, c: dict, evidence: dict) -> list[str]:
    """카드와 DB 의 행 단위 대조 (카드 코드와 별도로 쓴 SQL 로 DB 재조회).

    - 배양 감수성, 음성·진행 중 검체, 항균제 처방과 투여 횟수, 기본·감염 부위 검사, 추가 검사, 최근 활력징후
    - 반환: 문제 목록 (빈 목록이면 통과)
    """
    sid, as_of = int(req["subject_id"]), db.normalize_time(req["as_of"])
    hadm = (db.current_admission(sid, as_of) or {}).get("hadm_id", -1)
    since = {k: db._since(as_of, d) for k, d in cards.PERIOD.items()}
    p, a, sv, sf = c["pathogen"], c["antibiotics"], c["severity"], c["safety"]
    problems = []

    # ① 배양: 감수성 결과 한 줄마다 그 균의 감수성 표에 같은 판정으로 존재
    # 채취 시각이 없으면 채취일 날짜로 비교 (같은 날 포함)
    micro = db._q("""SELECT * FROM microbiologyevents WHERE subject_id=? AND storetime IS NOT NULL
                     AND storetime<=? AND (charttime>=? OR (charttime IS NULL
                     AND date(chartdate) >= date(?)))""", (sid, as_of, since["micro"], since["micro"]))
    # 행 단위: 감수성 행마다 그 행 번호를 담은 카드 줄이 있고, 균·항생제·판정·MIC 가 DB 원문과 같음
    #   (같은 균·항생제의 결과가 검체·집락마다 다르면 각각 있어야 함. MIC 는 카드와 따로 원문에서 만듦)
    shown = {mid: (i["organism"], x["ab"], x["interp"], x["mic"]) for i in p["isolates"]
             for x in i["current"] + i["s"] + i["s_more"] + i["r"] for mid in x.get("ids", [])}
    for r in micro:
        if r["org_name"] and r["ab_name"]:
            mic = _mic_text(r)
            want = (r["org_name"], r["ab_name"], r["interpretation"], mic)
            if shown.get(r["microevent_id"]) != want:
                problems.append(f"감수성 누락: {r['org_name']} {r['ab_name']} {r['interpretation']} {mic} "
                                f"(micro:{r['microevent_id']}, 카드: {shown.get(r['microevent_id'])})")
    # 균이 나오지 않은 검체(음성, 진행 중)는 '그 외 배양'에 존재
    with_org = {r["micro_specimen_id"] for r in micro if r["org_name"]}
    others = {(o["type"], o["collected"]) for o in p["others"]}
    for r in micro:
        collected = r["charttime"] or str(r["chartdate"])[:10]
        if r["micro_specimen_id"] not in with_org and (r["spec_type_desc"].strip(), collected) not in others:
            problems.append(f"배양 누락: {r['spec_type_desc']} {r['charttime']} (micro:{r['microevent_id']})")

    # ② 항생제: 기간 안의 항균제 처방(약품 마스터 분류) 모두 존재, 투여 횟수 = 투여 기록 수
    rx = db._q("""SELECT p.*, d.drug_class, c.card FROM prescriptions p
                  LEFT JOIN d_drugs d ON d.formulary_drug_cd = p.formulary_drug_cd
                  LEFT JOIN d_drug_classes c ON c.drug_class = d.drug_class
                  WHERE p.hadm_id=? AND p.starttime<=? AND (p.stoptime IS NULL OR p.stoptime>=?)""",
               (hadm, as_of, since["abx"]))
    want = {r["pharmacy_id"] for r in rx if r["card"] == "antimicrobial"}
    got = {x["pharmacy_id"]: x for x in a["current"] + a["recent"]}
    if want != set(got):
        problems.append(f"항생제 처방 불일치: DB {sorted(want)} / 카드 {sorted(got)}")
    # 처방 하나에 행이 여럿일 수 있음 → 처방마다 항균제 행의 감수성 표기 집합
    ast: dict[int, set] = {}
    for r in db._q("""SELECT p.pharmacy_id, d.ast_name FROM prescriptions p
                      JOIN d_drugs d ON d.formulary_drug_cd = p.formulary_drug_cd
                      JOIN d_drug_classes c ON c.drug_class = d.drug_class
                      WHERE p.hadm_id=? AND c.card='antimicrobial' AND d.ast_name IS NOT NULL""", (hadm,)):
        ast.setdefault(r["pharmacy_id"], set()).add(r["ast_name"].strip().upper())
    for pid, x in got.items():
        # 균·판정·MIC 단위 (검체·집락마다 결과가 다르면 각각 한 줄)
        want_sus = sorted({(r["org_name"], r["interpretation"], _mic_text(r)) for r in micro
                           if r["ab_name"] and r["ab_name"].upper() in ast.get(pid, set())})
        if sorted((s["organism"], s["interp"], s["mic"]) for s in x["susceptibility"]) != want_sus:
            problems.append(f"감수성 연결 불일치: {x['drug']} DB {want_sus}")
        n = db._q("""SELECT count(*) n FROM emar WHERE pharmacy_id=? AND COALESCE(storetime, charttime)<=?
                     AND event_txt='Administered'""",
                  (pid, as_of))[0]["n"]
        if n != x["doses"]:
            problems.append(f"투여 횟수 불일치: {x['drug']} DB {n}회 / 카드 {x['doses']}회")
    pressors = sorted(r["drug"] for r in rx if (r["stoptime"] is None or r["stoptime"] > as_of)
                      and r["card"] == "pressor")
    if pressors != sorted(x["drug"] for x in sv["pressors"]):
        problems.append(f"승압제 처방 불일치: DB {pressors}")
    # 중환자실 주입 기록: 카드 역할이 항균제·승압제인 항목의 행 모두 존재 (기준 시점: 기록 시각과 시작 시각)
    for card, key, group in (("antimicrobial", "abx", a["icu_inputs"]), ("pressor", "vitals", sv["pressor_inputs"])):
        want_ie = {r["inputevent_id"] for r in db._q("""SELECT i.inputevent_id FROM inputevents i
            JOIN d_items d ON d.itemid = i.itemid WHERE i.subject_id=? AND i.hadm_id=? AND d.card=?
            AND COALESCE(i.storetime, i.starttime)<=? AND i.starttime<=?
            AND (i.endtime IS NULL OR i.endtime>=?)""", (sid, hadm, card, as_of, as_of, since[key]))}
        got_ie = {x["id"] for g in group for x in g["rows"]}
        if want_ie != got_ie:
            problems.append(f"중환자실 주입 기록 불일치 ({card}): DB {sorted(want_ie)} / 카드 {sorted(got_ie)}")
    # 알레르기 목록: 기준 시점에 유효한 행 모두 존재
    alg = db._q("""SELECT status, allergen FROM allergies WHERE subject_id=? AND entered_time<=?
                   AND (resolved_time IS NULL OR resolved_time>?) ORDER BY entered_time""", (sid, as_of, as_of))
    if [(r["status"], r["allergen"]) for r in alg] != [(x["status"], x["allergen"]) for x in sf["allergy_list"]]:
        problems.append(f"알레르기 목록 불일치: DB {[(r['status'], r['allergen']) for r in alg]}")
    # 분류 없는 처방: 버려지지 않고 '분류 없는 처방'에 모두 존재
    nocls = sorted(r["drug"] for r in rx if not r["drug_class"])
    if nocls != sorted(x["drug"] for x in a["unclassified"]):
        problems.append(f"분류 없는 처방 불일치: DB {nocls}")

    # ③④ 검사: 기간 안의 기본 혈액 검사, 감염 부위 검체 검사 값 모두 존재
    def lab_ids(where, params):
        """카드 검사 추이(series)에 들어 있는 검사 행 ID 집합."""
        return {r["labevent_id"] for r in db._q(
            f"""SELECT l.labevent_id FROM labevents l JOIN d_labitems d ON d.itemid=l.itemid
                WHERE l.subject_id=? AND l.storetime<=? AND {where}""", (sid, as_of, *params))}
    base = lab_ids("l.hadm_id=? AND l.charttime>=? AND d.fluid='Blood' AND d.label IN (?,?,?,?)",
                   (hadm, since["labs"], *cards.BASE_LABS, "Creatinine"))
    shown_base = {v["id"] for s in sv["labs"] for v in s["values"]} | \
                 {v["id"] for v in (sf["creatinine"] or {}).get("trend", [])}
    if base != shown_base:
        problems.append(f"혈액 검사 불일치: 빠짐 {sorted(base - shown_base)}, 더 있음 {sorted(shown_base - base)}")
    site = lab_ids("l.hadm_id=? AND l.charttime>=? AND d.fluid<>'Blood'", (hadm, since["labs"]))
    shown_site = {v["id"] for s in p["site_labs"] for v in s["values"]}
    if site != shown_site:
        problems.append(f"감염 부위 검사 불일치: 빠짐 {sorted(site - shown_site)}, 더 있음 {sorted(shown_site - site)}")
    past = db._q("""SELECT l.labevent_id FROM labevents l JOIN d_labitems d ON d.itemid=l.itemid
                    WHERE l.subject_id=? AND l.storetime<=? AND (l.hadm_id IS NULL OR l.hadm_id<>?)
                    AND d.fluid='Blood' AND d.label='Creatinine' ORDER BY l.charttime""", (sid, as_of, hadm))
    if past and sf["creatinine"] and sf["creatinine"]["baseline"]["id"] != past[-1]["labevent_id"]:
        problems.append("Creatinine 기저치가 과거 입원의 마지막 값이 아님")
    # 추가 검사는 에이전트가 실제로 조회한 혈액 검사만
    extra = {v["id"] for s in sv["extra_labs"] for v in s["values"]}
    if not extra <= {int(i.split(":")[1]) for i in evidence if i.startswith("lab:")}:
        problems.append("추가 검사에 에이전트가 조회하지 않은 값이 있음")

    # ③ 활력징후: 가장 최근 측정 시각과 값 일치 (마스터의 카드 역할로 고른 항목, 같은 역할의 값은 모두, 단위 포함)
    latest = db._q("""SELECT c.charttime, c.valuenum, c.valueuom, d.card FROM chartevents c JOIN d_items d ON d.itemid=c.itemid
                      WHERE c.subject_id=? AND c.storetime<=? AND c.charttime>=? AND d.card IN ({})
                      ORDER BY c.charttime DESC""".format(",".join("?" * len(cards.VITALS))),
                   (sid, as_of, since["vitals"], *cards.VITALS))
    if latest:
        t = latest[0]["charttime"]
        want_v: dict = {}
        for r in latest:
            if r["charttime"] == t:
                want_v.setdefault(cards.VITALS[r["card"]], []).append((r["valuenum"], r["valueuom"] or ""))
        want_v = {k: sorted(v) for k, v in want_v.items()}
        got_v = {k: sorted((x["value"], x["unit"]) for x in v) for k, v in (sv["vitals"] or {}).items() if k != "time"}
        if (sv["vitals"] or {}).get("time") != t or want_v != got_v:
            problems.append(f"활력징후 불일치: DB {t} {want_v} / 카드 {sv['vitals']}")
    elif sv["vitals"]:
        problems.append("DB 에 없는 활력징후가 카드에 있음")
    return problems


def collect_all(key: str, req: dict) -> tuple[Scope, EvidenceStore, list[dict]]:
    """체크리스트 기본 조회와 시나리오별 추가 조회 실행. 반환 (Scope, EvidenceStore, 갱신된 체크리스트)."""
    scope, store = Scope(req["subject_id"], db.normalize_time(req["as_of"])), EvidenceStore()
    for item in config.CHECKLIST:
        run_tool(item["tool"], _default_args(item), scope, store)
    for name, args in EXTRA.get(key, []):
        run_tool(name, args, scope, store)
    return scope, store, update_checklist(config.CHECKLIST, store)


def master_check() -> list[str]:
    """규칙용 시나리오 환자의 모든 처방에 약품 코드와 분류가 있는 약품 마스터 행이 있는지.

    - 대상: scenarios.json 의 환자만 (평가 전용 환자 H2 는 일부러 약품 코드가 빈 처방을 가짐)
    - 반환: 문제 목록 (빈 목록이면 통과)
    """
    sids = sorted({int(r["subject_id"]) for r in SCENARIOS.values()})
    rows = db._q(f"""SELECT p.pharmacy_id, p.drug, p.formulary_drug_cd, d.drug_class FROM prescriptions p
                     LEFT JOIN d_drugs d ON d.formulary_drug_cd = p.formulary_drug_cd
                     WHERE p.subject_id IN ({",".join("?" * len(sids))})""", tuple(sids))
    gaps = [f"rx:{r['pharmacy_id']} {r['drug']}: " + ("약품 코드 없음" if not r["formulary_drug_cd"]
            else "마스터 분류 없음") for r in rows if not r["drug_class"]]
    roles = {r["card"] for r in db._q("SELECT card FROM d_drug_classes WHERE card IS NOT NULL")}
    gaps += [f"분류 마스터에 카드 역할 '{x}' 없음" for x in (cards.ANTIMICROBIAL, cards.PRESSOR) if x not in roles]
    return gaps


def card_rules() -> None:
    """카드 규칙 확인 (DB 데이터에 없는 경우).

    - 알레르기 줄: 'none', 'no known' 이 들어 있어도 원문 그대로, 첫 마침표에서 자르지 않음, 한글 머리말,
      머리말 다음이 빈 줄이면 읽지 않음
    - 약품 마스터에 분류 없는 처방: 버리지 않고 unclassified 에 표시
    - 처방 ↔ 감수성 결과: 감수성 표기와 정확히 같은 이름만 (단독제·복합제 구분), 균별 표시, R·S 외 판정 유지
    """
    def note(text):
        return [{"note_id": "n1", "source": "progress_notes", "charttime": "2181-05-14 09:00:00",
                 "storetime": "2181-05-14 09:10:00", "text": text}]
    for text, want in [("Allergies: Penicillins (rash), none other known", "Penicillins (rash), none other known"),
                       ("Allergies: Sulfa. Hx none", "Sulfa. Hx none"),
                       ("알레르기: 페니실린", "페니실린")]:
        got = cards._safety([], [], note(text), 0, "2181-05-15 00:00:00")["allergy"]
        assert got and got["text"] == want and got["kind"] == "경과기록", (text, got)
    assert cards._safety([], [], note("PMH: hypertension."), 0, "2181-05-15 00:00:00")["allergy"] is None
    # 머리말 다음이 빈 줄 → 다른 항목(Attending)을 알레르기로 읽지 않음
    assert cards._safety([], [], note("Allergies:\n\nAttending: Dr. X"), 0, "2181-05-15 00:00:00")["allergy"] is None
    # 머리말 바로 다음 줄의 내용은 읽음 (MIMIC 퇴원요약지 형식)
    got = cards._safety([], [], note("Allergies:\nSulfa (Sulfonamide Antibiotics)\n"), 0, "2181-05-15 00:00:00")
    assert got["allergy"]["text"] == "Sulfa (Sulfonamide Antibiotics)", got
    rx = [{"pharmacy_id": 1, "drug": "Fosfomycin", "drug_class": None, "card": None, "starttime": "2181-05-14 09:00:00",
           "stoptime": None, "dose_val_rx": "3", "dose_unit_rx": "g", "route": "PO", "doses_per_24_hrs": 1}]
    a = cards._antibiotics(rx, [], "2181-05-15 00:00:00", [])
    assert [x["drug"] for x in a["unclassified"]] == ["Fosfomycin"] and not a["current"], a

    # 처방 ↔ 감수성 결과 연결: 약품 마스터의 감수성 표기와 정확히 같은 이름만, 균별로, 판정 값 원문
    ids = iter(range(1, 1000))

    def micro(org, ab, interp, val, spec=None, isolate=1):
        return {"microevent_id": next(ids), "isolate_num": isolate,
                "org_name": org, "micro_specimen_id": spec or (1 if org.startswith("E") else 2), "spec_type_desc": "BLOOD CULTURE",
                "charttime": "2181-05-13 09:00:00", "storetime": "2181-05-14 09:00:00", "ab_name": ab,
                "interpretation": interp, "dilution_comparison": "=", "dilution_value": val, "comments": None,
                "test_name": "Blood Culture, Routine"}
    rows = [micro("ESCHERICHIA COLI", "AMPICILLIN", "R", 32), micro("ESCHERICHIA COLI", "AMPICILLIN/SULBACTAM", "S", 8),
            micro("ESCHERICHIA COLI", "CEFTAZIDIME", "I", 8),
            micro("KLEBSIELLA PNEUMONIAE", "AMPICILLIN/SULBACTAM", "R", 32)]
    abx = {**rx[0], "drug": "Ampicillin-Sulbactam", "drug_class": "항균제", "card": "antimicrobial",
           "ast_name": "AMPICILLIN/SULBACTAM"}
    path = cards._pathogen(rows, [], {cards._ast(abx["ast_name"])})
    got = cards._antibiotics([abx], [], "2181-05-15 00:00:00", path["isolates"])["current"][0]["susceptibility"]
    assert [(s["organism"], s["interp"]) for s in got] == [("ESCHERICHIA COLI", "S"), ("KLEBSIELLA PNEUMONIAE", "R")], got
    ec = path["isolates"][0]
    assert [x["ab"] for x in ec["current"]] == ["AMPICILLIN/SULBACTAM"], ec["current"]       # AMPICILLIN 단독은 붙지 않음
    assert ("CEFTAZIDIME", "I") in [(x["ab"], x["interp"]) for x in ec["r"]], ec["r"]        # I 판정 유지
    nolink = cards._antibiotics([{**abx, "ast_name": None}], [], "2181-05-15 00:00:00", path["isolates"])["current"][0]
    assert nolink["ast_linked"] is False and nolink["susceptibility"] == [], nolink

    # 같은 균·같은 항생제의 결과가 검체·집락마다 다를 때 (MIMIC 구조: 검체 × 집락 × 항생제마다 한 행)
    pa = "PSEUDOMONAS AERUGINOSA"
    rows = [micro(pa, "GENTAMICIN", "S", 1, spec=7, isolate=1), micro(pa, "GENTAMICIN", "R", 16, spec=7, isolate=2),
            micro(pa, "MEROPENEM", "S", 1, spec=7, isolate=1), micro(pa, "MEROPENEM", "S", 1, spec=8, isolate=1),
            micro(pa, "CEFEPIME", "S", 2, spec=7, isolate=1), micro(pa, "CEFEPIME", "S", 8, spec=7, isolate=2)]
    iso = cards._pathogen(rows, [], set())["isolates"][0]
    lines = iso["s"] + iso["s_more"] + iso["r"]
    gen = sorted((x["interp"], x["mic"], [s["isolate"] for s in x["sources"]]) for x in lines if x["ab"] == "GENTAMICIN")
    assert gen == [("R", "16", [2]), ("S", "1", [1])], gen                     # 집락 2 의 R 이 사라지지 않음
    mer = [x for x in lines if x["ab"] == "MEROPENEM"]
    assert len(mer) == 1 and sorted(mer[0]["ids"]) == [rows[2]["microevent_id"], rows[3]["microevent_id"]] \
        and mer[0]["sources"] == [], mer                                       # 결과가 같으면 한 줄, 출처 없음, 행 번호는 둘 다
    assert sorted(x["mic"] for x in lines if x["ab"] == "CEFEPIME") == ["2", "8"]    # 판정이 같아도 MIC 가 다르면 둘 다
    assert sorted(i for x in lines for i in x["ids"]) == sorted(r["microevent_id"] for r in rows)   # 모든 행이 어딘가에

    # 활력징후: 근거 조회(db.vitals)와 카드 ③ 이 같은 역할 목록 (중환자실 chartevents 전체를 근거로 넣지 않음)
    assert set(cards.VITALS) == set(db.VITAL_CARDS), (set(cards.VITALS) ^ set(db.VITAL_CARDS))

    # 활력징후 (시나리오 밖, MIMIC 실제 모습): 같은 시각에 섭씨·화씨 체온이 함께 있으면 둘 다, 단위 그대로.
    # 가장 높은 체온은 단위마다 따로 (101.5 °F 와 38.9 °C 를 서로 비교하지 않음)
    chart = [{"chartevent_id": 1, "charttime": "2180-01-01 08:00:00", "card": "temperature", "valuenum": 38.9, "valueuom": "°C"},
             {"chartevent_id": 2, "charttime": "2180-01-01 08:00:00", "card": "temperature", "valuenum": 101.5, "valueuom": "°F"},
             {"chartevent_id": 3, "charttime": "2180-01-01 12:00:00", "card": "temperature", "valuenum": 99.1, "valueuom": "°F"},
             {"chartevent_id": 4, "charttime": "2180-01-01 12:00:00", "card": "bp_systolic", "valuenum": 92, "valueuom": "mmHg"},
             {"chartevent_id": 5, "charttime": "2180-01-01 12:00:00", "card": "heart_rate", "valuenum": 101, "valueuom": None}]
    sv = cards._severity([], chart, [], [])
    assert sv["vitals"]["temp"] == [{"value": 99.1, "unit": "°F"}], sv["vitals"]
    assert sv["vitals"]["hr"] == [{"value": 101, "unit": ""}], sv["vitals"]                  # 단위 없으면 빈 글자
    assert sorted((x["unit"], x["value"]) for x in sv["tmax"]) == [("°C", 38.9), ("°F", 101.5)], sv["tmax"]
    # 활력징후 추이: 역할·단위마다 Series 하나 (같은 역할에 단위가 둘이면 라벨에 단위를 붙여 나눔)
    temp_series = {s["label"]: s for s in sv["vitals_series"] if s["label"].startswith("체온")}
    assert set(temp_series) == {"체온 (°C)", "체온 (°F)"}, temp_series                        # 단위 둘 → 라벨로 구분
    assert [v["value"] for v in temp_series["체온 (°F)"]["values"]] == [101.5, 99.1]
    hr = next(s for s in sv["vitals_series"] if s["label"] == "맥박")                         # 단위 하나면 라벨에 안 붙음
    assert hr["values"] == [{"time": "2180-01-01 12:00:00", "value": 101, "id": 5}]
    # 체중 표기: 단위가 비면 단위를 짐작하지 않고 항목 이름 (MIMIC 'Admission Weight (lbs.)' 는 valueuom 이 빔)
    assert db.weight_text({"valuenum": 170.3, "valueuom": None, "label": "Admission Weight (lbs.)"}) \
        == "170.3 (Admission Weight (lbs.))"
    assert db.weight_text({"valuenum": 82.2, "valueuom": "kg", "label": "Daily Weight"}) == "82.2 kg"
    # 발송본 표기: 새 구조와 옛 저장본(숫자 하나) 모두
    import render
    assert render._vital({"temp": [{"value": 38.9, "unit": "°C"}, {"value": 101.5, "unit": "°F"}]}, "temp") \
        == "38.9 °C / 101.5 °F"
    assert render._vital({"spo2": 97}, "spo2", old_suffix="%") == "97%"
    assert render._tmax({"value": 38.2, "time": "2180-01-01 08:00:00"}) == "38.2 (1/1 08:00)"

    # LLM 입력 크기 상한: 넘으면 보내기 전에 멈춤, 넘지 않으면 통과 (네트워크 없이 콜백만)
    import os
    import llm
    from langchain_core.messages import HumanMessage
    os.environ["LLM_MAX_PROMPT_CHARS"] = "10"
    try:
        llm._SizeGuard().on_chat_model_start({}, [[HumanMessage("x" * 11)]])
        raise AssertionError("상한 초과인데 멈추지 않음")
    except llm.PromptTooLarge:
        pass
    llm._SizeGuard().on_chat_model_start({}, [[HumanMessage("x" * 10)]])
    del os.environ["LLM_MAX_PROMPT_CHARS"]

    # 그 밖의 항감염제 (전신 아님): 처방마다 한 줄로 보이고, 현재 항균제·감수성과 섞이지 않음
    local = {**rx[0], "pharmacy_id": 9, "drug": "Vancomycin Oral Liquid", "drug_class": "항감염제(전신 아님)",
             "card": cards.OTHER_ANTIINFECTIVE, "ast_name": "VANCOMYCIN", "route": "PO/NG"}
    got = cards._antibiotics([local, {**local, "drug": "Sterile Water"}], [], "2181-05-15 00:00:00", [])
    assert not got["current"] and got["other_antiinfectives"] == [
        {"drug": "Vancomycin Oral Liquid + Sterile Water", "route": "PO/NG", "start": local["starttime"], "stop": None}], got
    import render
    base = cards.build_cards({"request": {"subject_id": 90000001, "as_of": "2181-05-16 11:30:00"}, "evidence": {}})
    blk = render.card_blocks({**base, "antibiotics": {**got, "icu_inputs": []}})
    assert any("그 밖의 항감염제 처방" in ln for ln in blk[1][1]) and \
        any("Vancomycin Oral Liquid" in ln for ln in blk[1][1]), blk[1]


def late_entry_rules() -> None:
    """기준 시점 뒤에 입력된 기록은 근거·카드에 없음 (시험 DB 의 임시 사본에 반례 행을 넣어 확인).

    - 투여 기록: 투여 시각은 기준 시점 전, 입력 시각(storetime)은 기준 시점 뒤
    - 수술·시술: 기록 시각이 기준 시점 뒤면 제외, 기록 시각이 없고 시행일이 기준 시점과 같은 날이면 제외
    """
    import os
    import shutil
    import sqlite3
    import tempfile
    req = SCENARIOS["1"]
    as_of = db.normalize_time(req["as_of"])
    tmp = Path(tempfile.mkdtemp()) / "late.sqlite"
    shutil.copy(db._db_path(), tmp)
    con = sqlite3.connect(tmp)
    con.execute("""INSERT INTO emar (subject_id, hadm_id, emar_id, emar_seq, poe_id, pharmacy_id, enter_provider_id,
                   charttime, medication, event_txt, scheduletime, storetime)
                   VALUES (90000001, 90100001, 'LATE-1', 99, NULL, 5005, NULL, '2181-05-16 11:00:00',
                   'Piperacillin-Tazobactam', 'Administered', NULL, '2181-05-16 12:00:00')""")
    con.execute("UPDATE procedures_icd SET storetime=NULL WHERE hadm_id=90100001 AND seq_num=1")   # 결장절제술 5/10
    con.commit()
    con.close()
    before = os.environ.get("EMR_DB_PATH")
    os.environ["EMR_DB_PATH"] = str(tmp)
    try:
        ids = [e["id"] for e in db.administrations(90000001, as_of)]
        doses = [x["doses"] for x in cards.build_cards({"request": req})["antibiotics"]["current"]]
        assert "emar:LATE-1" not in ids, ids
        assert db.refetch("emar:LATE-1", 90000001, as_of) is None
        assert doses == [10], doses                                   # 늦게 입력된 1회는 세지 않음
        procs = lambda at: [e["id"] for e in db.procedures(90000001, at)]
        assert "proc:90100001-1" not in procs("2181-05-10 23:00:00")   # 기록 시각 없음 + 같은 날 → 제외
        assert "proc:90100001-1" in procs("2181-05-11 00:00:00")       # 다음 날부터 보임
        assert not [x for x in (db.patient_summary(90000001, "2181-05-10 23:00:00") or {}).get("procedures", [])]
    finally:
        if before is None:
            os.environ.pop("EMR_DB_PATH", None)
        else:
            os.environ["EMR_DB_PATH"] = before


def _with_temp_db(sql: list[str], check) -> None:
    """시험 DB 의 임시 사본에 sql 을 실행한 뒤 check() 실행 (EMR_DB_PATH 를 잠시 바꿈)."""
    import os
    import shutil
    import sqlite3
    import tempfile
    tmp = Path(tempfile.mkdtemp()) / "tmp.sqlite"
    shutil.copy(db._db_path(), tmp)
    con = sqlite3.connect(tmp)
    for s in sql:
        con.execute(s)
    con.commit()
    con.close()
    before = os.environ.get("EMR_DB_PATH")
    os.environ["EMR_DB_PATH"] = str(tmp)
    try:
        check()
    finally:
        if before is None:
            os.environ.pop("EMR_DB_PATH", None)
        else:
            os.environ["EMR_DB_PATH"] = before


def order_and_micro_rules() -> None:
    """처방 묶음과 시각 없는 배양 (환자 1, 시나리오 1 기준 시점, 임시 사본).

    - 처방 하나가 여러 행 (MIMIC: 주약 + 희석 수액 BASE): 근거 하나에 두 행, 수집본 = 재조회, 카드 한 줄, 투여 횟수 그대로
      수액(약품 마스터에 없음)은 '분류 없는 처방'에 남음
    - 처방 번호 없는 투여 기록은 약 이름이 같아도 처방에 잇지 않음
    - 채취 시각이 없는 배양: 채취일이 기간 시작일과 같은 날이면 포함, 전날이면 제외. 날짜만 표시, 누락 검사 통과
    """
    req = SCENARIOS["1"]
    as_of = db.normalize_time(req["as_of"])                      # 2181-05-16 11:30 → 배양 기간 시작 5/2 11:30
    sql = [
        """INSERT INTO prescriptions (rx_row_id, subject_id, hadm_id, pharmacy_id, poe_id, starttime, stoptime,
           drug_type, drug, formulary_drug_cd, dose_val_rx, dose_unit_rx, route)
           SELECT 9001, subject_id, hadm_id, pharmacy_id, poe_id, starttime, stoptime, 'BASE', 'Bag', 'BAG',
           '100', 'mL', route FROM prescriptions WHERE pharmacy_id=5005""",
        """INSERT INTO emar (subject_id, hadm_id, emar_id, pharmacy_id, charttime, medication, event_txt, storetime)
           VALUES (90000001, 90100001, 'NOPID-1', NULL, '2181-05-16 06:00:00', 'Piperacillin-Tazobactam',
           'Administered', '2181-05-16 06:05:00')""",
        """INSERT INTO microbiologyevents (microevent_id, subject_id, hadm_id, micro_specimen_id, chartdate, charttime,
           spec_type_desc, storetime, test_name, comments)
           VALUES (999901, 90000001, 90100001, 999901, '2181-05-02 00:00:00', NULL, 'URINE',
           '2181-05-04 10:00:00', 'URINE CULTURE', 'NO GROWTH.')""",
        """INSERT INTO microbiologyevents (microevent_id, subject_id, hadm_id, micro_specimen_id, chartdate, charttime,
           spec_type_desc, storetime, test_name, comments)
           VALUES (999902, 90000001, 90100001, 999902, '2181-05-01 00:00:00', NULL, 'URINE',
           '2181-05-03 10:00:00', 'URINE CULTURE', 'NO GROWTH.')""",
    ]

    def check():
        rx = [e for e in db.prescriptions(90000001, as_of) if e["id"] == "rx:5005"]
        assert len(rx) == 1 and "Piperacillin-Tazobactam" in rx[0]["text"] and "Bag 100 mL" in rx[0]["text"], rx
        assert db.refetch("rx:5005", 90000001, as_of)["text"] == rx[0]["text"]
        c = cards.build_cards({"request": req})
        a = c["antibiotics"]
        assert [(x["drug"], x["doses"]) for x in a["current"]] == [("Piperacillin-Tazobactam", 10)], a["current"]
        assert "Bag" in [x["drug"] for x in a["unclassified"]], a["unclassified"]
        others = [(o["type"], o["collected"]) for o in c["pathogen"]["others"]]
        assert ("URINE", "2181-05-02") in others and ("URINE", "2181-05-01") not in others, others
        ids = {e["id"]: e for e in db.microbiology(90000001, as_of)}
        assert "micro:999901" in ids and "micro:999902" not in ids
        assert "채취 2181-05-02 (시각 기록 없음)" in ids["micro:999901"]["text"], ids["micro:999901"]["text"]
        assert db.refetch("micro:999901", 90000001, as_of) is not None
        gaps = completeness(req, c, {})
        assert not gaps, gaps
    _with_temp_db(sql, check)


def icu_input_rules() -> None:
    """중환자실 주입 기록 (환자 4, 시험 DB 그대로, 다른 기준 시점).

    - 5/12 08:00: 승압제 주입 2행 (02:00, 06:00 시작). 06:00 행은 10:00 에 끝나므로 종료 시각 숨김
    - 5/12 12:00: 5/13 06:05 에 기록된 중지 행은 안 보임 (기록 시각 기준)
    - 5/26 09:00: 기준 시점 뒤 기록(09:30), 기준 시점 뒤 시작(10:00, 미리 기록) 행은 근거·재조회에 없음
    - 근거 글의 종료 표기, 발송본 글 (옛 저장본은 '(옛 저장본에는 없음)', 활력징후 추이·신기능 추정치도 같은 표시)
    """
    import render
    req = SCENARIOS["4"]
    early = {**req, "as_of": "2181-05-12 08:00:00"}
    c = cards.build_cards({"request": early})
    got = [(g["label"], [(x["id"], x["end"]) for x in g["rows"]]) for g in c["severity"]["pressor_inputs"]]
    assert got == [("Phenylephrine", [(1, "2181-05-12 06:00:00"), (2, None)])], got
    assert not completeness(early, c, {}), completeness(early, c, {})
    ev = {e["id"]: e for e in db.administrations(90000004, "2181-05-12 08:00:00")}
    assert "기준 시점까지 종료 기록 없음" in ev["ie:2"]["text"] and "상태 ChangeDose/Rate" in ev["ie:2"]["text"], ev["ie:2"]
    noon = cards.build_cards({"request": {**req, "as_of": "2181-05-12 12:00:00"}})
    assert [x["id"] for g in noon["severity"]["pressor_inputs"] for x in g["rows"]] == [1, 2, 3]
    as_of = db.normalize_time(req["as_of"])
    ids = [e["id"] for e in db.administrations(90000004, as_of)]
    assert "ie:9" in ids and "ie:10" not in ids and "ie:11" not in ids, ids
    assert db.refetch("ie:10", 90000004, as_of) is None and db.refetch("ie:11", 90000004, as_of) is None
    # 발송본: 화면과 같은 줄, 옛 저장본(칸 없음)은 그렇게 표시
    lines = [x for _, block in render.card_blocks(cards.build_cards({"request": req})) for x in block]
    assert "중환자실 주입 기록 (처방과 따로 기록됨):" in lines, lines
    assert any(x.startswith("  Ampicillin/Sulbactam (Unasyn): 5/15 10:00~5/15 10:30 FinishedRunning 1 dose")
               for x in lines), lines
    assert "중환자실 승압제 주입 기록 없음 (최근 3일)" in lines, lines
    old = cards.build_cards({"request": req})
    old["antibiotics"].pop("icu_inputs")
    old["severity"].pop("pressor_inputs")
    old["severity"].pop("vitals_series")
    old["safety"].pop("crcl")
    lines = [x for _, block in render.card_blocks(old) for x in block]
    assert "중환자실 주입 기록: (옛 저장본에는 없음)" in lines and "중환자실 승압제 주입 기록: (옛 저장본에는 없음)" in lines
    assert "활력징후 추이: (옛 저장본에는 없음)" in lines, lines
    assert "신기능 추정치 (Cockcroft-Gault): (옛 저장본에는 없음)" in lines, lines


def main():
    """시나리오마다 근거 값, 시점, 재조회, 카드 값, 카드 누락, 에이전트 무관성 확인. 항목마다 '[통과]' 출력."""
    gaps = master_check()
    assert not gaps, f"약품 마스터 누락: {gaps}"
    print(f"[통과] 약품 마스터: 규칙용 시나리오 환자의 모든 처방에 약품 코드와 분류 있음")
    card_rules()
    late_entry_rules()
    order_and_micro_rules()
    icu_input_rules()
    at = lambda s: [e["id"] for e in db.procedures(90000004, s)]
    assert "proc:90400001-3" not in at("2181-05-25 21:00:00") and "proc:90400001-3" in at("2181-05-25 21:30:00")
    print("[통과] 기준 시점: 기준 시점 뒤에 입력된 투여 기록, 같은 날 뒤에 한 시술은 근거·카드·재조회에 없음")
    print("[통과] 카드 규칙: 알레르기 줄 원문 표시, 분류 없는 처방 유지, 감수성 정확 연결·균별·판정 원문")
    print("[통과] 처방 묶음: 구성 행이 여러 개인 처방은 근거 하나·카드 한 줄, 처방 번호 없는 투여 기록은 잇지 않음")
    print("[통과] 시각 없는 배양: 채취일로 기간 비교 (같은 날 포함, 전날 제외), 날짜만 표시")
    print("[통과] 중환자실 주입 기록: 기준 시점(기록·시작 시각), 종료 시각 숨김, 승압제 기간, 발송본 옛 저장본 표시")
    for key, req in SCENARIOS.items():
        scope, store, checklist = collect_all(key, req)
        text = "\n".join(e["text"] for e in store.evidence.values()).lower()
        want, forbid = EXPECT[key]

        missing = [w for w in want if w.lower() not in text]
        shown = [f for f in forbid if f.lower() in text]
        late = [e["id"] for e in store.evidence.values() if e["time"] > scope.as_of]
        lost = [i for i in store.evidence if db.refetch(i, scope.subject_id, scope.as_of) is None]
        empty = [c["key"] for c in checklist if c["status"] != "found"]

        assert not missing, f"[{key}] 근거에 없는 값: {missing}"
        assert not shown, f"[{key}] 기준 시점 이후 기록이 보임: {shown}"
        assert not late, f"[{key}] 기준 시점 이후 근거: {late}"
        assert not lost, f"[{key}] 재조회되지 않는 근거: {lost}"
        # 수집본과 재조회 결과가 같은 행 (같은 ID 가 다른 행을 가리키면 검증이 다른 글과 대조함)
        differ = [i for i, e in store.evidence.items()
                  if db.refetch(i, scope.subject_id, scope.as_of)["text"] != e["text"]]
        assert not differ, f"[{key}] 수집본과 재조회 글이 다른 근거: {differ}"

        built = cards.build_cards({"request": req, "evidence": store.evidence})
        got = _card_summary(built)
        wrong = {k: (v, got[k]) for k, v in CARD_EXPECT[key].items() if got[k] != v}
        assert not wrong, f"[{key}] 카드 값이 시나리오와 다름 (기대, 실제): {wrong}"
        gaps = completeness(req, built, store.evidence)
        assert not gaps, f"[{key}] 카드가 DB 와 다름: {gaps}"
        # 카드는 에이전트 수집과 무관 (추가 검사만 예외)
        alone = cards.build_cards({"request": req})
        assert all(alone[k] == built[k] for k in ("pathogen", "antibiotics", "safety")), f"[{key}] 카드가 에이전트에 따라 달라짐"
        print(f"[통과] {key} (기준 {scope.as_of[:16]}): 근거 {len(store.evidence)}건, "
              f"카드 {len(CARD_EXPECT[key])}개 값 일치, 기록 없는 항목 {empty or '없음'}")


if __name__ == "__main__":
    main()
