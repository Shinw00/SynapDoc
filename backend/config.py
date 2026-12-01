"""고정 설정값

- 수신과, 횟수 상한 (수집 단계 도구·LLM 호출, 재생성 횟수)
- 감염내과 체크리스트 항목표와 의뢰서 섹션
- 영문 낱말 검사 제외 목록 (검증 단계)
- 수신 교수 → 메일 주소
"""

TARGET_DEPT = "감염내과"

MAX_TOOL_CALLS = 12      # 3단계(수집) 에이전트의 도구 호출 상한
MAX_MODEL_CALLS = 8      # 3단계(수집) 에이전트의 LLM 호출 상한
MAX_REVISE = 2           # 7단계(재생성) 최대 횟수

# 감염내과 협진 의뢰 체크리스트 항목표 (2단계의 기본값)
#   - key, item: 항목 키, 이름
#   - required: 필수 여부
#   - tool: 이 항목을 채우는 도구
#   - days: 기준 시점부터 거슬러 볼 일수
#   - labs: get_labs 의 검사 이름 (d_labitems.label 에 포함되는 글자)
#   - scope: get_labs 의 범위. current(현재 입원) | past(과거 입원)
CHECKLIST = [
    {"key": "microbiology", "item": "배양 및 항생제 감수성", "required": True,
     "tool": "get_microbiology", "days": 14},
    {"key": "antibiotics", "item": "현재·최근 처방 (항생제 포함)", "required": True,
     "tool": "get_prescriptions", "days": 14},
    {"key": "inflammation", "item": "염증 수치 추이 (WBC, CRP, Lactate)", "required": True,
     "tool": "get_labs", "days": 7,
     "labs": ["White Blood Cells", "C-Reactive Protein", "Lactate"], "scope": "current"},
    {"key": "renal", "item": "신기능 (크레아티닌)", "required": True,
     "tool": "get_labs", "days": 7, "labs": ["Creatinine"], "scope": "current"},
    {"key": "renal_baseline", "item": "신기능 기저치 (과거 입원)", "required": True,
     "tool": "get_labs", "days": 0, "labs": ["Creatinine"], "scope": "past"},
    {"key": "allergy", "item": "약물 알레르기", "required": True,
     "tool": "get_past_records"},
    {"key": "administration", "item": "실제 투여 기록", "required": False,
     "tool": "get_administrations", "days": 14},
    {"key": "imaging", "item": "감염 부위 영상 판독", "required": False,
     "tool": "get_radiology", "days": 14},
    {"key": "history", "item": "기저질환·과거력", "required": False,
     "tool": "get_past_records"},
    {"key": "admission", "item": "현재 입원 정보 (입원일, 진료과, 나이, 성별)", "required": True,
     "tool": "get_admission_info"},
    {"key": "vitals", "item": "활력징후 (체온, 혈압, 맥박)", "required": True,
     "tool": "get_vitals", "days": 3},
    {"key": "procedure", "item": "수술·시술 이력", "required": True,
     "tool": "get_procedures"},
    {"key": "progress", "item": "입원 진단과 임상 경과 (입원기록, 경과기록)", "required": True,
     "tool": "get_progress_notes"},
]

TOOL_NAMES = ["get_microbiology", "get_prescriptions", "get_administrations", "get_labs",
              "get_radiology", "get_past_records", "get_admission_info", "get_vitals",
              "get_procedures", "get_progress_notes"]

# 의뢰서 섹션 (AI 작성)
#   - 재협진이면 맨 앞에 PRIOR_SECTION 추가
#   - 미생물, 항생제, 검사 수치, 신기능, 알레르기: 섹션이 아니라 카드 (support/cards.py, DB 값 그대로)
#   - SUMMARY_KEYS: 카드 위에 펼쳐 보이는 섹션. 나머지는 '자세히 보기'로 접음
#     (frontend/src/ConsultDoc.tsx 에도 같은 값이 따로 있음. 여기를 바꾸면 거기도 같이)
SECTIONS = [
    ("reason", "핵심 요약"),
    ("history", "진단 및 주요 병력"),
    ("course", "현 입원 경과"),
    ("imaging", "영상·시술 소견"),
]
PRIOR_SECTION = ("prior", "이전 협진 요약 및 신규 경과")
SUMMARY_KEYS = ("prior", "reason")

# 영문 낱말 검사 제외 목록 (일반 용어)
IGNORE_WORDS = {"with", "that", "from", "this", "level", "dose", "daily", "none"}

# 수신 교수 이름 → 메일 주소
#   - 시나리오의 교수는 가상 인물 → 팀원 주소 기입
#   - 목록에 없으면 .env 의 MAIL_TO_DEFAULT 로 발송
RECIPIENTS: dict[str, str] = {
    # "이서준": "teammate1@example.com",
    # "강성욱": "teammate2@example.com",
}
