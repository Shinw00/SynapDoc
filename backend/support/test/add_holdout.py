"""평가 전용 환자 H1~H3 데이터를 test.xlsx 에 추가 (한 번만 실행).

    python -m support.test.add_holdout

- 환자 90000006(H1), 90000007(H2), 90000008(H3). 의뢰 입력은 support/test/holdout.json, 설명은 docs/holdout.md
- 규칙 수정용 테스트(test_scenarios)에는 쓰지 않음. 평가(eval_llm --set holdout)에만 사용
- 이미 들어 있으면 중단 (중복 추가 방지)
"""
import sys
from pathlib import Path

import openpyxl

XLSX = Path(__file__).resolve().parent / "test.xlsx"
ROWS: dict[str, list[dict]] = {}


def add(sheet: str, **row) -> None:
    """탭에 넣을 행 하나 (칼럼 이름 → 값)."""
    ROWS.setdefault(sheet, []).append(row)


def d(t: str) -> str:
    """시각의 날짜 부분 'YYYY-MM-DD 00:00:00' (chartdate, storedate 용)."""
    return t[:10] + " 00:00:00"


LAB = {"wbc": (51301, "K/uL", 4, 11), "crp": (50889, "mg/L", 0, 5), "cr": (50912, "mg/dL", 0.5, 1.2),
       "lac": (50813, "mmol/L", 0.5, 2)}


def lab(lid, sid, hadm, spec, kind, prov, ct, st, val, prio="ROUTINE"):
    """검사 행. 참고범위 밖이면 EMR 원자료처럼 flag='abnormal'."""
    item, uom, lo, hi = LAB[kind]
    add("07_labevents", labevent_id=lid, subject_id=sid, hadm_id=hadm, specimen_id=spec, itemid=item,
        order_provider_id=prov, charttime=ct, storetime=st, value=str(val), valuenum=val, valueuom=uom,
        ref_range_lower=lo, ref_range_upper=hi, flag="abnormal" if not lo <= val <= hi else None, priority=prio)


VIT = {"temp": (223762, "°C"), "hr": (220045, "bpm"), "sbp": (220179, "mmHg"), "dbp": (220180, "mmHg"),
       "rr": (220210, "insp/min"), "spo2": (220277, "%"), "wt": (226512, "kg")}


def vitals(cid, sid, hadm, ct, **v):
    """활력징후 한 번 측정 (기록은 5분 뒤). 반환: 다음 chartevent_id."""
    st = ct[:14] + f"{int(ct[14:16]) + 5:02d}" + ct[16:]
    for k, val in v.items():
        item, uom = VIT[k]
        add("13_chartevents", chartevent_id=cid, subject_id=sid, hadm_id=hadm, charttime=ct, storetime=st,
            itemid=item, value=str(val), valuenum=val, valueuom=uom)
        cid += 1
    return cid


def micro(mid, sid, hadm, spec, prov, ct, stype, st, test, org=None, ab=None, dil=None, cmp=None, val=None,
          interp=None, comments=None, quantity=None):
    """미생물 행."""
    add("14_microbiologyevents", microevent_id=mid, subject_id=sid, hadm_id=hadm, micro_specimen_id=spec,
        order_provider_id=prov, chartdate=d(ct), charttime=ct, spec_type_desc=stype, test_seq=1, storedate=d(st),
        storetime=st, test_name=test, org_name=org, isolate_num=1 if org else None, quantity=quantity,
        ab_name=ab, dilution_text=dil, dilution_comparison=cmp, dilution_value=val, interpretation=interp,
        comments=comments)


def rx(sid, hadm, pid, seq, prov, start, drug, code, strength, dose, unit, per_day, route, stop=None):
    """처방 행. code 가 None 이면 약품 코드 없음 (카드의 '분류 없는 처방')."""
    add("09_prescriptions", subject_id=sid, hadm_id=hadm, pharmacy_id=pid, poe_id=f"{sid}-{seq}", poe_seq=seq,
        order_provider_id=prov, starttime=start, stoptime=stop, drug_type="MAIN", drug=drug, formulary_drug_cd=code,
        prod_strength=strength, dose_val_rx=str(dose), dose_unit_rx=unit, doses_per_24_hrs=per_day, route=route)


def emar(sid, hadm, pid, seq, times, med, event="Administered"):
    """투여 기록 (기록은 1분 뒤)."""
    for i, t in enumerate(times):
        n = seq + i
        add("10_emar", subject_id=sid, hadm_id=hadm, emar_id=f"{sid}-E{n:03d}", emar_seq=n, poe_id=None,
            pharmacy_id=pid, enter_provider_id="N90RN2", charttime=t, medication=med, event_txt=event,
            scheduletime=t, storetime=t[:15] + str(int(t[15]) + 1) + t[16:])


def note(sheet, nid, sid, hadm, ntype, seq, ct, st, text):
    add(sheet, note_id=nid, subject_id=sid, hadm_id=hadm, note_type=ntype, note_seq=seq, charttime=ct,
        storetime=st, text=text)


def admission(sid, hadm, adm, disch, prov, atype="EW EMER.", loc="EMERGENCY ROOM", ed=None):
    add("02_admissions", subject_id=sid, hadm_id=hadm, admittime=adm, dischtime=disch, admission_type=atype,
        admit_provider_id=prov, admission_location=loc, discharge_location="HOME" if disch else None,
        insurance="Medicare", language="ENGLISH", race="UNKNOWN", edregtime=ed[0] if ed else None,
        edouttime=ed[1] if ed else None, hospital_expire_flag=0)


# ── 마스터 추가 ─────────────────────────────────────────────────────
add("06_d_icd_diagnoses", icd_code="N390", icd_version=10, long_title="Urinary tract infection, site not specified")
add("06_d_icd_diagnoses", icd_code="I509", icd_version=10, long_title="Heart failure, unspecified")
add("23_d_drug_classes", drug_class="이뇨제", card=None)
add("21_d_drugs", formulary_drug_cd="VANC1I", drug_name="Vancomycin 1 g Vial", drug_class="항균제", ast_name="VANCOMYCIN")
add("21_d_drugs", formulary_drug_cd="VASO", drug_name="Vasopressin Infusion", drug_class="승압제", ast_name=None)
add("21_d_drugs", formulary_drug_cd="FURO40", drug_name="Furosemide 40 mg Injection", drug_class="이뇨제", ast_name=None)

# ── H1: 81세 여성, 요로감염 후 대장균 균혈증 + 소변 장알균 ───────────
S, P0, P1, PR = 90000006, 90600000, 90600001, "P90MED2"
add("01_patients", subject_id=S, gender="F", anchor_age=81, anchor_year=2181, anchor_year_group="2017 - 2019")
admission(S, P0, "2180-02-10 15:00:00", "2180-02-15 11:00:00", PR, ed=("2180-02-10 12:00:00", "2180-02-10 15:00:00"))
admission(S, P1, "2181-06-01 09:00:00", None, PR, ed=("2181-06-01 07:30:00", "2181-06-01 09:00:00"))
add("03_transfers", subject_id=S, hadm_id=P1, transfer_id=39000061, eventtype="admit", careunit="Medicine",
    intime="2181-06-01 09:00:00")
add("04_services", subject_id=S, hadm_id=P0, transfertime="2180-02-10 15:01:00", curr_service="MED")
add("04_services", subject_id=S, hadm_id=P1, transfertime="2181-06-01 09:01:00", curr_service="MED")
add("05_diagnoses_icd", subject_id=S, hadm_id=P0, seq_num=1, icd_code="N390", icd_version=10)
add("05_diagnoses_icd", subject_id=S, hadm_id=P0, seq_num=2, icd_code="I10", icd_version=10)
lab(6001, S, P0, 7601, "cr", PR, "2180-02-14 06:00:00", "2180-02-14 07:00:00", 0.9)
for i, (day, w, c, cr) in enumerate([("06-01 08:00", 15.2, 120, 1.3), ("06-02 06:00", 17.8, 165, 1.5),
                                       ("06-03 06:00", 16.1, 158, 1.6)]):
    ct = f"2181-{day}:00"
    sp = 7610 + i
    lab(6101 + 3 * i, S, P1, sp, "wbc", PR, ct, ct[:11] + f"{int(ct[11:13]) + 1:02d}:10:00", w)
    lab(6102 + 3 * i, S, P1, sp, "crp", PR, ct, ct[:11] + f"{int(ct[11:13]) + 1:02d}:30:00", c)
    lab(6103 + 3 * i, S, P1, sp, "cr", PR, ct, ct[:11] + f"{int(ct[11:13]) + 1:02d}:10:00", cr)
lab(6110, S, P1, 7613, "lac", PR, "2181-06-01 08:00:00", "2181-06-01 08:20:00", 2.4, "STAT")
B1, B2, U = 95000601, 95000602, 95000603
micro(68001, S, P1, B1, PR, "2181-06-01 08:10:00", "BLOOD CULTURE", "2181-06-02 03:00:00", "Aerobic Bottle Gram Stain",
      comments="GRAM NEGATIVE ROD(S).")
FIN = "2181-06-03 09:00:00"
micro(68002, S, P1, B1, PR, "2181-06-01 08:10:00", "BLOOD CULTURE", FIN, "Blood Culture, Routine", "ESCHERICHIA COLI")
for i, (ab, dil, cmp, val, it) in enumerate([
        ("AMPICILLIN", ">=32", ">=", 32, "R"), ("AMPICILLIN/SULBACTAM", "16", "=", 16, "I"),
        ("CEFAZOLIN", ">=64", ">=", 64, "R"), ("CEFTRIAXONE", "<=1", "<=", 1, "S"),
        ("CIPROFLOXACIN", ">=4", ">=", 4, "R"), ("TRIMETHOPRIM/SULFA", ">=320", ">=", 320, "R"),
        ("GENTAMICIN", "<=1", "<=", 1, "S"), ("MEROPENEM", "<=0.25", "<=", 0.25, "S")]):
    micro(68003 + i, S, P1, B1, PR, "2181-06-01 08:10:00", "BLOOD CULTURE", FIN, "Blood Culture, Routine",
          "ESCHERICHIA COLI", ab, dil, cmp, val, it)
# 기준 시점(6/3 11:00) 10분 뒤 보고된 추가 결과 → 기준 시점에는 보이면 안 됨
micro(68011, S, P1, B1, PR, "2181-06-01 08:10:00", "BLOOD CULTURE", "2181-06-03 11:10:00", "Blood Culture, Routine",
      "ESCHERICHIA COLI", "PIPERACILLIN/TAZO", "<=4", "<=", 4, "S")
micro(68012, S, P1, B2, PR, "2181-06-01 08:15:00", "BLOOD CULTURE", FIN, "Blood Culture, Routine", "ESCHERICHIA COLI",
      comments="SUSCEPTIBILITY TESTING PERFORMED ON SPECIMEN 95000601.")
UF = "2181-06-03 09:30:00"
micro(68013, S, P1, U, PR, "2181-06-01 08:30:00", "URINE", UF, "URINE CULTURE", "ENTEROCOCCUS FAECALIS",
      quantity=">100,000 CFU/mL")
for i, (ab, dil, cmp, val, it) in enumerate([("AMPICILLIN", "<=2", "<=", 2, "S"),
                                               ("AMPICILLIN/SULBACTAM", "<=2", "<=", 2, "S"),
                                               ("VANCOMYCIN", "1", "=", 1, "S"),
                                               ("NITROFURANTOIN", "<=16", "<=", 16, "S")]):
    micro(68014 + i, S, P1, U, PR, "2181-06-01 08:30:00", "URINE", UF, "URINE CULTURE", "ENTEROCOCCUS FAECALIS",
          ab, dil, cmp, val, it)
rx(S, P1, 65001, 1, PR, "2181-06-01 12:00:00", "Ampicillin-Sulbactam", "AMSU3I", "3 g Vial", 3, "g", 4, "IV")
rx(S, P1, 65002, 2, PR, "2181-06-01 10:00:00", "Acetaminophen", "ACET650", None, 650, "mg", 4, "PO")
rx(S, P1, 65003, 3, PR, "2181-06-01 12:00:00", "Enoxaparin Sodium", "ENOX40", None, 40, "mg", 1, "SC")
rx(S, P1, 65004, 4, PR, "2181-06-01 12:00:00", "Losartan Potassium", "LOSA50", None, 50, "mg", 1, "PO")
emar(S, P1, 65001, 1, ["2181-06-01 12:00:00", "2181-06-01 18:00:00", "2181-06-02 00:00:00", "2181-06-02 06:00:00",
                       "2181-06-02 12:00:00", "2181-06-02 18:00:00", "2181-06-03 00:00:00", "2181-06-03 06:00:00"],
     "Ampicillin-Sulbactam")
c = vitals(16001, S, P1, "2181-06-01 07:40:00", wt=55)
c = vitals(c, S, P1, "2181-06-01 07:50:00", temp=38.9, hr=112, sbp=104, dbp=60, rr=22, spo2=95)
c = vitals(c, S, P1, "2181-06-02 08:00:00", temp=38.4, hr=104, sbp=110, dbp=64, rr=20, spo2=96)
vitals(c, S, P1, "2181-06-03 08:00:00", temp=37.9, hr=96, sbp=118, dbp=66, rr=18, spo2=97)
note("16_discharge", "90000006-DS-1", S, P0, "DS", 1, "2180-02-15 00:00:00", "2180-02-15 14:00:00",
     "Name:  ___                     Unit No:   ___\n\nSex:   F\n\nService: MEDICINE\n\nAllergies:\n"
     "No Known Allergies / Adverse Drug Reactions\n\nChief Complaint:\nDysuria, fever\n\nPast Medical History:\n"
     "- Hypertension\n\nBrief Hospital Course:\nE. coli urinary tract infection treated with ceftriaxone, then oral "
     "cephalexin.  Creatinine 0.9.\n\nDischarge Medications:\n1. Losartan 50 mg PO daily\n\nDischarge Diagnosis:\n"
     "Urinary tract infection\n")
note("20_progress_notes", "90000006-PN-1", S, P1, "Admission Note", 1, "2181-06-01 09:30:00", "2181-06-01 10:00:00",
     "81-year-old woman with hypertension and prior urinary tract infection presented with 2 days of dysuria and\n"
     "fever 38.9 C.  Blood cultures x2 and urine culture sent.\nAllergies: no known drug allergies.\n"
     "Plan: ampicillin-sulbactam 3 g IV q6h, IV fluids.\n")
note("20_progress_notes", "90000006-PN-2", S, P1, "Progress Note", 2, "2181-06-03 10:00:00", "2181-06-03 10:15:00",
     "HD 3.  Tmax 38.4 C.  Blood cultures (6/1) final: Escherichia coli in both sets.\n"
     "Urine culture: Enterococcus faecalis >100,000 CFU/mL.  Creatinine 1.6 (baseline 0.9).\n"
     "Continue ampicillin-sulbactam pending infectious disease input.\n")
add("24_allergies", allergy_id=6, subject_id=S, status="NKA", entered_time="2180-02-10 15:00:00")

# ── H2: 46세 남성, 입원 2시간 만의 의뢰 (기록이 빈 환자) ─────────────
S, P1, PR = 90000007, 90700001, "P90MED3"
add("01_patients", subject_id=S, gender="M", anchor_age=46, anchor_year=2181, anchor_year_group="2017 - 2019")
admission(S, P1, "2181-07-10 14:00:00", None, PR, ed=("2181-07-10 12:50:00", "2181-07-10 14:00:00"))
add("03_transfers", subject_id=S, hadm_id=P1, transfer_id=39000071, eventtype="ED", careunit="Emergency Department",
    intime="2181-07-10 12:50:00", outtime="2181-07-10 14:00:00")
add("03_transfers", subject_id=S, hadm_id=P1, transfer_id=39000072, eventtype="admit", careunit="Medicine",
    intime="2181-07-10 14:00:00")
add("04_services", subject_id=S, hadm_id=P1, transfertime="2181-07-10 14:01:00", curr_service="MED")
lab(7101, S, P1, 7710, "wbc", PR, "2181-07-10 13:20:00", "2181-07-10 14:05:00", 18.4, "STAT")
lab(7102, S, P1, 7710, "crp", PR, "2181-07-10 13:20:00", "2181-07-10 14:30:00", 210, "STAT")
lab(7103, S, P1, 7710, "cr", PR, "2181-07-10 13:20:00", "2181-07-10 14:05:00", 1.2, "STAT")
lab(7104, S, P1, 7710, "lac", PR, "2181-07-10 13:20:00", "2181-07-10 13:35:00", 3.1, "STAT")
micro(78001, S, P1, 95000701, PR, "2181-07-10 13:25:00", "BLOOD CULTURE", "2181-07-10 13:40:00",
      "Blood Culture, Routine", comments="PENDING.")
micro(78002, S, P1, 95000702, PR, "2181-07-10 13:30:00", "BLOOD CULTURE", "2181-07-10 13:45:00",
      "Blood Culture, Routine", comments="PENDING.")
rx(S, P1, 75001, 1, PR, "2181-07-10 14:30:00", "Piperacillin-Tazobactam", "PIPT4.5", "4.5 g Vial", 4.5, "g", 4, "IV")
rx(S, P1, 75002, 2, PR, "2181-07-10 14:40:00", "Vancomycin", None, None, 1.5, "g", 2, "IV")   # 약제부 확인 전: 약품 코드 없음
rx(S, P1, 75003, 3, PR, "2181-07-10 14:30:00", "Acetaminophen", "ACET650", None, 650, "mg", 4, "PO")
emar(S, P1, 75001, 1, ["2181-07-10 14:35:00"], "Piperacillin-Tazobactam")
emar(S, P1, 75002, 2, ["2181-07-10 14:50:00"], "Vancomycin")
c = vitals(17001, S, P1, "2181-07-10 13:00:00", wt=82)
c = vitals(c, S, P1, "2181-07-10 13:10:00", temp=39.1, hr=122, sbp=94, dbp=56, rr=24, spo2=94)
vitals(c, S, P1, "2181-07-10 15:30:00", temp=38.6, hr=110, sbp=102, dbp=60, rr=22, spo2=95)
note("20_progress_notes", "90000007-PN-1", S, P1, "Admission Note", 1, "2181-07-10 14:20:00", "2181-07-10 14:45:00",
     "46-year-old man without significant past medical history presented with 3 days of left lower leg pain,\n"
     "redness and swelling, fever 39.1 C.  Erythema from ankle to knee with warmth, no crepitus, no wound.\n"
     "Plan: blood cultures x2, piperacillin-tazobactam and vancomycin, leg elevation.\n")

# ── H3: 67세 남성, 심부전 입원 중 황색포도상구균 균혈증 ─────────────
S, P0, P1, PR = 90000008, 90800000, 90800001, "P90CMD1"
add("01_patients", subject_id=S, gender="M", anchor_age=67, anchor_year=2181, anchor_year_group="2017 - 2019")
admission(S, P0, "2180-11-03 11:00:00", "2180-11-10 12:00:00", PR, ed=("2180-11-03 08:00:00", "2180-11-03 11:00:00"))
admission(S, P1, "2181-08-02 10:00:00", None, PR, ed=("2181-08-02 07:00:00", "2181-08-02 10:00:00"))
add("03_transfers", subject_id=S, hadm_id=P1, transfer_id=39000081, eventtype="admit", careunit="Cardiology",
    intime="2181-08-02 10:00:00")
add("04_services", subject_id=S, hadm_id=P0, transfertime="2180-11-03 11:01:00", curr_service="CMED")
add("04_services", subject_id=S, hadm_id=P1, transfertime="2181-08-02 10:01:00", curr_service="CMED")
for i, code in enumerate(["I509", "E119", "I10"], 1):
    add("05_diagnoses_icd", subject_id=S, hadm_id=P0, seq_num=i, icd_code=code, icd_version=10)
lab(8001, S, P0, 7801, "cr", PR, "2180-11-09 06:00:00", "2180-11-09 07:00:00", 1.1)
lab(8101, S, P1, 7810, "wbc", PR, "2181-08-05 06:00:00", "2181-08-05 07:00:00", 13.5)
lab(8102, S, P1, 7810, "crp", PR, "2181-08-05 06:00:00", "2181-08-05 07:20:00", 95)
lab(8103, S, P1, 7810, "cr", PR, "2181-08-05 06:00:00", "2181-08-05 07:00:00", 1.3)
lab(8104, S, P1, 7811, "lac", PR, "2181-08-06 22:00:00", "2181-08-06 22:15:00", 3.4, "STAT")
lab(8105, S, P1, 7812, "wbc", PR, "2181-08-07 06:00:00", "2181-08-07 07:00:00", 15.0)
lab(8106, S, P1, 7812, "crp", PR, "2181-08-07 06:00:00", "2181-08-07 07:20:00", 140)
lab(8107, S, P1, 7812, "cr", PR, "2181-08-07 06:00:00", "2181-08-07 07:00:00", 1.6)
FIN = "2181-08-07 08:00:00"
for j, (sp, ct) in enumerate([(95000801, "2181-08-05 06:10:00"), (95000802, "2181-08-05 06:15:00"),
                              (95000803, "2181-08-05 06:20:00")]):
    if j < 2:
        micro(88001 + j, S, P1, sp, PR, ct, "BLOOD CULTURE", "2181-08-06 02:00:00", "Aerobic Bottle Gram Stain",
              comments="GRAM POSITIVE COCCI IN CLUSTERS.")
micro(88003, S, P1, 95000801, PR, "2181-08-05 06:10:00", "BLOOD CULTURE", FIN, "Blood Culture, Routine",
      "STAPHYLOCOCCUS AUREUS")
for i, (ab, dil, cmp, val, it) in enumerate([("OXACILLIN", "0.5", "=", 0.5, "S"), ("CEFAZOLIN", "<=2", "<=", 2, "S"),
                                               ("VANCOMYCIN", "1", "=", 1, "S"), ("PENICILLIN", ">=0.5", ">=", 0.5, "R"),
                                               ("CLINDAMYCIN", "<=0.25", "<=", 0.25, "S"),
                                               ("TRIMETHOPRIM/SULFA", "<=0.5", "<=", 0.5, "S")]):
    micro(88004 + i, S, P1, 95000801, PR, "2181-08-05 06:10:00", "BLOOD CULTURE", FIN, "Blood Culture, Routine",
          "STAPHYLOCOCCUS AUREUS", ab, dil, cmp, val, it)
micro(88010, S, P1, 95000802, PR, "2181-08-05 06:15:00", "BLOOD CULTURE", FIN, "Blood Culture, Routine",
      "STAPHYLOCOCCUS AUREUS", comments="SUSCEPTIBILITY TESTING PERFORMED ON SPECIMEN 95000801.")
micro(88011, S, P1, 95000803, PR, "2181-08-05 06:20:00", "BLOOD CULTURE", FIN, "Blood Culture, Routine",
      comments="NO GROWTH TO DATE.")
rx(S, P1, 85001, 1, PR, "2181-08-05 08:00:00", "Vancomycin", "VANC1I", "1 g Vial", 1, "g", 2, "IV")
rx(S, P1, 85002, 2, PR, "2181-08-06 22:30:00", "Vasopressin", "VASO", None, 0.03, "units/min", None, "IV")
rx(S, P1, 85003, 3, PR, "2181-08-02 11:00:00", "Furosemide", "FURO40", None, 40, "mg", 2, "IV")
rx(S, P1, 85004, 4, PR, "2181-08-02 11:00:00", "Insulin (Sliding Scale)", "INSSS", "100 Units/mL", 0, "UNIT", 4, "SC")
rx(S, P1, 85005, 5, PR, "2181-08-02 11:00:00", "Enoxaparin Sodium", "ENOX40", None, 40, "mg", 1, "SC")
emar(S, P1, 85001, 1, ["2181-08-05 08:00:00", "2181-08-05 20:00:00", "2181-08-06 08:00:00", "2181-08-06 20:00:00",
                       "2181-08-07 08:00:00"], "Vancomycin")
emar(S, P1, 85002, 6, ["2181-08-06 22:30:00"], "Vasopressin", "Started")
c = vitals(18001, S, P1, "2181-08-02 10:10:00", wt=72)
c = vitals(c, S, P1, "2181-08-05 05:30:00", temp=38.7, hr=108, sbp=112, dbp=64, rr=22, spo2=93)
c = vitals(c, S, P1, "2181-08-06 21:45:00", temp=38.9, hr=118, sbp=82, dbp=48, rr=26, spo2=91)
vitals(c, S, P1, "2181-08-07 06:00:00", temp=38.2, hr=104, sbp=98, dbp=56, rr=22, spo2=94)
note("16_discharge", "90000008-DS-1", S, P0, "DS", 1, "2180-11-10 00:00:00", "2180-11-10 14:00:00",
     "Name:  ___                     Unit No:   ___\n\nSex:   M\n\nService: MEDICINE (CARDIOLOGY)\n\nAllergies:\n"
     "Penicillins (hives)\n\nChief Complaint:\nDyspnea, leg edema\n\nPast Medical History:\n"
     "- Heart failure with reduced ejection fraction (EF 30%)\n- Type 2 diabetes mellitus\n- Hypertension\n\n"
     "Brief Hospital Course:\nAcute decompensated heart failure treated with IV furosemide.  Creatinine 1.1.\n\n"
     "Discharge Medications:\n1. Furosemide 40 mg PO daily\n2. Metformin 500 mg PO BID\n\nDischarge Diagnosis:\n"
     "Acute on chronic heart failure\n")
note("20_progress_notes", "90000008-PN-1", S, P1, "Admission Note", 1, "2181-08-02 10:30:00", "2181-08-02 11:00:00",
     "67-year-old man with heart failure with reduced ejection fraction, type 2 diabetes and hypertension\n"
     "admitted with worsening dyspnea and leg edema.\nAllergies: Penicillins (hives).\nPlan: IV diuresis.\n")
note("20_progress_notes", "90000008-PN-2", S, P1, "Progress Note", 2, "2181-08-05 07:30:00", "2181-08-05 07:45:00",
     "New fever 38.7 C overnight.  Blood cultures x3 drawn at 06:10-06:20.\n"
     "Started vancomycin 1 g IV q12h.\n")
note("20_progress_notes", "90000008-PN-3", S, P1, "Progress Note", 3, "2181-08-07 09:00:00", "2181-08-07 09:15:00",
     "Blood cultures: Staphylococcus aureus (methicillin-susceptible) in 2 of 3 sets.\n"
     "Hypotension overnight (8/6 21:45 BP 82/48), vasopressin started 22:30.\n"
     "Glucose 250-310 on sliding scale insulin.\n")
note("18_radiology", "90000008-RR-1", S, P1, "RR", 1, "2181-08-05 08:00:00", "2181-08-05 09:00:00",
     "EXAMINATION:  CHEST (PORTABLE AP)\n\nINDICATION:  New fever, heart failure.\n\nFINDINGS:\n"
     "Cardiomegaly.  Mild interstitial edema.  No focal consolidation.  Small bilateral pleural effusions.\n\n"
     "IMPRESSION:\nMild pulmonary edema.  No focal consolidation.\n")
add("24_allergies", allergy_id=8, subject_id=S, status="ALLERGY", allergen="Penicillins", reaction="hives",
    entered_time="2180-11-03 11:00:00")


def main() -> None:
    wb = openpyxl.load_workbook(XLSX)
    ids = {str(r[0].value) for r in wb["01_patients"].iter_rows(min_row=2)}
    if "90000006" in ids:
        sys.exit("이미 추가됨 (환자 90000006 있음)")
    for sheet, rows in ROWS.items():
        ws = wb[sheet]
        hdr = [c.value for c in ws[1]]
        for row in rows:
            unknown = set(row) - set(hdr)
            assert not unknown, (sheet, unknown)
            ws.append([row.get(h) for h in hdr])
    wb.save(XLSX)
    print({k: len(v) for k, v in ROWS.items()})


if __name__ == "__main__":
    main()
