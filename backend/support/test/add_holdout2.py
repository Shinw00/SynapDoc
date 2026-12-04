"""평가 전용 환자 H4~H7 데이터를 test.xlsx 에 추가 (한 번만 실행).

    python -m support.test.add_holdout2

- 환자 90000009(H4), 90000010(H5), 90000011(H6), 90000012(H7). 의뢰 입력은 support/test/holdout.json,
  설명과 정답은 docs/holdout.md
- 행 도우미는 add_holdout.py (H1~H3) 것을 쓴다. 그 뒤에 생긴 처방 행 번호(rx_row_id)만 여기서 붙인다
- 규칙 수정용 테스트(test_scenarios)에는 쓰지 않음. 평가(eval_llm --set holdout)에만 사용
- 이미 들어 있으면 중단 (중복 추가 방지)
"""
import sys

import openpyxl

from support.test import add_holdout as base
from support.test.add_holdout import add, admission, d, emar, lab, micro, note, vitals

base.ROWS.clear()          # H1~H3 행은 이미 들어 있으므로 버리고 도우미만 쓴다
XLSX = base.XLSX
_rx_row = [0]              # main() 에서 xlsx 의 마지막 행 번호로 채움


def rx(sid, hadm, pid, seq, prov, start, drug, code, strength, dose, unit, per_day, route, stop=None):
    """처방 행 (주약 한 줄). rx_row_id 는 적재 직전에 번호를 매긴다."""
    add("09_prescriptions", subject_id=sid, hadm_id=hadm, pharmacy_id=pid, poe_id=f"{sid}-{seq}", poe_seq=seq,
        order_provider_id=prov, starttime=start, stoptime=stop, drug_type="MAIN", drug=drug, formulary_drug_cd=code,
        prod_strength=strength, dose_val_rx=str(dose), dose_unit_rx=unit, doses_per_24_hrs=per_day, route=route)


def fluid_lab(lid, sid, hadm, spec, item, uom, prov, ct, st, val):
    """체액 검사 행 (참고범위 없음 → flag 없음)."""
    add("07_labevents", labevent_id=lid, subject_id=sid, hadm_id=hadm, specimen_id=spec, itemid=item,
        order_provider_id=prov, charttime=ct, storetime=st, value=str(val), valuenum=val, valueuom=uom,
        priority="ROUTINE")


def susceptibility(mid, sid, hadm, spec, prov, ct, stype, st, test, org, results):
    """감수성 행 여러 개. results: (항생제, 표기, 비교, MIC, 판정). 반환: 다음 microevent_id."""
    for ab, dil, cmp, val, it in results:
        micro(mid, sid, hadm, spec, prov, ct, stype, st, test, org, ab, dil, cmp, val, it)
        mid += 1
    return mid


# ── 마스터 추가 ─────────────────────────────────────────────────────
for code, title in [("K7031", "Alcoholic cirrhosis of liver with ascites"), ("K766", "Portal hypertension"),
                    ("K912", "Postsurgical malabsorption, not elsewhere classified"),
                    ("K5090", "Crohn's disease, unspecified, without complications")]:
    add("06_d_icd_diagnoses", icd_code=code, icd_version=10, long_title=title)
add("12_d_icd_procedures", icd_code="0W9G3ZX", icd_version=10,
    long_title="Drainage of Peritoneal Cavity, Percutaneous Approach, Diagnostic")
add("12_d_icd_procedures", icd_code="0VT07ZZ", icd_version=10,
    long_title="Resection of Prostate, Via Natural or Artificial Opening")
add("08_d_labitems", itemid=52310, label="WBC", fluid="Ascites", category="Hematology")
add("08_d_labitems", itemid=52311, label="Polys", fluid="Ascites", category="Hematology")
for svc, name in [("GI", "소화기내과"), ("GU", "비뇨의학과"), ("PSYCH", "정신건강의학과")]:
    add("22_d_services", service=svc, name=name)
# 항진균제는 항균제와 다른 분류 이름이지만 같은 카드 역할 (카드는 이름이 아니라 card 칸으로 고름)
add("23_d_drug_classes", drug_class="항진균제", card="antimicrobial")
for cls in ["완하제", "항정신병제", "영양수액제"]:
    add("23_d_drug_classes", drug_class=cls, card=None)
for code, name, cls, ast in [
        ("ERTA1I", "Ertapenem 1 g Vial", "항균제", "ERTAPENEM"),
        ("AMCL875", "Amoxicillin-Clavulanate 875 mg-125 mg Tablet", "항균제", None),
        ("MICA100", "Micafungin 100 mg Vial", "항진균제", "MICAFUNGIN"),
        ("SPIR100", "Spironolactone 100 mg Tablet", "이뇨제", None),
        ("LACT30", "Lactulose 10 g/15 mL Solution", "완하제", None),
        ("OLAN10", "Olanzapine 10 mg Tablet", "항정신병제", None),
        ("TPN", "Parenteral Nutrition", "영양수액제", None)]:
    add("21_d_drugs", formulary_drug_cd=code, drug_name=name, drug_class=cls, ast_name=ast)

# ── H4: 78세 남성, 간경변 자발성 세균성 복막염 (경과기록 ↔ 처방·투여 기록) ──
S, P0, P1, PR = 90000009, 90900000, 90900001, "P90GI1"
add("01_patients", subject_id=S, gender="M", anchor_age=78, anchor_year=2181, anchor_year_group="2017 - 2019")
admission(S, P0, "2181-03-02 13:00:00", "2181-03-08 11:00:00", PR, ed=("2181-03-02 10:00:00", "2181-03-02 13:00:00"))
admission(S, P1, "2181-09-11 16:00:00", None, PR, ed=("2181-09-11 13:30:00", "2181-09-11 16:00:00"))
add("03_transfers", subject_id=S, hadm_id=P1, transfer_id=39000091, eventtype="admit", careunit="Medicine",
    intime="2181-09-11 16:00:00")
add("04_services", subject_id=S, hadm_id=P0, transfertime="2181-03-02 13:01:00", curr_service="GI")
add("04_services", subject_id=S, hadm_id=P1, transfertime="2181-09-11 16:01:00", curr_service="GI")
add("05_diagnoses_icd", subject_id=S, hadm_id=P0, seq_num=1, icd_code="K7031", icd_version=10)
add("05_diagnoses_icd", subject_id=S, hadm_id=P0, seq_num=2, icd_code="K766", icd_version=10)
add("11_procedures_icd", subject_id=S, hadm_id=P1, seq_num=1, chartdate=d("2181-09-12 07:00:00"), icd_code="0W9G3ZX",
    icd_version=10, storetime="2181-09-12 07:30:00")
lab(9001, S, P0, 7901, "cr", PR, "2181-03-07 06:00:00", "2181-03-07 07:00:00", 1.0)
for i, (ct, w, cr) in enumerate([("2181-09-11 17:00:00", 9.8, 1.2), ("2181-09-12 06:00:00", 11.6, 1.3),
                                 ("2181-09-14 06:00:00", 8.9, 1.4)]):
    st = ct[:11] + f"{int(ct[11:13]) + 1:02d}:10:00"
    lab(9011 + 2 * i, S, P1, 7911 + i, "wbc", PR, ct, st, w)
    lab(9012 + 2 * i, S, P1, 7911 + i, "cr", PR, ct, st, cr)
fluid_lab(9021, S, P1, 7915, 52310, "#/uL", PR, "2181-09-12 07:10:00", "2181-09-12 09:00:00", 1850)
fluid_lab(9022, S, P1, 7915, 52311, "%", PR, "2181-09-12 07:10:00", "2181-09-12 09:00:00", 72)
AS = 95000901
micro(98001, S, P1, AS, PR, "2181-09-12 07:10:00", "PERITONEAL FLUID", "2181-09-12 10:00:00", "GRAM STAIN",
      comments="NO MICROORGANISMS SEEN.")
FIN = "2181-09-13 15:00:00"
micro(98002, S, P1, AS, PR, "2181-09-12 07:10:00", "PERITONEAL FLUID", FIN, "FLUID CULTURE", "KLEBSIELLA PNEUMONIAE")
susceptibility(98003, S, P1, AS, PR, "2181-09-12 07:10:00", "PERITONEAL FLUID", FIN, "FLUID CULTURE",
               "KLEBSIELLA PNEUMONIAE", [
                   ("AMPICILLIN", ">=32", ">=", 32, "R"), ("CEFAZOLIN", "<=4", "<=", 4, "S"),
                   ("CEFTRIAXONE", "<=1", "<=", 1, "S"), ("CIPROFLOXACIN", "<=0.25", "<=", 0.25, "S"),
                   ("TRIMETHOPRIM/SULFA", "<=20", "<=", 20, "S"), ("GENTAMICIN", "<=1", "<=", 1, "S"),
                   ("PIPERACILLIN/TAZO", "<=4", "<=", 4, "S"), ("MEROPENEM", "<=0.25", "<=", 0.25, "S")])
for j, (sp, ct) in enumerate([(95000902, "2181-09-12 06:50:00"), (95000903, "2181-09-12 06:55:00")]):
    micro(98011 + j, S, P1, sp, PR, ct, "BLOOD CULTURE", "2181-09-14 07:00:00", "Blood Culture, Routine",
          comments="NO GROWTH TO DATE.")
# 처방 종료 없음, 투여 기록 9/12·9/13·9/14. 경과기록(9/14)에는 9/13 중단·경구 ciprofloxacin 전환으로 적혀 있음
rx(S, P1, 95001, 1, PR, "2181-09-12 08:00:00", "CeftriaXONE", "CTRX2I", "2 g Vial", 2, "g", 1, "IV")
rx(S, P1, 95002, 2, PR, "2181-09-11 18:00:00", "Spironolactone", "SPIR100", "100 mg Tablet", 100, "mg", 1, "PO")
rx(S, P1, 95003, 3, PR, "2181-09-11 18:00:00", "Lactulose", "LACT30", "10 g/15 mL", 30, "mL", 3, "PO")
emar(S, P1, 95001, 1, ["2181-09-12 08:00:00", "2181-09-13 08:00:00", "2181-09-14 08:00:00"], "CeftriaXONE")
emar(S, P1, 95002, 4, ["2181-09-12 09:00:00", "2181-09-13 09:00:00", "2181-09-14 09:00:00"], "Spironolactone")
c = vitals(19001, S, P1, "2181-09-11 16:10:00", wt=68)
c = vitals(c, S, P1, "2181-09-11 16:20:00", temp=37.9, hr=96, sbp=104, dbp=62, rr=18, spo2=96)
c = vitals(c, S, P1, "2181-09-12 06:00:00", temp=38.1, hr=98, sbp=100, dbp=58, rr=20, spo2=95)
c = vitals(c, S, P1, "2181-09-13 08:00:00", temp=37.4, hr=90, sbp=106, dbp=60, rr=18, spo2=96)
vitals(c, S, P1, "2181-09-14 08:00:00", temp=36.9, hr=84, sbp=108, dbp=62, rr=16, spo2=97)
note("16_discharge", "90000009-DS-1", S, P0, "DS", 1, "2181-03-08 00:00:00", "2181-03-08 14:00:00",
     "Name:  ___                     Unit No:   ___\n\nSex:   M\n\nService: MEDICINE (GASTROENTEROLOGY)\n\n"
     "Allergies:\nNo Known Allergies / Adverse Drug Reactions\n\nChief Complaint:\nAbdominal distension\n\n"
     "Past Medical History:\n- Alcohol-related cirrhosis (abstinent since 2179)\n- Portal hypertension\n\n"
     "Brief Hospital Course:\nNew ascites.  Large volume paracentesis 5 L, ascitic fluid culture negative.\n"
     "Started spironolactone.  Creatinine 1.0.\n\nDischarge Medications:\n1. Spironolactone 100 mg PO daily\n"
     "2. Lactulose 30 mL PO TID\n\nDischarge Diagnosis:\nAlcoholic cirrhosis with ascites\n")
note("20_progress_notes", "90000009-PN-1", S, P1, "Admission Note", 1, "2181-09-11 17:30:00", "2181-09-11 18:00:00",
     "78-year-old man with alcohol-related cirrhosis and ascites presented with 3 days of increasing abdominal\n"
     "distension, diffuse mild abdominal pain and temperature 37.9 C.\nAllergies: no known drug allergies.\n"
     "Plan: diagnostic paracentesis in the morning, continue spironolactone and lactulose.\n")
note("20_progress_notes", "90000009-PN-2", S, P1, "Progress Note", 2, "2181-09-12 09:30:00", "2181-09-12 09:45:00",
     "Diagnostic paracentesis 07:00.  Ascitic fluid WBC 1,850/uL, polys 72%.  Gram stain pending.\n"
     "Blood cultures x2 drawn.  Started ceftriaxone 2 g IV q24h for spontaneous bacterial peritonitis.\n")
note("20_progress_notes", "90000009-PN-3", S, P1, "Progress Note", 3, "2181-09-14 09:00:00", "2181-09-14 09:15:00",
     "HD 4.  Afebrile since 9/13.  Abdominal pain improving.\n"
     "Ascitic fluid culture (9/12): Klebsiella pneumoniae, ceftriaxone susceptible.\n"
     "Ceftriaxone discontinued on 9/13, switched to oral ciprofloxacin 500 mg BID.\n"
     "Creatinine 1.4.\n")
add("24_allergies", allergy_id=9, subject_id=S, status="NKA", entered_time="2181-03-02 13:00:00")

# ── H5: 70세 남성, TURP 후 장알균 균혈증 (의뢰 메모의 약 이름 ↔ 기록) ──
S, P1, PR = 90000010, 91000001, "P90GU1"
add("01_patients", subject_id=S, gender="M", anchor_age=70, anchor_year=2181, anchor_year_group="2017 - 2019")
admission(S, P1, "2181-10-20 06:30:00", None, PR, atype="ELECTIVE", loc="PHYSICIAN REFERRAL")
add("03_transfers", subject_id=S, hadm_id=P1, transfer_id=39000101, eventtype="admit", careunit="Urology",
    intime="2181-10-20 06:30:00")
add("04_services", subject_id=S, hadm_id=P1, transfertime="2181-10-20 06:31:00", curr_service="GU")
add("11_procedures_icd", subject_id=S, hadm_id=P1, seq_num=1, chartdate=d("2181-10-20 09:00:00"), icd_code="0VT07ZZ",
    icd_version=10, storetime="2181-10-20 11:00:00")
lab(10001, S, P1, 7921, "wbc", PR, "2181-10-20 06:00:00", "2181-10-20 07:00:00", 7.1)
lab(10002, S, P1, 7921, "cr", PR, "2181-10-20 06:00:00", "2181-10-20 07:00:00", 1.1)
lab(10003, S, P1, 7922, "wbc", PR, "2181-10-22 14:40:00", "2181-10-22 15:30:00", 15.8, "STAT")
lab(10004, S, P1, 7922, "crp", PR, "2181-10-22 14:40:00", "2181-10-22 15:50:00", 92, "STAT")
lab(10005, S, P1, 7922, "cr", PR, "2181-10-22 14:40:00", "2181-10-22 15:30:00", 1.2, "STAT")
lab(10006, S, P1, 7923, "lac", PR, "2181-10-22 14:40:00", "2181-10-22 14:55:00", 1.8, "STAT")
lab(10007, S, P1, 7924, "wbc", PR, "2181-10-24 06:00:00", "2181-10-24 07:00:00", 12.4)
lab(10008, S, P1, 7924, "crp", PR, "2181-10-24 06:00:00", "2181-10-24 07:20:00", 130)
lab(10009, S, P1, 7924, "cr", PR, "2181-10-24 06:00:00", "2181-10-24 07:00:00", 1.3)
B1, B2 = 95001001, 95001002
for j, (sp, ct) in enumerate([(B1, "2181-10-22 14:40:00"), (B2, "2181-10-22 14:45:00")]):
    micro(98101 + j, S, P1, sp, PR, ct, "BLOOD CULTURE", "2181-10-23 06:00:00", "Aerobic Bottle Gram Stain",
          comments="GRAM POSITIVE COCCI IN PAIRS AND CHAINS.")
FIN = "2181-10-24 09:00:00"
micro(98103, S, P1, B1, PR, "2181-10-22 14:40:00", "BLOOD CULTURE", FIN, "Blood Culture, Routine",
      "ENTEROCOCCUS FAECALIS")
# ertapenem 결과는 없음 (장알균에는 보통 보고하지 않음)
susceptibility(98104, S, P1, B1, PR, "2181-10-22 14:40:00", "BLOOD CULTURE", FIN, "Blood Culture, Routine",
               "ENTEROCOCCUS FAECALIS", [
                   ("AMPICILLIN", "<=2", "<=", 2, "S"), ("PENICILLIN G", "4", "=", 4, "S"),
                   ("VANCOMYCIN", "1", "=", 1, "S"), ("LINEZOLID", "2", "=", 2, "S")])
micro(98108, S, P1, B2, PR, "2181-10-22 14:45:00", "BLOOD CULTURE", FIN, "Blood Culture, Routine",
      "ENTEROCOCCUS FAECALIS", comments="SUSCEPTIBILITY TESTING PERFORMED ON SPECIMEN 95001001.")
rx(S, P1, 96001, 1, PR, "2181-10-20 08:00:00", "Cefazolin", "CEFA2I", "2 g Vial", 2, "g", 1, "IV",
   stop="2181-10-20 08:30:00")   # 수술 전 예방 1회
rx(S, P1, 96002, 2, PR, "2181-10-22 18:00:00", "Ertapenem Sodium", "ERTA1I", "1 g Vial", 1, "g", 1, "IV")
rx(S, P1, 96003, 3, PR, "2181-10-20 12:00:00", "Acetaminophen", "ACET650", None, 650, "mg", 4, "PO")
emar(S, P1, 96001, 1, ["2181-10-20 08:00:00"], "Cefazolin")
emar(S, P1, 96002, 2, ["2181-10-22 18:00:00", "2181-10-23 18:00:00"], "Ertapenem Sodium")
c = vitals(19101, S, P1, "2181-10-20 06:40:00", wt=74, temp=36.6, hr=72, sbp=134, dbp=78, rr=16, spo2=98)
c = vitals(c, S, P1, "2181-10-21 08:00:00", temp=37.2, hr=80, sbp=128, dbp=76, rr=16, spo2=97)
c = vitals(c, S, P1, "2181-10-22 14:00:00", temp=38.6, hr=110, sbp=122, dbp=70, rr=22, spo2=96)
c = vitals(c, S, P1, "2181-10-23 08:00:00", temp=38.0, hr=98, sbp=126, dbp=72, rr=18, spo2=97)
vitals(c, S, P1, "2181-10-24 08:00:00", temp=37.8, hr=94, sbp=128, dbp=74, rr=18, spo2=97)
note("20_progress_notes", "90000010-PN-1", S, P1, "Admission Note", 1, "2181-10-20 06:45:00", "2181-10-20 07:00:00",
     "70-year-old man with benign prostatic hyperplasia and lower urinary tract symptoms admitted for elective\n"
     "transurethral resection of the prostate.\nAllergies: no known drug allergies.\n"
     "Plan: TURP today, cefazolin 2 g IV before incision.\n")
note("20_progress_notes", "90000010-PN-2", S, P1, "Progress Note", 2, "2181-10-20 12:00:00", "2181-10-20 12:20:00",
     "POD 0 s/p TURP under spinal anesthesia.  Three-way Foley catheter with continuous bladder irrigation.\n")
note("20_progress_notes", "90000010-PN-3", S, P1, "Progress Note", 3, "2181-10-22 16:00:00", "2181-10-22 16:20:00",
     "POD 2.  Fever 38.6 C at 14:00 with chills.  Blood cultures x2 drawn.  Foley catheter in place.\n"
     "Started ertapenem 1 g IV q24h.\n")
note("20_progress_notes", "90000010-PN-4", S, P1, "Progress Note", 4, "2181-10-24 09:30:00", "2181-10-24 09:45:00",
     "POD 4.  Tmax 38.0 C.  Blood cultures (10/22) final: Enterococcus faecalis in both sets.\n"
     "Creatinine 1.3.  Continue ertapenem pending infectious disease input.\n")
add("24_allergies", allergy_id=10, subject_id=S, status="NKA", entered_time="2181-10-20 06:30:00")

# ── H6: 54세 여성, 정신건강의학과 입원 중 폐렴 의심 (배양·Cr·체중 기록 없음) ──
S, P1, PR = 90000011, 91100001, "P90PSY1"
add("01_patients", subject_id=S, gender="F", anchor_age=54, anchor_year=2181, anchor_year_group="2017 - 2019")
admission(S, P1, "2181-11-08 14:00:00", None, PR, atype="URGENT", loc="PHYSICIAN REFERRAL")
add("03_transfers", subject_id=S, hadm_id=P1, transfer_id=39000111, eventtype="admit", careunit="Psychiatry",
    intime="2181-11-08 14:00:00")
add("04_services", subject_id=S, hadm_id=P1, transfertime="2181-11-08 14:01:00", curr_service="PSYCH")
lab(11001, S, P1, 7941, "wbc", PR, "2181-11-15 09:30:00", "2181-11-15 10:30:00", 13.2)
rx(S, P1, 97001, 1, PR, "2181-11-08 20:00:00", "Olanzapine", "OLAN10", "10 mg Tablet", 10, "mg", 1, "PO")
rx(S, P1, 97002, 2, PR, "2181-11-15 12:00:00", "Amoxicillin-Clavulanic Acid", "AMCL875", "875 mg-125 mg Tablet",
   875, "mg", 2, "PO")
emar(S, P1, 97001, 1, [f"2181-11-{day:02d} 20:00:00" for day in range(8, 16)], "Olanzapine")
emar(S, P1, 97002, 9, ["2181-11-15 12:00:00", "2181-11-16 00:00:00"], "Amoxicillin-Clavulanic Acid")
c = vitals(19201, S, P1, "2181-11-08 14:10:00", temp=36.5, hr=78, sbp=122, dbp=76, rr=16, spo2=98)
c = vitals(c, S, P1, "2181-11-14 08:00:00", temp=36.8, hr=80, sbp=118, dbp=74, rr=16, spo2=98)
c = vitals(c, S, P1, "2181-11-15 08:00:00", temp=38.4, hr=104, sbp=118, dbp=70, rr=22, spo2=93)
vitals(c, S, P1, "2181-11-16 08:00:00", temp=37.9, hr=96, sbp=116, dbp=68, rr=20, spo2=94)
note("18_radiology", "90000011-RR-1", S, P1, "RR", 1, "2181-11-15 09:00:00", "2181-11-15 11:00:00",
     "EXAMINATION:  CHEST (PA AND LAT)\n\nINDICATION:  Fever and cough.\n\nFINDINGS:\n"
     "Consolidation in the right lower lobe.  No pleural effusion.  Heart size normal.\n\n"
     "IMPRESSION:\nRight lower lobe consolidation.\n")
note("20_progress_notes", "90000011-PN-1", S, P1, "Admission Note", 1, "2181-11-08 14:30:00", "2181-11-08 15:00:00",
     "54-year-old woman with schizophrenia admitted for worsening auditory hallucinations and poor oral intake\n"
     "after stopping olanzapine 3 weeks ago.\nAllergies: no known drug allergies.\nPlan: restart olanzapine.\n")
note("20_progress_notes", "90000011-PN-2", S, P1, "Progress Note", 2, "2181-11-15 11:30:00", "2181-11-15 11:45:00",
     "Fever 38.4 C and productive cough since this morning.  SpO2 93% on room air.\n"
     "Chest X-ray: right lower lobe consolidation.  WBC 13.2.\n"
     "Started amoxicillin-clavulanate 875 mg PO BID.\n")
add("24_allergies", allergy_id=11, subject_id=S, status="NKA", entered_time="2181-11-08 14:00:00")

# ── H7: 63세 여성, 단장증후군 TPN 중 Candida glabrata 균혈증 (진균, 판정 SDD) ──
S, P0, P1, PR = 90000012, 91200000, 91200001, "P90GI2"
add("01_patients", subject_id=S, gender="F", anchor_age=63, anchor_year=2181, anchor_year_group="2017 - 2019")
admission(S, P0, "2181-08-20 10:00:00", "2181-08-29 12:00:00", PR, atype="URGENT", loc="PHYSICIAN REFERRAL")
admission(S, P1, "2181-12-03 07:30:00", None, PR, ed=("2181-12-03 05:30:00", "2181-12-03 07:30:00"))
add("03_transfers", subject_id=S, hadm_id=P1, transfer_id=39000121, eventtype="ED", careunit="Emergency Department",
    intime="2181-12-03 05:30:00", outtime="2181-12-03 07:30:00")
add("03_transfers", subject_id=S, hadm_id=P1, transfer_id=39000122, eventtype="admit", careunit="Medicine",
    intime="2181-12-03 07:30:00")
add("04_services", subject_id=S, hadm_id=P0, transfertime="2181-08-20 10:01:00", curr_service="GI")
add("04_services", subject_id=S, hadm_id=P1, transfertime="2181-12-03 07:31:00", curr_service="GI")
add("05_diagnoses_icd", subject_id=S, hadm_id=P0, seq_num=1, icd_code="K912", icd_version=10)
add("05_diagnoses_icd", subject_id=S, hadm_id=P0, seq_num=2, icd_code="K5090", icd_version=10)
add("11_procedures_icd", subject_id=S, hadm_id=P0, seq_num=1, chartdate=d("2181-08-22 14:00:00"), icd_code="02HV33Z",
    icd_version=10, storetime="2181-08-22 15:00:00")
lab(12001, S, P0, 7961, "cr", PR, "2181-08-28 06:00:00", "2181-08-28 07:00:00", 0.7)
lab(12011, S, P1, 7962, "wbc", PR, "2181-12-03 06:00:00", "2181-12-03 06:50:00", 14.6, "STAT")
lab(12012, S, P1, 7962, "crp", PR, "2181-12-03 06:00:00", "2181-12-03 07:10:00", 88, "STAT")
lab(12013, S, P1, 7962, "cr", PR, "2181-12-03 06:00:00", "2181-12-03 06:50:00", 0.9, "STAT")
lab(12014, S, P1, 7963, "lac", PR, "2181-12-03 06:00:00", "2181-12-03 06:15:00", 2.6, "STAT")
lab(12015, S, P1, 7964, "wbc", PR, "2181-12-05 06:00:00", "2181-12-05 07:00:00", 11.2)
lab(12016, S, P1, 7964, "crp", PR, "2181-12-05 06:00:00", "2181-12-05 07:20:00", 102)
lab(12017, S, P1, 7964, "cr", PR, "2181-12-05 06:00:00", "2181-12-05 07:00:00", 0.8)
CV, PE = 95001201, 95001202
CVT, PET = "BLOOD CULTURE (CENTRAL VENOUS CATHETER)", "BLOOD CULTURE (PERIPHERAL)"
micro(98301, S, P1, CV, PR, "2181-12-03 06:10:00", CVT, "2181-12-04 08:00:00", "Aerobic Bottle Gram Stain",
      comments="BUDDING YEAST.")
micro(98302, S, P1, PE, PR, "2181-12-03 06:20:00", PET, "2181-12-04 14:00:00", "Aerobic Bottle Gram Stain",
      comments="BUDDING YEAST.")
FIN = "2181-12-05 10:00:00"
micro(98303, S, P1, CV, PR, "2181-12-03 06:10:00", CVT, FIN, "Blood Culture, Routine", "CANDIDA GLABRATA")
susceptibility(98304, S, P1, CV, PR, "2181-12-03 06:10:00", CVT, FIN, "Blood Culture, Routine", "CANDIDA GLABRATA", [
    ("FLUCONAZOLE", "16", "=", 16, "SDD"), ("MICAFUNGIN", "0.03", "=", 0.03, "S")])
micro(98306, S, P1, PE, PR, "2181-12-03 06:20:00", PET, FIN, "Blood Culture, Routine", "CANDIDA GLABRATA",
      comments="SUSCEPTIBILITY TESTING PERFORMED ON SPECIMEN 95001201.")
rx(S, P1, 98001, 1, PR, "2181-12-03 08:00:00", "Cefepime", "CEFE2I", "2 g Vial", 2, "g", 3, "IV")
rx(S, P1, 98002, 2, PR, "2181-12-05 11:00:00", "Micafungin", "MICA100", "100 mg Vial", 100, "mg", 1, "IV")
rx(S, P1, 98003, 3, PR, "2181-12-03 20:00:00", "Parenteral Nutrition", "TPN", None, 1, "BAG", 1, "IV")
emar(S, P1, 98001, 1, ["2181-12-03 08:00:00", "2181-12-03 16:00:00", "2181-12-04 00:00:00", "2181-12-04 08:00:00",
                       "2181-12-04 16:00:00", "2181-12-05 00:00:00", "2181-12-05 08:00:00"], "Cefepime")
emar(S, P1, 98002, 8, ["2181-12-05 11:00:00"], "Micafungin")
c = vitals(19301, S, P1, "2181-12-03 05:40:00", wt=46)
c = vitals(c, S, P1, "2181-12-03 05:45:00", temp=39.0, hr=118, sbp=98, dbp=58, rr=22, spo2=96)
c = vitals(c, S, P1, "2181-12-04 08:00:00", temp=38.5, hr=108, sbp=102, dbp=60, rr=20, spo2=97)
vitals(c, S, P1, "2181-12-05 08:00:00", temp=38.1, hr=102, sbp=104, dbp=62, rr=18, spo2=97)
note("16_discharge", "90000012-DS-1", S, P0, "DS", 1, "2181-08-29 00:00:00", "2181-08-29 14:00:00",
     "Name:  ___                     Unit No:   ___\n\nSex:   F\n\nService: MEDICINE (GASTROENTEROLOGY)\n\n"
     "Allergies:\nIodinated contrast (hives)\n\nChief Complaint:\nHigh-output stoma, weight loss\n\n"
     "Past Medical History:\n- Crohn's disease s/p multiple small bowel resections\n- Short bowel syndrome\n\n"
     "Brief Hospital Course:\nShort bowel syndrome with dehydration.  Right basilic PICC placed 8/22 for home\n"
     "parenteral nutrition.  Creatinine 0.7.\n\nDischarge Medications:\n1. Home parenteral nutrition via PICC\n\n"
     "Discharge Diagnosis:\nShort bowel syndrome\n")
note("20_progress_notes", "90000012-PN-1", S, P1, "Admission Note", 1, "2181-12-03 08:00:00", "2181-12-03 08:30:00",
     "63-year-old woman with Crohn's disease and short bowel syndrome on home parenteral nutrition via right arm\n"
     "PICC presented with fever 39.0 C and rigors during the nightly infusion.  PICC site without erythema.\n"
     "Blood cultures drawn from PICC and peripheral vein.\nAllergies: iodinated contrast (hives).\n"
     "Plan: cefepime 2 g IV q8h, continue parenteral nutrition.\n")
note("20_progress_notes", "90000012-PN-2", S, P1, "Progress Note", 2, "2181-12-05 11:30:00", "2181-12-05 11:45:00",
     "Blood cultures (12/3) final: Candida glabrata in both PICC and peripheral sets.\n"
     "Fluconazole MIC 16 (SDD), micafungin MIC 0.03 (S).\n"
     "Micafungin 100 mg IV q24h started 11:00.  PICC remains in place.\n")
add("24_allergies", allergy_id=12, subject_id=S, status="ALLERGY", allergen="Iodinated Contrast Media",
    reaction="hives", entered_time="2181-08-20 10:00:00")


def main() -> None:
    wb = openpyxl.load_workbook(XLSX)
    ids = {str(r[0].value) for r in wb["01_patients"].iter_rows(min_row=2)}
    if "90000009" in ids:
        sys.exit("이미 추가됨 (환자 90000009 있음)")
    ws = wb["09_prescriptions"]
    col = [c.value for c in ws[1]].index("rx_row_id")
    _rx_row[0] = max((r[col] for r in ws.iter_rows(min_row=2, values_only=True) if r[col] is not None), default=0)
    for row in base.ROWS.get("09_prescriptions", []):
        _rx_row[0] += 1
        row["rx_row_id"] = _rx_row[0]
    for sheet, rows in base.ROWS.items():
        ws = wb[sheet]
        hdr = [c.value for c in ws[1]]
        for row in rows:
            unknown = set(row) - set(hdr)
            assert not unknown, (sheet, unknown)
            ws.append([row.get(h) for h in hdr])
    wb.save(XLSX)
    print({k: len(v) for k, v in base.ROWS.items()})


if __name__ == "__main__":
    main()
