-- 협진 의뢰서 생성·검증 시스템용 가상 EMR 스키마
--
-- 에이전트가 실제로 읽는 DB(medical_ai/backend/support/test/test.sqlite)와 같은 구조.
-- 테이블·컬럼 이름 기준: MIMIC-IV (hosp, icu, note 모듈). 일부 컬럼은 현재 조회 코드가 쓰지 않음.
--   [확장] = MIMIC-IV 에 없는 테이블이나 컬럼
--
-- 시간 규칙
--   charttime = 일이 일어난 시각 (채혈, 측정, 투여, 작성 대상 시각)
--   storetime = 기록이 조회 가능해진 시각 (검사 결과 보고, 노트 서명)
--   기준 시점 필터: storetime(없으면 charttime) <= 기준 시점인 기록만 대상.
--   예외 (기록 시각 칸이 없는 테이블)
--     prescriptions: starttime <= 기준 시점 (처방 시작 시각)
--     inputevents: storetime(없으면 starttime) <= 기준 시점 이고 starttime <= 기준 시점
--       (MIMIC 은 주입 기록을 미리 적는 경우가 있어 storetime 이 starttime 보다 앞설 수 있음)
--     microbiologyevents: 채취 시각(charttime)이 없는 행은 기간을 채취일(chartdate)의 날짜로 비교
--       (00:00 으로 시각을 만들지 않음. 같은 날이면 포함)
--     procedures_icd: storetime([확장]) <= 기준 시점, 없으면 chartdate < 기준 시점의 날짜 (날짜만 있으므로 같은 날은 제외)
--     diagnoses_icd: 기준 시점 전에 퇴원한 입원의 것만 (진단 코드는 퇴원 후에 부여)
--     allergies([확장]): entered_time <= 기준 시점 < resolved_time
--
-- 제약(필수 값, 외래키) 수준: 실제 MIMIC-IV 데이터가 지키는 수준까지만. 가상 데이터(test.xlsx)에만
-- 필요한 더 엄격한 검사(투여 기록의 pharmacy_id 가 처방에 있는지 등)는 적재 스크립트 담당.
--
-- 이 파일 = EMR DB 구조의 기준. 적재 스크립트(support/test/load_test.py)가
-- 이 파일로 테이블을 만든 뒤 test.xlsx (탭 하나 = 테이블 하나) 의 데이터를 적재.
--     python -m support.test.load_test
-- DDL(테이블 정의) 문법: SQLite 와 PostgreSQL 양쪽에서 실행되는 것만 사용.
-- 조회 코드(support/db.py 등)에 SQLite 전용 문법(sqlite_master, group_concat 등) 사용 구간 있음.
-- 협진 이력(에이전트가 쓰는 DB) 스키마: 따로 support/consults.sql.

------------------------------------------------------------
-- 1. 환자 / 입원 (hosp)
------------------------------------------------------------
CREATE TABLE patients (
    subject_id          INT PRIMARY KEY,
    gender              CHAR(1) NOT NULL,          -- M / F
    anchor_age          INT NOT NULL,              -- anchor_year 시점의 나이
    anchor_year         INT NOT NULL,              -- 나이 = anchor_age + (기준 연도 - anchor_year)
    anchor_year_group   TEXT,
    dod                 DATE                       -- 사망일
);

CREATE TABLE admissions (
    subject_id          INT NOT NULL REFERENCES patients,
    hadm_id             INT PRIMARY KEY,
    admittime           TIMESTAMP NOT NULL,
    dischtime           TIMESTAMP,                 -- 재원 중이면 NULL
    deathtime           TIMESTAMP,
    admission_type      TEXT,                      -- ELECTIVE, EW EMER. ...
    admit_provider_id   TEXT,
    admission_location  TEXT,
    discharge_location  TEXT,
    insurance           TEXT,
    language            TEXT,
    marital_status      TEXT,
    race                TEXT,
    edregtime           TIMESTAMP,
    edouttime           TIMESTAMP,
    hospital_expire_flag INT
);

-- 병동·ICU 이동 기록
CREATE TABLE transfers (
    subject_id          INT NOT NULL REFERENCES patients,
    hadm_id             INT REFERENCES admissions,
    transfer_id         INT PRIMARY KEY,
    eventtype           TEXT NOT NULL,             -- ED / admit / transfer / discharge
    careunit            TEXT,                      -- Surgery, Neuro SICU ... (discharge 행은 NULL)
    intime              TIMESTAMP NOT NULL,
    outtime             TIMESTAMP
);

-- [확장] 진료과 마스터: 진료과 코드 → 이름 (병원의 진료과 마스터에 해당)
CREATE TABLE d_services (
    service             TEXT PRIMARY KEY,          -- SURG, OMED, MED ...
    name                TEXT NOT NULL              -- 외과, 혈액종양내과, 내과 ...
);

-- 진료과 이동 기록 (이름은 d_services)
CREATE TABLE services (
    subject_id          INT NOT NULL REFERENCES patients,
    hadm_id             INT NOT NULL REFERENCES admissions,
    transfertime        TIMESTAMP NOT NULL,
    prev_service        TEXT REFERENCES d_services,
    curr_service        TEXT NOT NULL REFERENCES d_services,   -- SURG, OMED, MED, NSURG, ORTHO, PULM ...
    PRIMARY KEY (hadm_id, transfertime)
);

-- [확장] 알레르기 목록 (구조화된 알레르기 기록. 기록 글의 'Allergies:' 줄과 별도 출처)
--   status: 'ALLERGY' (알레르기 있음, allergen·reaction 기록) | 'NKA' (알레르기 없음으로 확인)
--   등록 시각 ≤ 기준 시점 < 해제 시각(없으면 유지)인 행만 유효
CREATE TABLE allergies (
    allergy_id          INT PRIMARY KEY,
    subject_id          INT NOT NULL REFERENCES patients,
    status              TEXT NOT NULL CHECK (status IN ('ALLERGY', 'NKA')),
    allergen            TEXT,                      -- Sulfa (Sulfonamide Antibiotics), Penicillins ...
    reaction            TEXT,                      -- rash, nausea, vomiting ...
    entered_time        TIMESTAMP NOT NULL,        -- 등록 시각
    resolved_time       TIMESTAMP                  -- 해제 시각 (NULL = 유지)
);

------------------------------------------------------------
-- 2. 진단 / 처치 (hosp)
------------------------------------------------------------
CREATE TABLE d_icd_diagnoses (
    icd_code            TEXT NOT NULL,
    icd_version         INT NOT NULL,              -- 9 / 10
    long_title          TEXT NOT NULL,
    PRIMARY KEY (icd_code, icd_version)
);

-- 진단 코드 부여 시점: 퇴원 시. 그래서 입원 중인 현재 입원은 행 없음이 정상.
CREATE TABLE diagnoses_icd (
    subject_id          INT NOT NULL REFERENCES patients,
    hadm_id             INT NOT NULL REFERENCES admissions,
    seq_num             INT NOT NULL,
    icd_code            TEXT NOT NULL,
    icd_version         INT NOT NULL,
    PRIMARY KEY (hadm_id, seq_num),
    FOREIGN KEY (icd_code, icd_version) REFERENCES d_icd_diagnoses
);

CREATE TABLE d_icd_procedures (
    icd_code            TEXT NOT NULL,
    icd_version         INT NOT NULL,
    long_title          TEXT NOT NULL,
    PRIMARY KEY (icd_code, icd_version)
);

CREATE TABLE procedures_icd (
    subject_id          INT NOT NULL REFERENCES patients,
    hadm_id             INT NOT NULL REFERENCES admissions,
    seq_num             INT NOT NULL,
    chartdate           DATE NOT NULL,
    icd_code            TEXT NOT NULL,
    icd_version         INT NOT NULL,
    storetime           TIMESTAMP,                 -- [확장] 기록 시각 (조건은 파일 머리의 시간 규칙 참고)
    PRIMARY KEY (hadm_id, seq_num),
    FOREIGN KEY (icd_code, icd_version) REFERENCES d_icd_procedures
);

------------------------------------------------------------
-- 3. 검사 / 미생물 (hosp)
------------------------------------------------------------
CREATE TABLE d_labitems (
    itemid              INT PRIMARY KEY,
    label               TEXT,                      -- White Blood Cells, Creatinine, Absolute Neutrophil Count ...
    fluid               TEXT,                      -- Blood, Urine, Joint Fluid (MIMIC 마스터에도 빈 항목이 있음)
    category            TEXT
);

CREATE TABLE labevents (
    labevent_id         INT PRIMARY KEY,
    subject_id          INT NOT NULL REFERENCES patients,
    hadm_id             INT REFERENCES admissions, -- 과거 입원의 기저치도 포함
    specimen_id         INT,
    itemid              INT NOT NULL REFERENCES d_labitems,
    order_provider_id   TEXT,
    charttime           TIMESTAMP NOT NULL,        -- 채혈 시각
    storetime           TIMESTAMP,                 -- 결과 보고 시각
    value               TEXT,
    valuenum            NUMERIC,
    valueuom            TEXT,
    ref_range_lower     NUMERIC,
    ref_range_upper     NUMERIC,
    flag                TEXT,                      -- abnormal / NULL
    priority            TEXT,
    comments            TEXT
);

-- 균 1개 × 항생제 1개 = 1행 (MIMIC 구조 그대로). 같은 검체는 micro_specimen_id 로 묶음.
-- 배양 진행 중·그람 염색·무성장: org_name NULL, 결과는 comments 참고.
CREATE TABLE microbiologyevents (
    microevent_id       INT PRIMARY KEY,
    subject_id          INT NOT NULL REFERENCES patients,
    hadm_id             INT REFERENCES admissions,
    micro_specimen_id   INT NOT NULL,
    order_provider_id   TEXT,
    chartdate           TIMESTAMP,
    charttime           TIMESTAMP,                 -- 채취 시각
    spec_itemid         INT,
    spec_type_desc      TEXT NOT NULL,             -- BLOOD CULTURE, SPUTUM, JOINT FLUID ...
    test_seq            INT,
    storedate           TIMESTAMP,
    storetime           TIMESTAMP,                 -- 보고 시각 (예비 보고와 최종 보고가 다른 행)
    test_itemid         INT,
    test_name           TEXT,                      -- Blood Culture, Routine / GRAM STAIN ...
    org_itemid          INT,
    org_name            TEXT,
    isolate_num         INT,
    quantity            TEXT,
    ab_itemid           INT,
    ab_name             TEXT,
    dilution_text       TEXT,
    dilution_comparison TEXT,                      -- <= / = / >=
    dilution_value      NUMERIC,                   -- MIC
    interpretation      TEXT,                      -- S / I / R
    comments            TEXT                       -- ESBL producer, CRE, PENDING. ...
);

------------------------------------------------------------
-- 4. 처방 / 투여 (hosp)
------------------------------------------------------------
-- [확장] 약품 분류 마스터: 병원이 정한 분류 이름과 카드 역할
--   card: 'antimicrobial' → 항생제, 'pressor' → 승압제,
--         'other_antiinfective' → 전신 투여가 아닌 항감염제 (국소·안과·비흡수 경구 등, 감수성 연결 없음),
--         NULL → 카드 역할 없음
--   분류 판단은 이름(글자)이 아니라 이 칸 기준 (오타·확장에 안전). 값은 CHECK 로 제한
CREATE TABLE d_drug_classes (
    drug_class          TEXT PRIMARY KEY,          -- 항균제, 승압제, 항응고제 ...
    card                TEXT CHECK (card IN ('antimicrobial', 'pressor', 'other_antiinfective'))
);

-- [확장] 약품 마스터: 약품 코드 → 이름, 분류 (처방 → 약품 코드 → 약품 마스터 → 분류 마스터)
--   drug_class 는 분류 마스터를 가리킴 → 오타·없는 분류는 적재 단계에서 외래키 오류
--   처방의 약품 코드가 비거나 분류가 없어도 행 유지 (버리지 않음)
CREATE TABLE d_drugs (
    formulary_drug_cd   TEXT PRIMARY KEY,          -- CEFA2I, PIPT4.5 ...
    drug_name           TEXT NOT NULL,             -- Cefazolin 2 g Vial
    drug_class          TEXT REFERENCES d_drug_classes,  -- 항균제, 승압제, 항응고제 ...
    ast_name            TEXT                       -- 감수성 결과(microbiologyevents.ab_name)의 표기. 정확히 같은 이름으로만 연결
                                                   -- (예: PIPT4.5 → PIPERACILLIN/TAZO). 비면 연결 대상 없음
);

-- 처방 하나(pharmacy_id)가 여러 행일 수 있음 (MIMIC: 주약 MAIN + 희석 수액 BASE + 첨가제 ADDITIVE).
-- 그래서 행마다 [확장] 행 번호 부여.
CREATE TABLE prescriptions (
    rx_row_id           INT NOT NULL PRIMARY KEY,  -- [확장] 행 번호 (MIMIC 에는 행 ID 가 없음)
    subject_id          INT NOT NULL REFERENCES patients,
    hadm_id             INT NOT NULL REFERENCES admissions,
    pharmacy_id         INT NOT NULL,              -- 처방 번호 (구성 행끼리 같은 값)
    poe_id              TEXT,
    poe_seq             INT,
    order_provider_id   TEXT,
    starttime           TIMESTAMP NOT NULL,
    stoptime            TIMESTAMP,                 -- NULL = 유지 중
    drug_type           TEXT,                      -- MAIN / BASE / ADDITIVE
    drug                TEXT NOT NULL,
    formulary_drug_cd   TEXT REFERENCES d_drugs,  -- 약품 코드 → d_drugs
    gsn                 TEXT,
    ndc                 TEXT,
    prod_strength       TEXT,
    form_rx             TEXT,
    dose_val_rx         TEXT,                      -- 4.5 (MIMIC 은 글자로 저장)
    dose_unit_rx        TEXT,                      -- g
    form_val_disp       TEXT,
    form_unit_disp      TEXT,
    doses_per_24_hrs    NUMERIC,                   -- 4 = 하루 4회 (q6h)
    route               TEXT                       -- IV, PO, SC ...
);

-- 병동 투약 기록 (eMAR: 마지막 투여 시각, 보류(Not Given) 등)
--   pharmacy_id: 처방 번호. MIMIC 에서는 약제부(pharmacy) 테이블을 가리켜 처방에 없는 번호도 있으므로 외래키 없음
--   처방과의 연결 키는 pharmacy_id (약 이름으로 연결하지 않음)
CREATE TABLE emar (
    subject_id          INT NOT NULL REFERENCES patients,
    hadm_id             INT REFERENCES admissions,  -- MIMIC 에는 입원 밖 기록도 있음
    emar_id             TEXT PRIMARY KEY,
    emar_seq            INT,
    poe_id              TEXT,
    pharmacy_id         INT,
    enter_provider_id   TEXT,
    charttime           TIMESTAMP NOT NULL,
    medication          TEXT,                      -- MIMIC 에는 빈 값도 있음 (수액 확인·시작·중지 기록 등)
    event_txt           TEXT,                      -- Administered / Not Given / Started / Stopped
    scheduletime        TIMESTAMP,
    storetime           TIMESTAMP
);

------------------------------------------------------------
-- 5. 활력징후 (icu)
------------------------------------------------------------
-- 활력징후와 중환자실 주입 항목의 마스터
--   card([확장]): 'antimicrobial' → 중환자실 항생제 주입 기록, 'pressor' → 중환자실 승압제 주입 기록,
--     활력징후·체중 항목 → 'temperature' | 'heart_rate' | 'bp_systolic' | 'bp_diastolic' | 'resp_rate' | 'spo2' | 'weight'.
--     NULL → 카드 역할 없음
--   역할 판단은 이름이나 MIMIC 의 category 가 아니라 이 칸 기준. 같은 역할에 항목이 여럿이어도 됨 (예: 섭씨·화씨 체온)
CREATE TABLE d_items (
    itemid              INT PRIMARY KEY,
    label               TEXT NOT NULL,             -- Temperature Celsius, Heart Rate, Admission Weight (Kg) ...
    category            TEXT,
    unitname            TEXT,
    card                TEXT CHECK (card IN ('antimicrobial', 'pressor', 'temperature', 'heart_rate', 'bp_systolic',
                                             'bp_diastolic', 'resp_rate', 'spo2', 'weight'))   -- [확장]
);

-- [확장] MIMIC 은 ICU 체류(stay_id)에만 기록하지만, 여기서는 병동 환자의 활력징후도 포함.
CREATE TABLE chartevents (
    chartevent_id       INT PRIMARY KEY,           -- [확장] MIMIC 에는 행 ID 가 없음
    subject_id          INT NOT NULL REFERENCES patients,
    hadm_id             INT NOT NULL REFERENCES admissions,
    charttime           TIMESTAMP NOT NULL,
    storetime           TIMESTAMP,
    itemid              INT NOT NULL REFERENCES d_items,
    value               TEXT,
    valuenum            NUMERIC,
    valueuom            TEXT
);

-- 중환자실 주입 기록 (항생제, 승압제, 수액). 처방으로 잇는 번호 없음 (orderid 는 이 테이블 안에서만 쓰는 번호).
--   행 하나 ≠ 투여 1회 (용량 변경마다 행이 생김)
CREATE TABLE inputevents (
    inputevent_id       INT NOT NULL PRIMARY KEY,  -- [확장] MIMIC 에는 행 ID 가 없음
    subject_id          INT NOT NULL REFERENCES patients,
    hadm_id             INT REFERENCES admissions,
    stay_id             INT,
    starttime           TIMESTAMP NOT NULL,
    endtime             TIMESTAMP,
    storetime           TIMESTAMP,                 -- 기록 시각 (시작보다 앞설 수 있음)
    itemid              INT NOT NULL REFERENCES d_items,
    amount              NUMERIC,
    amountuom           TEXT,
    rate                NUMERIC,
    rateuom             TEXT,
    orderid             INT,
    linkorderid         INT,
    statusdescription   TEXT                       -- FinishedRunning / ChangeDose/Rate / Paused / Stopped / Bolus
);

------------------------------------------------------------
-- 6. 임상 노트 (note)
------------------------------------------------------------
-- 알레르기: 구조화된 목록은 allergies([확장]), 기록 글의 알레르기 줄은 퇴원요약지·입원기록 본문 (MIMIC 은 본문만).
CREATE TABLE discharge (
    note_id             TEXT PRIMARY KEY,          -- 90000001-DS-3
    subject_id          INT NOT NULL REFERENCES patients,
    hadm_id             INT NOT NULL REFERENCES admissions,
    note_type           TEXT NOT NULL,             -- DS
    note_seq            INT,
    charttime           TIMESTAMP,
    storetime           TIMESTAMP,
    text                TEXT NOT NULL
);

CREATE TABLE radiology (
    note_id             TEXT PRIMARY KEY,          -- 90000001-RR-12
    subject_id          INT NOT NULL REFERENCES patients,
    hadm_id             INT NOT NULL REFERENCES admissions,
    note_type           TEXT NOT NULL,             -- RR
    note_seq            INT,
    charttime           TIMESTAMP,                 -- 촬영 시각
    storetime           TIMESTAMP,                 -- 판독 서명 시각
    text                TEXT NOT NULL
);

-- [확장] 입원기록과 경과기록. MIMIC-IV note 모듈에 없어 discharge 와 같은 구조로 제작.
CREATE TABLE progress_notes (
    note_id             TEXT PRIMARY KEY,          -- 90000001-PN-2
    subject_id          INT NOT NULL REFERENCES patients,
    hadm_id             INT NOT NULL REFERENCES admissions,
    note_type           TEXT NOT NULL,             -- Admission Note / Progress Note
    note_seq            INT,
    charttime           TIMESTAMP,
    storetime           TIMESTAMP,
    text                TEXT NOT NULL
);

------------------------------------------------------------
-- 인덱스: 모든 조회가 (환자, 시점) 기준
------------------------------------------------------------
CREATE INDEX idx_labevents_subject_time    ON labevents          (subject_id, storetime);
CREATE INDEX idx_micro_subject_time        ON microbiologyevents (subject_id, storetime);
CREATE INDEX idx_prescriptions_subject     ON prescriptions      (subject_id, starttime);
CREATE INDEX idx_prescriptions_order       ON prescriptions      (pharmacy_id);
CREATE INDEX idx_inputevents_subject_time  ON inputevents        (subject_id, starttime);
CREATE INDEX idx_emar_subject_time         ON emar               (subject_id, COALESCE(storetime, charttime));
CREATE INDEX idx_chartevents_subject_time  ON chartevents        (subject_id, storetime);
CREATE INDEX idx_discharge_subject         ON discharge          (subject_id, storetime);
CREATE INDEX idx_radiology_subject         ON radiology          (subject_id, storetime);
CREATE INDEX idx_progress_subject          ON progress_notes     (subject_id, storetime);
