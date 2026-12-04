// 백엔드 응답 타입 (backend/api.py, nodes/common.py build_review, support/cards.py build_cards)

// 백엔드 주소 (synapdoc-ui/.env.local 의 VITE_API_URL 로 바꿀 수 있다)
export const API = import.meta.env.VITE_API_URL ?? 'http://localhost:8000';

// 피의뢰과(감염내과 고정) 소속 교수진
export const INFECTIOUS_DISEASE_PROFESSORS = ['이서준', '강성욱', '정하윤', '김지현'] as const;

export interface ConsultRequest {
  subject_id: number;
  requesting_dept: string;
  requester: string;
  urgency: string;
  recipient: string;
  as_of: string;
  request_text: string;
  diagnosis: string;
}

export type Verdict = '일치' | '의뢰의 기재' | '불일치' | '근거 없음' | null;

export interface Sentence {
  sid: string;
  text: string;
  evidence_ids: string[];
  source: string;
  verdict: Verdict;
  reason: string;
}

export interface Section {
  key: string;
  title: string;
  sentences: Sentence[];
}

export interface Question {
  text: string;
  origin: string;   // requester | agent | added
  reason: string;
}

// --- 카드 4장 (DB 값 그대로, LLM 없음) ---
// 같은 항생제의 결과가 검체·집락마다 다를 때만 채워지는 출처 (옛 저장본에는 없음)
export interface Source { type: string; collected: string; isolate: number | null }
// interp: 판정 값 원문 (R, S, I, P …). ids: 근거 행 번호 (옛 저장본에는 없음)
export interface Susceptibility { ab: string; interp: string | null; mic: string; ids?: number[]; sources?: Source[] }
export interface Isolate {
  organism: string;
  notes: string[];
  reported: string;
  specimens: { type: string; collected: string }[];
  current: Susceptibility[];
  s: Susceptibility[];
  s_more: Susceptibility[];
  r: Susceptibility[];
}
export interface Point { time: string; value: number; id?: number }
export interface Series { label: string; unit: string | null; values: Point[] }
export interface Antibiotic {
  pharmacy_id: number;
  drug: string;
  dose: string;
  route: string;
  freq: string;
  start: string;
  stop: string | null;
  // 균별 감수성 결과 (약품 마스터의 감수성 표기로 연결, 판정 값 원문). 옛 저장본은 'R' | 'S' | null 글자
  susceptibility: { organism: string; interp: string | null; mic: string; sources?: Source[] }[] | 'R' | 'S' | null;
  ast_linked?: boolean;   // 약품 마스터에 감수성 표기가 있는지
  doses: number;
  first_admin: string | null;
  last_admin: string | null;
  minutes_before: number | null;
  held: string | null;
}
// 중환자실 주입 기록 (inputevents). 처방과 잇지 않고 항목 이름별로 원문 그대로. 줄 수는 투여 횟수가 아님
export interface IcuInput {
  label: string;
  rows: { id: number; start: string; end: string | null; status: string | null; amount: number | null;
          unit: string | null; rate: number | null; rate_unit: string | null }[];
}
// 활력징후 한 칸: 같은 역할의 항목이 여럿일 수 있어 목록 (섭씨·화씨 체온 등). 단위는 기록 그대로
// 옛 저장본은 숫자 하나 (단위 없음)
export interface Reading { value: number | null; unit: string }
export type VitalCell = Reading[] | number;
export interface Vitals { time: string; temp?: VitalCell; hr?: VitalCell; sbp?: VitalCell; dbp?: VitalCell; rr?: VitalCell; spo2?: VitalCell }
// 기간 중 가장 높은 체온: 단위마다 하나 (옛 저장본은 Point 하나)
export interface TempMax { time: string; value: number; unit: string }
export interface Cards {
  periods: { micro: number; abx: number; labs: number; vitals: number };   // 카드마다 보는 기간 (일)
  header: {
    subject_id: number; gender: string | null; age: number | null; weight: string | null;
    admittime: string | null; dept: string | null; ward: string | null; as_of: string;
    urgency: string; requesting_dept: string; requester: string; recipient: string; diagnosis: string;
  };
  pathogen: {
    status: 'identified' | 'gram' | 'pending' | 'none';
    isolates: Isolate[];
    others: { type: string; test: string; result: string; collected: string; reported: string }[];
    site_labs: Series[];
  };
  antibiotics: {
    current: Antibiotic[]; recent: Antibiotic[];
    // 분류는 있지만 항균제·승압제·비전신 항감염제가 아닌 진행 중 처방. 옛 저장본(문자열 하나)은 이름만
    others: (string | { drug: string; dose: string; route?: string | null; start: string })[];
    unclassified?: { drug: string; start: string; stop: string | null }[];   // 약품 마스터에 분류 없는 처방 (옛 저장본에는 없음)
    // 그 밖의 항감염제 처방 (전신 아님: 국소·안과·비흡수 경구 등). 감수성 연결 없음 (옛 저장본에는 없음)
    other_antiinfectives?: { drug: string; route: string | null; start: string; stop: string | null }[];
    icu_inputs?: IcuInput[];   // 중환자실 항균제 주입 기록 (옛 저장본에는 없음)
  };
  severity: {
    pressors: { drug: string; dose: string; start: string }[];
    pressor_inputs?: IcuInput[];   // 중환자실 승압제 주입 기록, 활력징후 기간 (옛 저장본에는 없음)
    vitals: Vitals | null;
    lowest_bp: Vitals | null;
    tmax: TempMax[] | Point | null;
    vitals_series?: Series[];   // 활력징후 추이 (역할별, 옛 저장본에는 없음)
    labs: Series[];
    extra_labs: Series[];   // 의뢰 내용에 따라 조회한 추가 검사
  };
  safety: {
    creatinine: { latest: Point; baseline: Point; baseline_past: boolean; trend: Point[]; ratio: number | null } | null;
    crcl?: number | null;   // 신기능 추정치 (Cockcroft-Gault). 계산 불가면 null, 옛 저장본에는 칸 자체가 없음
    weight: { value: string; time: string } | null;
    // 기록의 알레르기 줄 원문, 기록 종류(경과기록/퇴원요약지), 작성 시각, 기록 ID. 줄이 없으면 null
    allergy: { text: string; kind: string; time: string; source: string } | null;
    // 알레르기 목록 (구조화된 기록. status: ALLERGY | NKA). 옛 저장본에는 없음
    allergy_list?: { status: string; allergen: string | null; reaction: string | null; entered: string }[];
    // 옛 저장본의 칸 (2026-11-25 이전 발송분). 새 카드에는 없음
    allergies?: string | null;
    allergy_recorded?: boolean;
    allergy_source?: string | null;
  };
}

export interface Review {
  request: ConsultRequest;
  is_reconsult: boolean;
  sections: Section[];
  cards: Cards | null;
  questions: Question[];
  crosscheck: { fact: string; verdict: string; evidence_ids: string[]; note: string }[];
  checklist: { key: string; item: string; required: boolean; status: string }[];
  warnings: { sid: string; verdict: string; reason: string }[];
  evidence: Record<string, { text: string; table: string; time: string }>;
  retry_count: number;
  summary_issues?: string[];   // 핵심 요약 점검에서 재생성 후에도 남은 문제
}

export interface ConsultView {
  thread_id: string;
  status: string;
  review: Review;
  consult_id?: number;
  document?: { text: string };
  mail?: { result?: { dry_run?: boolean; sent?: boolean } };
  memo?: string;
  sent_at?: string | null;
  replies?: { reply_id: number; replier: string; replied_at: string; text: string }[];
}

export const api = async <T,>(path: string, body?: unknown): Promise<T> => {
  const res = await fetch(`${API}${path}`, body === undefined ? undefined : {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body)
  });
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}));
    throw new Error(detail.detail ?? `요청 실패 (${res.status})`);
  }
  return res.json();
};
