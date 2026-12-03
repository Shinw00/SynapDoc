// 감염내과가 보는 '받은 의뢰서' 화면.   주소: /?received=<thread_id>  (메일 본문의 링크)
// 본문은 의뢰의 미리보기와 같은 ConsultDoc 을 쓴다. 검증 판정이나 근거 ID 같은 작성 도구 정보는 보이지 않는다.
import { useEffect, useState } from 'react';
import { FileText, MessageSquareReply, Stethoscope, AlertCircle } from 'lucide-react';
import ConsultDoc from './ConsultDoc';
import { INFECTIOUS_DISEASE_PROFESSORS, api, type ConsultView } from './types';

// 가상 데이터의 시각은 2181년이므로, 회신 시각도 의뢰 기준 시점에 이어지는 가상 시각으로 적는다
const plusHours = (t: string, h: number) => {
  const d = new Date(t.replace(' ', 'T'));
  d.setHours(d.getHours() + h);
  const p = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
};

export default function Received({ threadId }: { threadId: string }) {
  const [view, setView] = useState<ConsultView | null>(null);
  const [error, setError] = useState('');
  const [replier, setReplier] = useState('');
  const [text, setText] = useState('');
  const [repliedAt, setRepliedAt] = useState('');
  const [sending, setSending] = useState(false);

  const load = () =>
    api<ConsultView>(`/consults/${threadId}`)
      .then((v) => {
        setView(v);
        setReplier((r) => r || v.review.request.recipient || INFECTIOUS_DISEASE_PROFESSORS[0]);
        setRepliedAt((t) => t || plusHours(v.review.request.as_of, 2));
      })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));

  useEffect(() => { load(); }, [threadId]);   // eslint-disable-line react-hooks/exhaustive-deps

  const sendReply = async () => {
    if (!text.trim()) return;
    setSending(true);
    try {
      await api(`/consults/${threadId}/reply`, { replier, text: text.trim(), replied_at: repliedAt });
      setText('');
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSending(false);
    }
  };

  const r = view?.review;
  const sent = view && view.status !== 'awaiting_approval' && view.status !== 'cancelled';

  return (
    <div className="min-h-screen bg-[#f4f6f9] text-slate-800 flex flex-col font-sans">
      <header className="bg-white border-b border-slate-200 px-6 py-3.5 flex flex-wrap items-center justify-between gap-3 shadow-xs sticky top-0 z-20">
        <div className="flex items-center gap-3">
          <div className="bg-blue-600 text-white p-2 rounded-lg shadow-xs"><Stethoscope className="w-5 h-5" /></div>
          <h1 className="text-lg font-extrabold tracking-tight text-slate-900">SynapDoc 협진 의뢰 시스템</h1>
        </div>
        <div className="text-xs font-semibold text-slate-700 bg-slate-100 border border-slate-200 px-3 py-1.5 rounded-lg">감염내과 · 받은 의뢰</div>
      </header>

      <main className="max-w-[920px] w-full mx-auto p-4 md:p-6 flex flex-col gap-5">
        {error && (
          <div className="p-3 bg-red-50 border border-red-300 rounded-lg text-sm font-semibold text-red-700 flex gap-2">
            <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" /> {error}
          </div>
        )}
        {!view && !error && <p className="text-sm text-slate-500 text-center p-10">의뢰서를 불러오는 중...</p>}
        {view && !sent && (
          <p className="text-sm text-slate-600 text-center p-10">아직 발송되지 않은 의뢰서입니다 (의뢰의 승인 대기 또는 취소).</p>
        )}

        {sent && r && (
          <>
            <section className="bg-white rounded-xl border-2 border-slate-300 shadow-xs overflow-hidden">
              <div className="bg-slate-50 border-b border-slate-200 px-5 py-3.5 flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <FileText className="w-5 h-5 text-blue-600" />
                  <h2 className="text-base font-extrabold text-slate-900">{r.is_reconsult ? '재협진 의뢰서' : '협진 의뢰서'}</h2>
                </div>
                {view.sent_at && <span className="text-xs text-slate-600">발송 {view.sent_at.slice(0, 16)}</span>}
              </div>
              <div className="px-5 py-3 bg-blue-50 border-b border-blue-100 text-[13px] text-blue-900 flex flex-wrap gap-x-4 gap-y-1">
                <span><b>{r.request.requesting_dept} {r.request.requester} 교수</b>가 확인 후 발송</span>
                <span>AI 작성 초안을 의뢰의가 검토·승인</span>
              </div>
              <div className="p-5">
                {r.cards ? (
                  <ConsultDoc
                    cards={{ ...r.cards, header: { ...r.cards.header, urgency: r.request.urgency, recipient: r.request.recipient, diagnosis: r.request.diagnosis } }}
                    sections={r.sections}
                    questions={r.questions}
                    isReconsult={r.is_reconsult}
                    memo={view.memo}
                  />
                ) : view.document && (
                  <pre className="p-3 text-xs whitespace-pre-wrap bg-slate-50 border border-slate-300 rounded-lg">{view.document.text}</pre>
                )}
              </div>
            </section>

            <section className="bg-white rounded-xl border-2 border-slate-300 shadow-xs overflow-hidden">
              <div className="bg-slate-50 border-b border-slate-200 px-5 py-3.5 flex items-center gap-2">
                <MessageSquareReply className="w-5 h-5 text-blue-600" />
                <h2 className="text-base font-extrabold text-slate-900">회신</h2>
              </div>
              <div className="p-5 flex flex-col gap-3">
                {(view.replies ?? []).map((rep) => (
                  <div key={rep.reply_id} className="p-3 bg-slate-50 border border-slate-200 rounded-lg text-sm">
                    <div className="text-xs font-bold text-slate-600 mb-1">{rep.replier} 교수 · {rep.replied_at.slice(0, 16)}</div>
                    <p className="whitespace-pre-wrap leading-relaxed">{rep.text}</p>
                  </div>
                ))}
                <div className="grid grid-cols-2 gap-3">
                  <label className="text-xs font-bold text-slate-600 flex flex-col gap-1">
                    회신 교수
                    <select value={replier} onChange={(e) => setReplier(e.target.value)} className="px-3 py-2 bg-white border border-slate-300 rounded-md text-sm font-semibold">
                      {INFECTIOUS_DISEASE_PROFESSORS.map((p) => <option key={p} value={p}>{p}</option>)}
                    </select>
                  </label>
                  <label className="text-xs font-bold text-slate-600 flex flex-col gap-1">
                    회신 시각 (가상 데이터 시각)
                    <input value={repliedAt} onChange={(e) => setRepliedAt(e.target.value)} className="px-3 py-2 bg-white border border-slate-300 rounded-md text-sm font-mono" />
                  </label>
                </div>
                <label className="text-xs font-bold text-slate-600 flex flex-col gap-1">
                  소견 및 권고
                  <textarea
                    rows={5}
                    value={text}
                    onChange={(e) => setText(e.target.value)}
                    placeholder="회신 내용을 입력하세요"
                    className="px-3.5 py-2.5 bg-slate-50 border border-slate-300 rounded-md text-sm font-normal leading-relaxed resize-none focus:bg-white focus:ring-2 focus:ring-blue-500 focus:outline-none"
                  />
                </label>
                <p className="text-xs text-slate-500">회신은 협진 이력에 저장되어, 재협진 때 의뢰서의 "이전 협진 요약"에 쓰입니다.</p>
              </div>
              <div className="bg-slate-100 border-t border-slate-200 p-4 flex justify-end">
                <button
                  type="button"
                  onClick={sendReply}
                  disabled={sending || !text.trim()}
                  className="py-3 px-5 bg-[#3b5998] hover:bg-blue-700 disabled:bg-slate-300 text-white font-extrabold text-sm rounded-lg shadow-xs cursor-pointer"
                >
                  {sending ? '저장 중...' : '[회신 보내기]'}
                </button>
              </div>
            </section>
          </>
        )}
      </main>
    </div>
  );
}
