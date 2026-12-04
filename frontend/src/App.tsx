import { useEffect, useState } from 'react';
import {
  FileText,
  Sparkles,
  Edit3,
  Check,
  Send,
  AlertCircle,
  AlertTriangle,
  ShieldCheck,
  Stethoscope,
  CheckCircle2,
  ClipboardList,
  Building2,
  Trash2,
  Undo2
} from 'lucide-react';

import ConsultDoc, { CardGrid } from './ConsultDoc';
import {
  API, INFECTIOUS_DISEASE_PROFESSORS, api,
  type Cards, type ConsultRequest, type ConsultView, type Review, type Section, type Sentence
} from './types';

const URGENCIES = ['응급', '긴급', '일반'] as const;

// 의뢰 교수: 로그인 기능이 없어 '이 화면에 로그인한 사람'을 고정값으로 둔다
const FIXED_REQUESTER = '박도윤';

const EMPTY_FORM: ConsultRequest = {
  subject_id: 0, requesting_dept: '', requester: FIXED_REQUESTER, urgency: '', recipient: '',
  as_of: '', request_text: '', diagnosis: ''
};

interface PatientSummary {
  subject_id: number;
  gender: string;
  age: number;
  weight: string | null;
  admittime: string;
  dept: string;
  ward: string | null;
  procedures: { date: string; name: string; full: string }[];
}

interface Scenario {
  key: string;
  request: ConsultRequest;
  patient: PatientSummary | null;
}

const VERDICT_STYLE: Record<string, string> = {
  일치: 'bg-emerald-50 text-emerald-700 border-emerald-300',
  '의뢰의 기재': 'bg-amber-50 text-amber-700 border-amber-300',
  불일치: 'bg-red-50 text-red-700 border-red-300',
  '근거 없음': 'bg-red-50 text-red-700 border-red-300',
  '확인 불가': 'bg-paper text-ink-soft border-hair'
};

// 발송 전 확인 맨 위에 모아 보여줄 것: 문장 검증 경고 + 수정 후 미검증 + 기록에서 못 찾은 항목 + 의뢰 메모-기록 불일치 + 핵심 요약 점검
// (지금까지 세 군데 흩어져 있던 것을 한눈에 보이게 모음. 새로 판단하는 건 없고, 이미 review 가 가진 결과를 모을 뿐)
// visibleWarnings: 지운 문장·빈 글로 고친 문장을 제외한 review.warnings (서버 원본은 그대로, 화면 표시만 거름)
// unverifiedCount: 원문과 실제로 달라졌지만 다시 검증되지 않은 문장 수
function AttentionSummary({ review, visibleWarnings, unverifiedCount }: {
  review: Review; visibleWarnings: Review['warnings']; unverifiedCount: number;
}) {
  const missingItems = review.checklist.filter((c) => c.status === 'none');
  const mismatchItems = review.crosscheck.filter((c) => c.verdict === '불일치');
  const attentionCount = visibleWarnings.length + missingItems.length + mismatchItems.length
    + (review.summary_issues?.length ?? 0) + unverifiedCount;
  return (
    <div className={`rounded-lg border-2 p-3 ${attentionCount > 0 ? 'bg-amber-50 border-amber-300' : 'bg-emerald-50 border-emerald-300'}`}>
      <div className="flex items-center gap-2">
        {attentionCount > 0
          ? <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0" />
          : <ShieldCheck className="w-4 h-4 text-emerald-600 shrink-0" />}
        <h5 className={`text-sm font-extrabold ${attentionCount > 0 ? 'text-amber-900' : 'text-emerald-900'}`}>
          {attentionCount > 0 ? `확인이 필요한 점 ${attentionCount}건` : '검증 통과'}
        </h5>
      </div>
      {attentionCount > 0 ? (
        <ul className="mt-1.5 space-y-1 text-xs text-amber-900">
          {visibleWarnings.length > 0 && (
            <li>· 문장 검증 경고 <b>{visibleWarnings.length}건</b> (아래 "근거·판정 보기"에서 확인)</li>
          )}
          {unverifiedCount > 0 && (
            <li>· 수정 후 미검증 <b>{unverifiedCount}건</b> (수정한 문장은 다시 검증되지 않습니다)</li>
          )}
          {mismatchItems.length > 0 && (
            <li>· 의뢰 메모가 기록과 다른 점 <b>{mismatchItems.length}건</b> (아래 "의뢰 메모 교차 확인"에서 확인)</li>
          )}
          {missingItems.length > 0 && (
            <li>· 기록에서 못 찾은 항목 <b>{missingItems.length}개</b>: {missingItems.map((c) => c.item.split(' (')[0]).join(', ')}</li>
          )}
          {(review.summary_issues?.length ?? 0) > 0 && (
            <li>· 핵심 요약 점검: {review.summary_issues!.join(' / ')}</li>
          )}
        </ul>
      ) : (
        <p className="mt-1 text-xs text-emerald-800">문장 검증·메모 대조·필수 항목 확인에서 걸린 게 없습니다.</p>
      )}
    </div>
  );
}

export default function App() {
  const [scenarios, setScenarios] = useState<Scenario[]>([]);
  const [scenarioIndex, setScenarioIndex] = useState<number>(-1);   // -1: 직접 입력
  const [form, setForm] = useState<ConsultRequest | null>(null);
  // 환자 기본 정보: 환자 ID + 기준 시점으로 EMR 을 조회해 채운다 (시나리오와 무관)
  const [idInput, setIdInput] = useState<string>('');
  const [patient, setPatient] = useState<PatientSummary | null>(null);
  const [lookup, setLookup] = useState<'idle' | 'loading' | 'ok' | 'not_admitted' | 'error'>('idle');
  const [lookupError, setLookupError] = useState<string>('');
  // 환자 기본 정보 블록: 조회 성공하면 접히고, 직접 펼쳐야 다시 보인다
  const [patientOpen, setPatientOpen] = useState<boolean>(false);
  // 카드만 보기: LLM 없이 EMR 원자료 카드 4장만 (초안 아님)
  const [cardsOnly, setCardsOnly] = useState<Cards | null>(null);
  const [cardsLoading, setCardsLoading] = useState<boolean>(false);

  const [isLoading, setIsLoading] = useState<boolean>(false);
  const [error, setError] = useState<string>('');
  const [dataWarning, setDataWarning] = useState<string>('');   // 엑셀을 고치고 DB 적재를 잊은 경우
  const [view, setView] = useState<ConsultView | null>(null);
  // 초안을 만들 때 쓴 주진단·응급도·의뢰과·의뢰 메모 (재생성 전까지 전송 여부 판단용)
  const [draftSnapshot, setDraftSnapshot] = useState<Pick<ConsultRequest, 'diagnosis' | 'urgency' | 'requesting_dept' | 'request_text'> | null>(null);
  // 초안이 생기면 입력 폼 전체를 접는다. true 면 펼친 상태 (수정하러 들어간 상태)
  const [formOpen, setFormOpen] = useState<boolean>(false);

  // 승인 전 의뢰의 수정 내용
  const [isEditing, setIsEditing] = useState<boolean>(false);
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [deleted, setDeleted] = useState<string[]>([]);
  const [rejectedQuestions, setRejectedQuestions] = useState<number[]>([]);
  const [addedQuestion, setAddedQuestion] = useState<string>('');
  const [memo, setMemo] = useState<string>('');
  const [openEvidence, setOpenEvidence] = useState<string | null>(null);
  const [openSentence, setOpenSentence] = useState<string | null>(null);   // 읽기 모드에서 누른 문장
  const [showAudit, setShowAudit] = useState<boolean>(false);              // 근거·판정 보기 (점검 모드)
  const [isModalOpen, setIsModalOpen] = useState<boolean>(false);

  const scenario = scenarioIndex >= 0 ? scenarios[scenarioIndex] : undefined;
  const review = view?.review;
  const isAwaiting = view?.status === 'awaiting_approval';
  const hasDraft = !!review;          // 초안(또는 확정본)이 있으면 문서 중심 화면으로 전환
  const formExpanded = !hasDraft || formOpen;   // 초안 전엔 항상 펼침, 생기면 접힌 바 기본
  const patientExpanded = lookup !== 'ok' || patientOpen;

  useEffect(() => {
    api<Scenario[]>('/scenarios')
      .then((list) => {
        setScenarios(list);
        if (list.length) applyScenario(list, 0);
        else setForm({ ...EMPTY_FORM });
      })
      .catch(() => setError(`백엔드(${API})에 연결할 수 없습니다. backend 폴더에서 uvicorn 서버를 먼저 실행하세요.`));
    api<{ data_warning: string | null }>('/health')
      .then((h) => setDataWarning(h.data_warning ?? ''))
      .catch(() => undefined);
  }, []);

  const resetDraft = () => {
    setView(null);
    setCardsOnly(null);
    setDraftSnapshot(null);
    setFormOpen(false);
    setIsEditing(false);
    setEdits({});
    setDeleted([]);
    setRejectedQuestions([]);
    setAddedQuestion('');
    setMemo('');
    setOpenEvidence(null);
    setOpenSentence(null);
    setError('');
  };

  // 환자 ID + 기준 시점 → EMR 조회. 기준 시점에 입원 중이 아니면 기본 정보 없음
  const lookupPatient = async (rawId: string, asOf: string) => {
    const id = Number(rawId.trim());
    setPatient(null);
    setLookupError('');
    if (!Number.isInteger(id) || id <= 0) {
      setLookup('error');
      setLookupError('환자 ID 는 숫자로 입력해 주세요.');
      return;
    }
    if (!asOf.trim()) {
      setLookup('error');
      setLookupError('기준 시점을 입력해 주세요.');
      return;
    }
    setLookup('loading');
    try {
      const res = await api<{ subject_id: number; as_of: string; patient: PatientSummary | null }>(
        `/patients/${id}/summary?as_of=${encodeURIComponent(asOf.trim())}`);
      setForm((f) => f && {
        ...f, subject_id: id, as_of: res.as_of,
        // 의뢰과가 비어 있으면 기준 시점의 진료과로 채운다 (의뢰의가 고칠 수 있음)
        requesting_dept: f.requesting_dept || (res.patient?.dept && res.patient.dept !== '-' ? res.patient.dept : '')
      });
      setPatient(res.patient);
      setLookup(res.patient ? 'ok' : 'not_admitted');
      setPatientOpen(false);   // 조회 성공하면 기본 정보는 접은 채로 시작
    } catch (e) {
      setLookup('error');
      setLookupError(e instanceof Error ? e.message : String(e));
    }
  };

  // [카드만 보기]: 조회한 환자·기준 시점의 카드 4장 (LLM 호출 없음, 비용 없음)
  const handleCardsOnly = async () => {
    if (!form) return;
    resetDraft();
    setCardsLoading(true);
    try {
      setCardsOnly(await api<Cards>(`/patients/${form.subject_id}/cards?as_of=${encodeURIComponent(form.as_of)}`));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setCardsLoading(false);
    }
  };

  // 환자 ID 나 기준 시점을 바꾸면 이전 조회 결과는 버린다 (다시 [조회])
  const invalidatePatient = () => {
    setPatient(null);
    setLookup('idle');
    setLookupError('');
    setScenarioIndex(-1);
    resetDraft();
  };

  // 시연 시나리오: 환자 ID·기준 시점·의뢰과·의뢰 교수를 미리 채우고 조회한다.
  // 주진단, 의뢰 메모, 응급도는 의사가 직접 정하는 값이므로 비워서 시작한다
  const applyScenario = (list: Scenario[], index: number) => {
    const req = list[index].request;
    setScenarioIndex(index);
    setForm({ ...req, diagnosis: '', request_text: '', urgency: '' });
    setIdInput(String(req.subject_id));
    resetDraft();
    void lookupPatient(String(req.subject_id), req.as_of);
  };

  const selectScenario = (index: number) => {
    if (index < 0) {
      setScenarioIndex(-1);
      setForm({ ...EMPTY_FORM });
      setIdInput('');
      setPatient(null);
      setLookup('idle');
      setLookupError('');
      resetDraft();
      return;
    }
    applyScenario(scenarios, index);
  };

  // [초안 만들기] 버튼: 1~7단계 실행 (LLM 호출로 수십 초 걸림)
  // 실패하면 기존 초안·수정 내용을 그대로 두고 오류만 보여준다 (성공했을 때만 새 초안으로 교체)
  const handleGenerateDraft = async () => {
    if (!form) return;
    setError('');
    setIsLoading(true);
    try {
      const newView = await api<ConsultView>('/consults', form);
      setView(newView);
      setCardsOnly(null);
      setFormOpen(false);   // 생성되면 입력 폼을 접고 문서를 중심에 둔다
      setIsEditing(false);
      setEdits({});
      setDeleted([]);
      setRejectedQuestions([]);
      setAddedQuestion('');
      setMemo('');
      setOpenEvidence(null);
      setOpenSentence(null);
      setDraftSnapshot({
        diagnosis: form.diagnosis, urgency: form.urgency,
        requesting_dept: form.requesting_dept, request_text: form.request_text
      });
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setIsLoading(false);
    }
  };

  // 모달 [YES]: 승인과 수정 내용을 보내 8~9단계 실행
  const handleConfirmSend = async () => {
    if (!view || !form) return;
    setIsModalOpen(false);
    setIsLoading(true);
    try {
      setView(await api<ConsultView>(`/consults/${view.thread_id}/approve`, {
        approved: true,
        edits,
        deleted,
        rejected_questions: rejectedQuestions,
        added_questions: addedQuestion.trim() ? [addedQuestion.trim()] : [],
        memo,
        recipient: form.recipient
      }));
      setIsEditing(false);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setIsLoading(false);
    }
  };

  const toggle = <T,>(list: T[], item: T) =>
    list.includes(item) ? list.filter((x) => x !== item) : [...list, item];

  // 승인 시 실제로 사라지는 문장(지운 문장 + 빈 글로 고친 문장, backend/nodes/approve.py 와 같은 기준) → 표시용 집계에서 제외
  const isRemoved = (sid: string) => deleted.includes(sid) || (edits[sid] !== undefined && edits[sid].trim() === '');
  // 원문과 실제로 달라진 문장만 '수정됨' (편집창을 열었을 뿐인 경우는 제외)
  const isChanged = (s: Sentence) => edits[s.sid] !== undefined && edits[s.sid].trim() !== '' && edits[s.sid].trim() !== s.text;

  const counts = review
    ? review.sections.flatMap((s) => s.sentences).filter((s) => !isRemoved(s.sid))
      .reduce<Record<string, number>>((acc, s) => {
        const k = s.verdict ?? '미검증';
        acc[k] = (acc[k] ?? 0) + 1;
        return acc;
      }, {})
    : {};

  // 승인 전 경고에 쓸 표시용 목록: 서버 원본(review.warnings)은 그대로 두고, 화면에서만 제외·추가 반영
  const visibleWarnings = review ? review.warnings.filter((w) => !isRemoved(w.sid)) : [];
  const unverifiedEdits = review
    ? review.sections.flatMap((s) => s.sentences).filter((s) => !isRemoved(s.sid) && isChanged(s))
    : [];

  const isBad = (s: Sentence) => s.verdict === '불일치' || s.verdict === '근거 없음';

  // 근거 ID 버튼과, 누르면 펼쳐지는 원문
  const renderEvidence = (s: Sentence, indent: string) => (
    <>
      {s.evidence_ids.length > 0 && (
        <div className={`mt-1.5 ${indent} flex flex-wrap gap-1`}>
          {s.evidence_ids.map((id) => (
            <button
              key={id}
              type="button"
              onClick={() => setOpenEvidence(openEvidence === `${s.sid}|${id}` ? null : `${s.sid}|${id}`)}
              className="px-1.5 py-0.5 text-[11px] font-mono font-semibold bg-paper hover:bg-blue-100 text-ink-soft border border-hair rounded cursor-pointer"
            >
              {id}
            </button>
          ))}
        </div>
      )}
      {openEvidence?.startsWith(`${s.sid}|`) && (
        <div className={`mt-1.5 ${indent} p-2 bg-paper border border-hair rounded-lg`}>
          <p className="text-[11px] font-bold text-ink-soft mb-1">근거 원문</p>
          <pre className="text-[11px] font-mono whitespace-pre-wrap text-ink max-h-60 overflow-auto">
            {review?.evidence[openEvidence.split('|')[1]]?.text ?? '원문 없음'}
          </pre>
        </div>
      )}
    </>
  );

  // 섹션의 문장들. 제목과 배치는 ConsultDoc 이 그리고, 여기서는 문장만 그린다.
  // 읽기 모드(기본)는 문장을 이어 문단으로 보여 주고, 문장을 누르면 판정과 근거가 나온다.
  // 점검 모드(근거·판정 보기, 또는 직접 수정 중)는 문장마다 한 줄씩 판정·근거·수정·삭제를 보여 준다.
  const renderSentences = (sec: Section) => {
    if (!isEditing && !showAudit) {
      const picked = sec.sentences.find((s) => s.sid === openSentence);
      return (
        <>
          {sec.sentences.filter((s) => !isRemoved(s.sid)).map((s) => (
            <span
              key={s.sid}
              onClick={() => {
                const opening = openSentence !== s.sid;
                setOpenSentence(opening ? s.sid : null);
                // 근거가 하나뿐이면 클릭 한 번에 바로 보이게 (여러 개면 어느 걸 볼지 골라야 하니 그대로 둠)
                setOpenEvidence(opening && s.evidence_ids.length === 1 ? `${s.sid}|${s.evidence_ids[0]}` : null);
              }}
              title="눌러서 근거 보기"
              className={`cursor-pointer rounded px-0.5 hover:bg-blue-50 ${openSentence === s.sid ? 'bg-blue-100' : ''} ${isBad(s) ? 'underline decoration-wavy decoration-red-500' : ''}`}
            >
              {edits[s.sid] ?? s.text}
              {(s.source === 'requester' || isChanged(s)) && (
                <span className="text-[11px] font-bold text-amber-700">{s.source === 'requester' ? ' (의뢰의 기재)' : ' (수정 후 미검증)'}</span>
              )}{' '}
            </span>
          ))}
          {picked && (
            <div className="mt-1.5 p-2.5 bg-blue-50/60 border border-blue-200 rounded-lg text-xs">
              <span className={`px-1.5 py-0.5 rounded border text-[11px] font-extrabold ${VERDICT_STYLE[picked.verdict ?? ''] ?? 'bg-paper border-hair'}`}>
                {picked.verdict ?? '-'}
              </span>
              {picked.reason && <span className={`ml-2 ${isBad(picked) ? 'text-red-600' : 'text-ink-soft'}`}>{picked.reason}</span>}
              {renderEvidence(picked, '')}
            </div>
          )}
        </>
      );
    }
    return (
      <div className="bg-white rounded-lg border border-hair divide-y divide-hair mt-1">
        {sec.sentences.map((s) => {
          const isDeleted = deleted.includes(s.sid);
          return (
            <div key={s.sid} className={`p-2.5 text-sm ${isDeleted ? 'opacity-40' : ''}`}>
              <div className="flex items-start gap-2">
                <span className={`shrink-0 mt-0.5 px-1.5 py-0.5 rounded border text-[11px] font-extrabold ${VERDICT_STYLE[s.verdict ?? ''] ?? 'bg-paper border-hair'}`}>
                  {s.verdict ?? '-'}
                </span>
                {isEditing && !isDeleted ? (
                  <textarea
                    rows={2}
                    value={edits[s.sid] ?? s.text}
                    onChange={(e) => setEdits({ ...edits, [s.sid]: e.target.value })}
                    className="flex-1 p-2 text-sm bg-amber-50/60 border-2 border-amber-400 rounded-lg focus:outline-none"
                  />
                ) : (
                  <p className={`flex-1 leading-relaxed ${isDeleted ? 'line-through' : ''}`}>{edits[s.sid] ?? s.text}</p>
                )}
                {isEditing && (
                  <button
                    type="button"
                    onClick={() => setDeleted(toggle(deleted, s.sid))}
                    title={isDeleted ? '되살리기' : '문장 삭제'}
                    className="shrink-0 p-1 text-ink-soft hover:text-red-600"
                  >
                    {isDeleted ? <Undo2 className="w-4 h-4" /> : <Trash2 className="w-4 h-4" />}
                  </button>
                )}
              </div>
              {isBad(s) && s.reason && <p className="mt-1 ml-12 text-xs text-red-600">{s.reason}</p>}
              {renderEvidence(s, 'ml-12')}
            </div>
          );
        })}
      </div>
    );
  };

  // 자세히 보기(요약 밖 섹션)의 검증 경고 수. 경고가 있으면 처음부터 펼쳐 둔다
  const detailWarnings = review ? review.sections.filter((s) => !['prior', 'reason'].includes(s.key))
    .flatMap((s) => s.sentences).filter((s) => !isRemoved(s.sid) && isBad(s)).length : 0;

  // 미리보기 머리글은 입력 칸의 현재 값(응급도, 피의뢰 교수, 주진단)을 따른다. 승인하면 이 값으로 발송된다
  const previewCards: Cards | null = review?.cards && form
    ? { ...review.cards, header: { ...review.cards.header, urgency: form.urgency, recipient: form.recipient, diagnosis: form.diagnosis } }
    : review?.cards ?? null;
  // 초안을 만든 뒤 주진단·응급도·의뢰과·의뢰 메모를 바꾸면, 재생성 전까지는 미리보기와 실제 전송 내용이 달라지므로 전송을 막는다
  const isStale = !!(draftSnapshot && form && isAwaiting && (
    form.diagnosis !== draftSnapshot.diagnosis ||
    form.urgency !== draftSnapshot.urgency ||
    form.requesting_dept !== draftSnapshot.requesting_dept ||
    form.request_text !== draftSnapshot.request_text
  ));
  const previewQuestions = review
    ? [...review.questions, ...(addedQuestion.trim() ? [{ text: addedQuestion.trim(), origin: 'added', reason: '' }] : [])]
    : [];
  const receivedLink = view?.status && view.status !== 'awaiting_approval' && view.status !== 'cancelled'
    ? `${window.location.origin}${window.location.pathname}?received=${view.thread_id}` : '';

  // 입력 폼 접힌 요약 줄에 쓸 텍스트 (환자·수신·응급도·주진단을 한눈에)
  const formSummaryLine1 = form &&
    `환자 ${form.subject_id}${patient ? ` (${patient.gender}/${patient.age})` : ''} · ${form.requesting_dept || '-'} ${form.requester} 교수 → 감염내과 (${form.recipient || '지정 안 함'})`;
  const formSummaryLine2 = form &&
    `기준 시점 ${form.as_of} · 응급도 ${form.urgency || '-'}${form.diagnosis ? ` · 주진단 ${form.diagnosis}` : ''}`;

  return (
    <div className="min-h-screen bg-paper text-ink flex flex-col font-sans">
      {/* 상단 타이틀 헤더: 장부 표지처럼 — 글자 자간을 넓힌 워드마크 */}
      <header className="bg-white border-b-2 border-ink px-6 py-3 flex items-center justify-between sticky top-0 z-20">
        <div className="flex items-center gap-3">
          <div className="bg-accent text-white p-2 rounded-lg">
            <Stethoscope className="w-5 h-5" />
          </div>
          <h1 className="text-lg font-bold tracking-tight text-ink">
            SynapDoc 협진 의뢰 시스템
          </h1>
        </div>
      </header>

      {dataWarning && (
        <div className="bg-amber-100 border-b border-amber-300 px-6 py-2 text-xs font-bold text-amber-900 flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0" /> {dataWarning}
        </div>
      )}

      {/* 발송 결과 알림 배너 */}
      {view && !isAwaiting && (
        <div className={`fixed top-16 right-6 z-50 text-white px-5 py-3.5 rounded-xl shadow-xl flex items-center gap-3 ${view.status === 'sent' ? 'bg-emerald-600' : 'bg-red-600'}`}>
          <CheckCircle2 className="w-5 h-5 shrink-0" />
          <div className="text-sm font-bold">
            {view.status === 'sent'
              ? `[감염내과 ${form?.recipient || ''} 교수]님께 협진 의뢰서를 ${view.mail?.result?.dry_run ? '발송 처리했습니다 (시험 모드: outbox 저장)' : '전송했습니다'}.`
              : `처리 결과: ${view.status}`}
          </div>
        </div>
      )}

      {/* 작성할 땐 입력이 중심(한 칸), 초안이 생기면 문서가 중심(한 칸) — 좌우 분할 없이 순서대로 전환 */}
      <main className="flex-1 max-w-[960px] w-full mx-auto p-4 md:p-6 flex flex-col gap-4">

        {error && (
          <div className="p-3 bg-red-50 border border-red-300 rounded-lg text-sm font-semibold text-red-700 flex gap-2">
            <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" /> {error}
          </div>
        )}

        {/* =========================================================
            입력 영역: 초안 전엔 항상 펼침. 초안이 생기면 접힌 요약 줄로 바뀌고,
            [입력 수정]을 눌러야 다시 펼쳐진다.
        ========================================================= */}
        <section className="bg-white rounded-xl border-2 border-hair shadow-xs overflow-hidden">
          {!formExpanded ? (
            <>
              <button
                type="button"
                onClick={() => setFormOpen(true)}
                className="w-full text-left px-5 py-3.5 flex items-center justify-between gap-3 hover:bg-paper cursor-pointer"
              >
                <div className="min-w-0">
                  <div className="text-sm font-bold text-ink truncate">{formSummaryLine1}</div>
                  <div className="text-xs text-ink-soft font-mono truncate">{formSummaryLine2}</div>
                </div>
                <span className="shrink-0 text-xs font-bold text-accent flex items-center gap-1">
                  <Edit3 className="w-3.5 h-3.5" /> 입력 수정
                </span>
              </button>
              {isStale && (
                <div className="border-t border-amber-300 bg-amber-50 px-5 py-2 text-xs font-bold text-amber-800 flex items-center gap-2">
                  <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                  주진단·응급도·의뢰과·의뢰 메모가 바뀌어 미리보기와 달라졌습니다. 입력을 펼쳐 [초안 만들기]를 다시 눌러야 전송할 수 있습니다.
                </div>
              )}
            </>
          ) : (
            <>
              <div className="bg-paper border-b border-hair px-5 py-3.5 flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <ClipboardList className="w-5 h-5 text-ink-soft" />
                  <h2 className="text-base font-extrabold text-ink">협진 요청</h2>
                </div>
                {hasDraft && (
                  <button type="button" onClick={() => setFormOpen(false)} className="text-xs font-bold text-ink-soft hover:text-ink cursor-pointer">
                    접기 ▴
                  </button>
                )}
              </div>

              {!form ? (
                <div className="p-10 text-sm text-ink-soft text-center">시나리오를 불러오는 중...</div>
              ) : (
                <div className="p-5 space-y-5">
                  {/* 1. 환자 기본 정보 (EMR 조회) — 조회 성공하면 접힌다 */}
                  <div>
                    <h3 className="text-xs font-semibold text-ink mb-2.5 flex items-center gap-1.5">
                      <span className="font-mono text-ink-soft">01</span>
                      환자 기본 정보
                    </h3>
                    {!patientExpanded ? (
                      <div className="bg-paper p-3 rounded-lg border border-hair flex items-center justify-between gap-3">
                        <div className="min-w-0">
                          <div className="text-sm font-bold text-ink truncate">
                            환자 {form.subject_id} · {patient?.gender}/{patient?.age} · {patient?.dept ?? '-'}{patient?.ward ? ` · ${patient.ward}` : ''}
                          </div>
                          <div className="text-xs text-ink-soft font-mono truncate">
                            기준 시점 {form.as_of} · 입원 {patient?.admittime.slice(0, 16) ?? '-'}
                          </div>
                        </div>
                        <button
                          type="button"
                          onClick={() => setPatientOpen(true)}
                          className="shrink-0 text-[11px] font-bold text-ink-soft bg-white hover:bg-paper px-2 py-1 rounded border border-hair cursor-pointer"
                        >
                          수정
                        </button>
                      </div>
                    ) : (
                      <div className="bg-paper p-3.5 rounded-lg border border-hair space-y-3">
                        <div className="grid grid-cols-12 gap-3">
                          <div className="col-span-3">
                            <label className="block text-xs font-semibold text-ink-soft mb-1">환자 ID</label>
                            <input
                              type="text"
                              inputMode="numeric"
                              value={idInput}
                              onChange={(e) => { setIdInput(e.target.value); invalidatePatient(); }}
                              onKeyDown={(e) => { if (e.key === 'Enter') void lookupPatient(idInput, form.as_of); }}
                              placeholder="예: 90000001"
                              className="w-full px-3 py-2 bg-white border border-hair rounded-md text-sm font-mono font-semibold text-ink focus:outline-none focus:ring-2 focus:ring-accent"
                            />
                          </div>
                          <div className="col-span-5">
                            <label
                              className="block text-xs font-semibold text-ink-soft mb-1"
                              title="가상 EMR(2181년)의 의뢰 시각입니다. 이 시각 이후에 보고·작성된 기록은 쓰지 않습니다. 실제 운영에서는 현재 시각이 들어갑니다."
                            >
                              의뢰 시각
                            </label>
                            <input
                              type="text"
                              value={form.as_of}
                              onChange={(e) => { setForm({ ...form, as_of: e.target.value }); invalidatePatient(); }}
                              onKeyDown={(e) => { if (e.key === 'Enter') void lookupPatient(idInput, form.as_of); }}
                              placeholder="YYYY-MM-DD HH:MM"
                              className="w-full px-3 py-2 bg-white border border-hair rounded-md text-sm font-mono font-semibold text-ink focus:outline-none focus:ring-2 focus:ring-accent"
                            />
                          </div>
                          <div className="col-span-2 flex items-end">
                            <button
                              type="button"
                              onClick={() => void lookupPatient(idInput, form.as_of)}
                              disabled={isLoading || lookup === 'loading'}
                              className="w-full py-2 bg-ink hover:bg-ink/90 text-white text-sm font-extrabold rounded-md disabled:opacity-50 cursor-pointer"
                            >
                              {lookup === 'loading' ? '조회 중' : '조회'}
                            </button>
                          </div>
                          <div className="col-span-2">
                            <label className="block text-xs font-semibold text-ink-soft mb-1">시연 시나리오</label>
                            <select
                              value={scenarioIndex}
                              onChange={(e) => selectScenario(Number(e.target.value))}
                              className="w-full px-1.5 py-2 bg-white border border-hair rounded-md text-xs font-bold text-ink-soft focus:outline-none focus:ring-2 focus:ring-accent"
                            >
                              <option value={-1}>직접 입력</option>
                              {scenarios.map((s, i) => (
                                <option key={s.key} value={i}>
                                  {s.key} · {s.request.requesting_dept}
                                </option>
                              ))}
                            </select>
                          </div>
                        </div>

                        {lookup !== 'ok' && (
                          <div className="px-3 py-2 bg-paper border border-hair rounded-md text-xs font-semibold text-ink-soft">
                            {lookup === 'idle' && '환자 ID 와 기준 시점을 넣고 [조회]를 누르면 EMR 에서 기본 정보를 불러옵니다.'}
                            {lookup === 'loading' && 'EMR 조회 중...'}
                            {lookup === 'not_admitted' && `환자 ${form.subject_id} 는 기준 시점 ${form.as_of} 에 입원 중인 기록이 없습니다.`}
                            {lookup === 'error' && lookupError}
                          </div>
                        )}

                        <div className="grid grid-cols-12 gap-2.5 text-sm font-semibold text-ink">
                          {[
                            ['성별/나이', patient ? `${patient.gender}/${patient.age}` : '-', 'col-span-3'],
                            ['체중', patient?.weight ?? '기록 없음', 'col-span-3'],
                            ['입원일시', patient?.admittime.slice(0, 16) ?? '-', 'col-span-6'],
                            ['진료과', patient?.dept ?? '-', 'col-span-6'],
                            ['병동', patient?.ward ?? '기록 없음', 'col-span-6']
                          ].map(([label, value, span]) => (
                            <div key={label} className={span}>
                              <label className="block text-xs font-semibold text-ink-soft mb-1">{label}</label>
                              <div title={value} className="px-2.5 py-1.5 bg-white rounded-md text-center truncate">{value}</div>
                            </div>
                          ))}
                        </div>

                        <div>
                          <div className="flex items-center justify-between mb-1">
                            <label className="block text-xs font-semibold text-ink-soft">현재 입원 수술·시술</label>
                            <button
                              type="button"
                              onClick={handleCardsOnly}
                              disabled={isLoading || cardsLoading || lookup !== 'ok'}
                              title={lookup !== 'ok' ? '환자 기본 정보를 먼저 조회해 주세요' : 'LLM 없이 EMR 카드 4장만 봅니다 (비용 없음)'}
                              className="text-[11px] font-bold text-ink-soft bg-white hover:bg-paper px-2 py-1 rounded border border-hair cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
                            >
                              {cardsLoading ? '카드 불러오는 중...' : '카드만 보기 (LLM 없음)'}
                            </button>
                          </div>
                          <div className="px-3 py-2 bg-white border border-hair rounded-md text-xs font-semibold text-ink-soft space-y-0.5">
                            {patient?.procedures.length
                              ? patient.procedures.map((p) => (
                                  <div key={`${p.date}${p.full}`} title={p.full}>
                                    <span className="font-mono text-ink-soft">{p.date.slice(5)}</span> {p.name}
                                  </div>
                                ))
                              : <div>기록 없음</div>}
                          </div>
                        </div>

                        {lookup === 'ok' && (
                          <div className="flex justify-end">
                            <button
                              type="button"
                              onClick={() => setPatientOpen(false)}
                              className="text-[11px] font-bold text-ink-soft hover:text-ink cursor-pointer"
                            >
                              간단히 보기 ▴
                            </button>
                          </div>
                        )}
                      </div>
                    )}
                  </div>

                  {/* 2. 주진단 (의뢰의 입력) */}
                  <div>
                    <h3 className="text-xs font-semibold text-ink flex items-center gap-1.5 mb-2">
                      <span className="font-mono text-ink-soft">02</span>
                      주진단
                    </h3>
                    <input
                      type="text"
                      value={form.diagnosis}
                      onChange={(e) => setForm({ ...form, diagnosis: e.target.value })}
                      placeholder="진단명, 시행한 수술·시술"
                      className="w-full px-3 py-2 bg-white border border-hair rounded-md text-sm font-bold text-ink focus:ring-2 focus:ring-accent focus:outline-none"
                    />
                  </div>

                  {/* 3. 의뢰 정보 */}
                  <div>
                    <h3 className="text-xs font-semibold text-ink mb-2 flex items-center gap-1.5">
                      <span className="font-mono text-ink-soft">03</span>
                      의뢰 정보
                    </h3>
                    <div className="bg-paper p-3.5 rounded-lg border border-hair space-y-3">
                      <div className="grid grid-cols-2 gap-3">
                        <div>
                          <label className="block text-xs font-semibold text-ink-soft mb-1">의뢰과</label>
                          <input
                            type="text"
                            value={form.requesting_dept}
                            onChange={(e) => setForm({ ...form, requesting_dept: e.target.value })}
                            className="w-full px-3 py-2 bg-white border border-hair rounded-md text-sm font-semibold text-ink"
                          />
                        </div>
                        <div>
                          <label className="block text-xs font-semibold text-ink-soft mb-1">의뢰 교수</label>
                          <input
                            type="text"
                            value={form.requester}
                            readOnly
                            className="w-full px-3 py-2 bg-paper border border-hair rounded-md text-sm font-semibold text-ink cursor-not-allowed"
                          />
                        </div>
                      </div>

                      <div className="grid grid-cols-2 gap-3">
                        <div>
                          <label className="block text-xs font-bold text-blue-800 mb-1 flex items-center gap-1">
                            <Building2 className="w-3.5 h-3.5" /> 피의뢰과
                          </label>
                          <input
                            type="text"
                            value="감염내과"
                            readOnly
                            className="w-full px-3 py-2 bg-blue-50 border-2 border-blue-400 rounded-md text-sm font-extrabold text-blue-900 cursor-not-allowed"
                          />
                        </div>
                        <div>
                          <label className="block text-xs font-bold text-blue-800 mb-1">피의뢰 교수</label>
                          <select
                            value={form.recipient}
                            onChange={(e) => setForm({ ...form, recipient: e.target.value })}
                            className="w-full px-3 py-2 bg-white border-2 border-blue-400 rounded-md text-sm font-bold text-blue-900"
                          >
                            <option value="">지정 안 함</option>
                            {INFECTIOUS_DISEASE_PROFESSORS.map((prof) => (
                              <option key={prof} value={prof}>{prof} 교수</option>
                            ))}
                          </select>
                        </div>
                      </div>

                      <div className="grid grid-cols-12 gap-3 pt-1">
                        <div className="col-span-12">
                          <label className="block text-xs font-semibold text-ink-soft mb-1">응급도 <span className="text-red-500">*</span></label>
                          <div className="grid grid-cols-3 gap-1.5">
                            {URGENCIES.map((u) => (
                              <button
                                key={u}
                                type="button"
                                onClick={() => setForm({ ...form, urgency: u })}
                                className={`py-2 px-2 rounded-md text-xs font-extrabold border transition-all ${
                                  form.urgency === u
                                    ? u === '일반' ? 'bg-blue-700 text-white border-blue-700' : 'bg-red-700 text-white border-red-700'
                                    : 'bg-white text-ink-soft border-hair hover:bg-paper'
                                }`}
                              >
                                {u}
                              </button>
                            ))}
                          </div>
                        </div>
                      </div>
                    </div>
                  </div>

                  {/* 4. 의뢰 메모 */}
                  <div>
                    <div className="flex items-center justify-between mb-2">
                      <h3 className="text-xs font-semibold text-ink flex items-center gap-1.5">
                        <span className="font-mono text-ink-soft">04</span>
                        의뢰 메모 <span className="text-red-500">*</span>
                      </h3>
                      {/* 시연용: 시나리오에 정해 둔 예시 메모를 채운다 */}
                      <button
                        type="button"
                        onClick={() => scenario && setForm({ ...form, request_text: scenario.request.request_text })}
                        disabled={!scenario}
                        title={scenario ? undefined : '시연 시나리오를 고른 경우에만 예시 메모가 있습니다'}
                        className="disabled:opacity-40 disabled:cursor-not-allowed text-[11px] font-bold text-accent bg-accent-soft hover:bg-accent-soft/70 px-2 py-1 rounded border border-accent/30 cursor-pointer"
                      >
                        예시 메모 넣기
                      </button>
                    </div>
                    <textarea
                      rows={4}
                      value={form.request_text}
                      onChange={(e) => setForm({ ...form, request_text: e.target.value })}
                      placeholder="환자 상태와 감염내과에 묻고 싶은 내용을 적어 주세요."
                      className="w-full px-3.5 py-2.5 bg-paper border border-hair rounded-md text-sm font-medium text-ink leading-relaxed focus:bg-white focus:ring-2 focus:ring-accent focus:outline-none resize-none"
                    />
                  </div>
                </div>
              )}

              <div className="bg-paper border-t border-hair p-4 space-y-2">
                {isStale && (
                  <p className="text-xs font-bold text-amber-800 flex items-center gap-2">
                    <AlertTriangle className="w-3.5 h-3.5 shrink-0" /> 입력이 바뀌어 미리보기와 달라졌습니다. 다시 눌러 반영해야 전송할 수 있습니다.
                  </p>
                )}
                <button
                  type="button"
                  onClick={handleGenerateDraft}
                  disabled={isLoading || !form || lookup !== 'ok' || !form.request_text.trim() || !form.urgency}
                  title={lookup !== 'ok' ? '환자 기본 정보를 먼저 조회해 주세요' : form && !form.urgency ? '응급도를 선택해 주세요' : form && !form.request_text.trim() ? '의뢰 메모를 입력해 주세요' : undefined}
                  className="w-full py-3 px-4 bg-accent hover:bg-accent/90 active:scale-[0.99] disabled:bg-accent/40 text-white font-extrabold text-sm rounded-lg shadow-xs flex items-center justify-center gap-2 transition-all cursor-pointer"
                >
                  <Sparkles className="w-4 h-4" />
                  <span>{isLoading && !hasDraft ? '처리 중...' : hasDraft ? '[이 내용으로 초안 다시 만들기]' : '[초안 만들기]'}</span>
                </button>
              </div>
            </>
          )}
        </section>

        {/* =========================================================
            카드만 보기 결과: 초안 생성 전 단계에서만, 입력 영역 아래 전체 너비
        ========================================================= */}
        {!hasDraft && cardsOnly && (
          <section className="bg-white rounded-xl border-2 border-hair shadow-xs overflow-hidden p-5 space-y-3">
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-lg font-extrabold text-ink">EMR 카드 (초안 아님)</h3>
              <span className="text-[11px] font-semibold text-ink-soft">
                환자 {cardsOnly.header.subject_id} · 기준 시점 {cardsOnly.header.as_of.slice(0, 16)} · LLM 호출 없음
              </span>
            </div>
            <p className="text-[11px] text-ink-soft">
              의뢰서에 들어가는 카드 4장과 같은 내용입니다. 의뢰 내용이 없으므로 '의뢰 내용에 따라 조회한 추가 검사'는 없습니다.
            </p>
            <CardGrid cards={cardsOnly} />
          </section>
        )}

        {/* =========================================================
            첫 초안을 만드는 중: 아직 문서가 없으니 입력 영역 아래에 진행 상태만
        ========================================================= */}
        {isLoading && !hasDraft && (
          <section className="bg-white rounded-xl border-2 border-hair shadow-xs p-16 flex flex-col items-center justify-center text-center">
            <div className="w-12 h-12 border-4 border-accent-soft border-t-accent rounded-full animate-spin mb-4"></div>
            <h3 className="text-base font-extrabold text-ink mb-1">협진 의뢰서(초안)를 생성하고 있습니다...</h3>
            <p className="text-xs text-ink-soft">EMR 조회 → 교차 확인 → 초안 작성 → 근거 검증 (30초~1분 정도 걸립니다)</p>
          </section>
        )}

        {/* =========================================================
            문서 영역: 초안이 생기면 전체 너비로 문서가 중심이 된다
        ========================================================= */}
        {hasDraft && review && (
          <section className="bg-white rounded-xl border-2 border-hair shadow-xs overflow-hidden relative">
            <div className="bg-paper border-b border-hair px-5 py-3.5 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <FileText className="w-5 h-5 text-ink-soft" />
                <h2 className="text-base font-extrabold text-ink">
                  {isAwaiting ? '의뢰서 미리보기' : review.is_reconsult ? '재협진 의뢰서' : '협진 의뢰서'}
                </h2>
              </div>
              {isEditing && (
                <span className="text-xs font-extrabold px-2.5 py-1 bg-amber-100 text-amber-800 border border-amber-300 rounded-md flex items-center gap-1">
                  <Edit3 className="w-3.5 h-3.5" /> 편집 모드
                </span>
              )}
            </div>

            {isLoading ? (
              <div className="p-16 flex flex-col items-center justify-center text-center min-h-[300px]">
                <div className="w-12 h-12 border-4 border-accent-soft border-t-accent rounded-full animate-spin mb-4"></div>
                <h3 className="text-base font-extrabold text-ink mb-1">승인 내용을 반영해 발송하고 있습니다...</h3>
              </div>
            ) : (
              <div className="p-5 space-y-5">
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-lg font-extrabold text-ink">
                    {review.is_reconsult ? '재협진 의뢰서' : '협진 의뢰서'} {isAwaiting ? '(초안)' : '(확정)'}
                  </h3>
                  {isAwaiting && <span className="text-[11px] font-semibold text-ink-soft">받는 사람에게 이 모습 그대로 전달됩니다</span>}
                </div>

                {previewCards ? (
                  <ConsultDoc
                    cards={previewCards}
                    sections={review.sections}
                    questions={previewQuestions}
                    isReconsult={review.is_reconsult}
                    memo={isAwaiting ? memo : view?.memo}
                    renderSentences={renderSentences}
                    detailOpen={detailWarnings > 0 || isEditing || showAudit || review.is_reconsult}
                    detailBadge={detailWarnings > 0 && (
                      <span className="px-1.5 py-0.5 rounded border text-[11px] font-extrabold bg-red-50 text-red-700 border-red-300">검증 경고 {detailWarnings}건</span>
                    )}
                    excludedQuestions={isAwaiting ? rejectedQuestions : []}
                    questionAction={isAwaiting ? (_q, i) => i < review.questions.length && (
                      <button
                        type="button"
                        onClick={() => setRejectedQuestions(toggle(rejectedQuestions, i))}
                        title={rejectedQuestions.includes(i) ? '다시 넣기' : '이 질문 빼기'}
                        className="shrink-0 p-1 text-ink-soft hover:text-red-600"
                      >
                        {rejectedQuestions.includes(i) ? <Undo2 className="w-4 h-4" /> : <Trash2 className="w-4 h-4" />}
                      </button>
                    ) : undefined}
                  />
                ) : (
                  <p className="text-sm text-red-600">이 초안에는 카드 데이터가 없습니다. 백엔드를 새 버전으로 다시 켠 뒤 초안을 다시 만들어 주세요.</p>
                )}

                {/* 발송 전 확인: 의뢰의만 보는 영역. 의뢰서에 포함되지 않는다 */}
                {isAwaiting && (
                  <div className="border-2 border-dashed border-hair rounded-xl p-4 bg-paper space-y-3">
                    <div className="flex items-center justify-between gap-2">
                      <h4 className="text-sm font-extrabold text-ink">발송 전 확인</h4>
                      <span className="text-[11px] font-semibold text-ink-soft">의뢰의만 보는 영역 · 발송되지 않음</span>
                    </div>

                    {/* 확인이 필요한 점: 문장 검증·메모 교차 확인·누락 항목·요약 점검을 한 박스에 모음 (한눈에 보기용, 새 판단 없음) */}
                    <AttentionSummary review={review} visibleWarnings={visibleWarnings} unverifiedCount={unverifiedEdits.length} />

                    {/* 검증 요약 */}
                    <div className="flex flex-wrap gap-1.5 text-[11px] font-bold">
                      {Object.entries(counts).map(([k, n]) => (
                        <span key={k} className={`px-2 py-0.5 rounded border ${VERDICT_STYLE[k] ?? 'bg-paper border-hair'}`}>
                          {k} {n}
                        </span>
                      ))}
                      <span className="px-2 py-0.5 rounded border bg-paper border-hair text-ink-soft">재생성 {review.retry_count}회</span>
                      <button
                        type="button"
                        onClick={() => setShowAudit((v) => !v)}
                        disabled={isEditing}
                        className={`ml-auto px-2 py-0.5 rounded border cursor-pointer ${showAudit || isEditing ? 'bg-ink text-white border-ink' : 'bg-white text-ink-soft border-hair hover:bg-paper'}`}
                      >
                        근거·판정 보기
                      </button>
                    </div>
                    <p className="text-[11px] text-ink-soft">AI 작성 문장을 누르면 판정과 근거 원문이 보입니다. 카드는 EMR 값을 그대로 옮긴 것입니다.</p>

                    {/* 의뢰의 진술 교차 확인 */}
                    {review.crosscheck.length > 0 && (
                      <div>
                        <h5 className="text-xs font-extrabold text-ink mb-1">의뢰 메모 교차 확인 (기록과 대조)</h5>
                        <ul className="space-y-1.5 text-sm">
                          {review.crosscheck.map((c, i) => (
                            <li key={i} className="flex items-start gap-2">
                              <span className={`shrink-0 mt-0.5 px-1.5 py-0.5 rounded border text-[11px] font-extrabold ${VERDICT_STYLE[c.verdict] ?? ''}`}>{c.verdict}</span>
                              <div>
                                <p className="font-semibold text-ink">{c.fact}</p>
                                {c.note && <p className="text-xs text-ink-soft">{c.note}</p>}
                              </div>
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}

                    <div className="grid gap-2">
                      <label className="text-xs font-bold text-ink-soft flex flex-col gap-1">
                        질문 추가 (선택)
                        <input
                          type="text"
                          value={addedQuestion}
                          onChange={(e) => setAddedQuestion(e.target.value)}
                          placeholder="예: 배액술이 필요한지도 의견 부탁드립니다."
                          className="px-3 py-1.5 text-sm font-normal bg-white border border-hair rounded-md focus:outline-none focus:ring-2 focus:ring-accent"
                        />
                      </label>
                      <label className="text-xs font-bold text-ink-soft flex flex-col gap-1">
                        추가 메모 (선택, 의뢰서에 함께 실림)
                        <textarea
                          rows={2}
                          value={memo}
                          onChange={(e) => setMemo(e.target.value)}
                          className="px-3 py-1.5 text-sm font-normal bg-white border border-hair rounded-md focus:outline-none focus:ring-2 focus:ring-accent resize-none"
                        />
                      </label>
                    </div>
                  </div>
                )}

                {/* 발송 결과와 받는 화면 링크 */}
                {receivedLink && (
                  <div className="p-3 bg-emerald-50 border border-emerald-300 rounded-lg text-sm space-y-1">
                    <p className="font-extrabold text-emerald-800">
                      {view?.mail?.result?.dry_run ? '발송 완료 (시험 모드: 메일은 outbox 폴더에 저장)' : view?.status === 'mail_failed' ? '저장 완료 · 메일 발송 실패' : '발송 완료'}
                    </p>
                    <p className="text-xs text-ink-soft">
                      감염내과가 보는 화면:{' '}
                      <a href={receivedLink} target="_blank" rel="noreferrer" className="font-bold text-blue-700 underline break-all">{receivedLink}</a>
                    </p>
                  </div>
                )}
              </div>
            )}

            {/* 수정은 부(secondary), 전송이 주(primary) 동작 — 비중을 다르게 (수정 중일 땐 [수정 완료]가 그 순간의 주 동작) */}
            <div className="bg-paper border-t border-hair p-4 grid grid-cols-[1fr_2fr] gap-3">
              <button
                type="button"
                onClick={() => setIsEditing((prev) => !prev)}
                disabled={isLoading || !isAwaiting}
                className={`py-3 px-4 font-bold text-sm rounded-lg border flex items-center justify-center gap-2 transition-all cursor-pointer ${
                  isEditing
                    ? 'bg-amber-500 hover:bg-amber-600 text-white border-amber-600 font-extrabold shadow-sm'
                    : 'bg-white hover:bg-paper text-ink-soft border-hair'
                } disabled:opacity-50`}
              >
                {isEditing ? (
                  <><Check className="w-4 h-4" /><span>[수정 완료]</span></>
                ) : (
                  <><Edit3 className="w-4 h-4 text-ink-soft" /><span>[내용 직접 수정]</span></>
                )}
              </button>
              <button
                type="button"
                onClick={() => setIsModalOpen(true)}
                disabled={isLoading || !isAwaiting || isStale}
                title={isStale ? '입력이 바뀌었습니다. 먼저 초안을 다시 만들어 주세요.' : undefined}
                className="py-3.5 px-4 bg-accent hover:bg-accent/90 active:scale-[0.99] disabled:bg-hair text-white font-extrabold text-base rounded-lg shadow-sm flex items-center justify-center gap-2 transition-all cursor-pointer"
              >
                <Send className="w-4 h-4" />
                <span>[의뢰서 확정 및 전송]</span>
              </button>
            </div>

            {/* 승인 확인 모달 */}
            {isModalOpen && (
              <div className="fixed inset-0 z-50 bg-ink/40 backdrop-blur-[1px] flex items-center justify-center p-4">
                <div className="bg-white border-2 border-ink rounded-2xl max-w-sm w-full p-6 shadow-2xl text-center">
                  <div className="w-12 h-12 rounded-full bg-accent-soft text-accent flex items-center justify-center mx-auto mb-3">
                    <AlertCircle className="w-6 h-6" />
                  </div>
                  <h3 className="text-lg font-extrabold text-ink mb-2">이대로 진행하시겠습니까?</h3>
                  <p className="text-xs text-ink-soft mb-4">
                    환자 {form?.subject_id} → 감염내과 {form?.recipient ? `${form.recipient} 교수` : '(교수 지정 안 함)'}
                    {(visibleWarnings.length > 0 || unverifiedEdits.length > 0) && (
                      <span className="block mt-1 font-bold text-red-600">
                        {visibleWarnings.length > 0 && `검증 경고 ${visibleWarnings.length}건`}
                        {visibleWarnings.length > 0 && unverifiedEdits.length > 0 && ' · '}
                        {unverifiedEdits.length > 0 && `수정 후 미검증 ${unverifiedEdits.length}건`}
                        이 남아 있습니다.
                      </span>
                    )}
                    <span className="block mt-1">미리보기와 같은 모습으로 전달됩니다.</span>
                  </p>
                  <div className="flex items-center justify-center gap-3 font-extrabold text-base">
                    <button
                      type="button"
                      onClick={handleConfirmSend}
                      className="flex-1 py-2.5 px-4 bg-accent-soft hover:bg-accent text-accent hover:text-white border-2 border-accent rounded-xl transition-colors cursor-pointer"
                    >
                      [ YES ]
                    </button>
                    <span className="text-ink-soft font-bold text-sm">or</span>
                    <button
                      type="button"
                      onClick={() => setIsModalOpen(false)}
                      className="flex-1 py-2.5 px-4 bg-red-50 hover:bg-red-600 text-red-600 hover:text-white border-2 border-red-500 rounded-xl transition-colors cursor-pointer"
                    >
                      [ NO ]
                    </button>
                  </div>
                </div>
              </div>
            )}
          </section>
        )}

        {/* 아직 아무것도 안 만든 상태(입력만 있고 초안도 카드만보기도 없을 때)는 입력 영역 하나로 충분해서 별도 안내 없음 */}
      </main>
    </div>
  );
}
