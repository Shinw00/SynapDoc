// 의뢰서 본문. 의뢰의의 '미리보기'와 감염내과의 '받은 의뢰서'가 이 컴포넌트 하나를 같이 쓴다.
// 그래서 의뢰의가 승인 전에 본 모습이 받는 사람이 보는 모습과 같다.
//
// 구성 (위에서 아래로)
//   기본 정보 → 핵심 요약(AI) → 카드 4장(EMR 원자료) → 의뢰 질문 → 추가 메모 → 자세히 보기(AI 서술)
// 카드는 데이터가 없어도 사라지지 않고 '없음'을 보여 준다. 그래서 환자마다 같은 자리에 같은 내용이 온다.
// 이 도구는 기록을 옮길 뿐 정상·비정상·위험을 판단하지 않는다. 그래서 값에 따라 색을 바꾸거나 경고 표시를 붙이지 않는다.
import type { ReactNode } from 'react';
import { Microscope, Pill, Activity, Droplet } from 'lucide-react';
import type { Antibiotic, Cards, IcuInput, Isolate, Question, Section, Series, Source, Vitals, VitalCell } from './types';

// 카드 제목 옆 아이콘 (장식일 뿐, 값에 따라 바뀌지 않음. 훑어볼 때 카드 구분용)
const CARD_ICON: Record<string, typeof Microscope> = { '①': Microscope, '②': Pill, '③': Activity, '④': Droplet };
// 카드 번호를 장부(ledger)식 두 자리 숫자로 ('①' → '01')
const ORDINAL: Record<string, string> = { '①': '01', '②': '02', '③': '03', '④': '04' };

// '지금 쓰고 있는' 처방(현재 항생제, 승압제, 균별 현재 투여 결과)만 표시하는 강조색.
// 색이 뜻하는 건 '지금 쓰는 처방인가'라는 위치 정보뿐, 좋고 나쁨을 뜻하지 않는다 (R/S 판정 자체엔 색을 안 씀)
const ACTIVE_BOX = 'bg-accent-soft border border-accent/30 rounded-md';
const ACTIVE_ROW = 'bg-accent-soft border-l-[3px] border-accent';
// '현재 vs 그 밖'의 구분이 없는 값(활력징후 각 수치)을 담는 중립 칸
const NEUTRAL_TILE = 'bg-paper border border-hair rounded-md';

// backend/config.py 의 SUMMARY_KEYS 와 같은 값. 거기를 바꾸면 여기도 같이
const SUMMARY_KEYS = ['prior', 'reason'];

// --- 표기 도우미 ---
const md = (t?: string | null) => (t ? `${+t.slice(5, 7)}/${+t.slice(8, 10)}` : '');
// 날짜만 있는 값('2181-05-13', 채취 시각이 없는 배양)은 '월/일'만 보인다 (시각을 만들지 않음)
const mdhm = (t?: string | null) => (t ? (t.length > 10 ? `${md(t)} ${t.slice(11, 16)}` : md(t)) : '');
const hm = (t: string) => (t.length > 10 ? t.slice(11, 16) : '');
const num = (v: number) => (Number.isInteger(v) ? String(v) : String(+v.toFixed(2)));
const ago = (m: number | null) => {
  if (m === null) return '';
  if (m < 60) return `${m}분 전`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}시간${m % 60 ? ` ${m % 60}분` : ''} 전`;
  return `${Math.floor(h / 24)}일${h % 24 ? ` ${h % 24}시간` : ''} 전`;
};
// 같은 종류의 검체는 묶는다: '혈액배양 2세트 5/15 08:30 채취'
// 감수성 줄의 출처 (같은 항생제의 결과가 검체·집락마다 다를 때만). render.py 의 _src 와 같음
const src = (x: { sources?: Source[] }) =>
  x.sources?.length ? ` [${x.sources.map((s) => `${s.type} ${mdhm(s.collected)} 채취 · 집락 ${s.isolate}`).join(' / ')}]` : '';

const specimens = (list: { type: string; collected: string }[]) => {
  const groups = new Map<string, string[]>();
  list.forEach((x) => groups.set(x.type.trim(), [...(groups.get(x.type.trim()) ?? []), x.collected]));
  return [...groups].map(([k, v]) => `${k} ${v.length > 1 ? `${v.length}세트 ` : ''}${mdhm(v[0])} 채취`).join(' · ');
};
const LAB_SHORT: Record<string, string> = {
  'White Blood Cells': 'WBC', 'C-Reactive Protein': 'CRP', 'Absolute Neutrophil Count': 'ANC',
  'Lactate': 'Lactate', 'Platelet Count': 'PLT', 'Procalcitonin': 'PCT'
};
const short = (label: string) => LAB_SHORT[label] ?? label;

// --- 작은 부품 ---
// 카드는 상자가 아니라 장부(ledger)의 항목 하나: 큰 번호 + 제목 + 밑줄로만 구분한다 (문서 하나로 이어지는 느낌)
function Card({ n, title, period, children }: { n: string; title: string; period?: string; children: ReactNode }) {
  const Icon = CARD_ICON[n];
  return (
    <div className="flex flex-col gap-2 min-w-0">
      <div className="flex items-baseline gap-2.5 flex-wrap border-b border-hair pb-2.5">
        <span className="font-mono text-2xl font-bold text-ink-soft leading-none">{ORDINAL[n]}</span>
        {Icon && <Icon className="w-4 h-4 text-ink-soft shrink-0 translate-y-px" aria-hidden="true" />}
        <h4 className="text-lg font-bold text-ink break-keep">{title}</h4>
        <span className="ml-auto font-mono text-xs text-ink-soft break-keep">
          {period ? `${period} · ` : ''}EMR 원자료
        </span>
      </div>
      {children}
    </div>
  );
}

const Empty = ({ children }: { children: ReactNode }) => (
  <p className="text-xs font-semibold text-ink-soft bg-paper border border-dashed border-hair rounded px-2 py-1.5">{children}</p>
);
const Muted = ({ children }: { children: ReactNode }) => <p className="text-xs text-ink-soft leading-relaxed">{children}</p>;

// 서로 다른 항목을 ' · '로 한 줄에 이어 붙이지 않고, 작은 칩으로 나눠 보여 준다 (짧은 이름+값 묶음용, 생략 없음)
function TagWrap({ label, items }: { label?: ReactNode; items: ReactNode[] }) {
  return (
    <div className="flex flex-wrap items-center gap-1.5 text-xs leading-relaxed">
      {label && <span className="font-semibold text-ink-soft mr-0.5">{label}</span>}
      {items.map((t, i) => (
        <span key={i} className="px-1.5 py-0.5 rounded bg-paper border border-hair text-ink">{t}</span>
      ))}
    </div>
  );
}

// 서로 다른 항목을 ' · '로 한 줄에 이어 붙이지 않고, 한 줄씩 나눠 보여 준다 (문장형 항목용, 생략 없음)
function MutedLines({ label, items }: { label?: ReactNode; items: ReactNode[] }) {
  return (
    <div className="text-xs text-ink-soft leading-relaxed space-y-1">
      {label && <div className="font-semibold">{label}</div>}
      {items.map((t, i) => <div key={i} className={label ? 'ml-2' : ''}>{t}</div>)}
    </div>
  );
}

// 값마다 날짜·시각을 붙이고, 줄이지 않고 모두 보여 준다. 날짜가 같은 값은 한 줄에 묶어 날짜마다 줄바꿈한다
// (하루에 여러 번 재는 활력징후처럼 값이 많아도 한 줄로 안 길어짐). 마지막 값만 굵게 (판단 아닌 위치 표시)
function Trend({ s }: { s: Series }) {
  const groups: { date: string; items: { v: Series['values'][number]; i: number }[] }[] = [];
  s.values.forEach((v, i) => {
    const date = md(v.time);
    const last = groups[groups.length - 1];
    if (last?.date === date) last.items.push({ v, i });
    else groups.push({ date, items: [{ v, i }] });
  });
  const lastIndex = s.values.length - 1;
  return (
    <span className="leading-relaxed font-mono">
      {groups.map((g) => (
        <div key={g.date}>
          <span className="text-ink-soft">{g.date}:</span>{' '}
          {g.items.map(({ v, i }) => (
            <span key={`${v.time}-${i}`} className={i === lastIndex ? 'font-bold text-ink' : 'text-ink'}>
              {num(v.value)}{v.time.length > 10 && <span className="text-ink-soft">({hm(v.time)})</span>}{' '}
            </span>
          ))}
        </div>
      ))}
      {s.unit && <span className="text-ink-soft">{s.unit}</span>}
    </span>
  );
}

// 추이를 한눈에 보는 보조 그래프 (값은 그대로 Trend 글로도 보임. 점마다 '날짜 시각 값'을 마우스오버로).
// 판단 없음: 선·점은 회색 한 색만, 기준선·경고색 없음. 이 Series 만의 최소~최대로 그려서 다른 항목과 비교 못 함
function Sparkline({ s }: { s: Series }) {
  if (s.values.length < 2) return null;
  const w = 136, h = 44, pad = 6, padTop = 14;
  const nums = s.values.map((v) => v.value);
  const min = Math.min(...nums), max = Math.max(...nums);
  const range = max - min || 1;
  const x = (i: number) => pad + (i * (w - 2 * pad)) / (s.values.length - 1);
  const y = (v: number) => h - pad - ((v - min) * (h - pad - padTop)) / range;
  const lastIndex = s.values.length - 1;
  const linePoints = s.values.map((v, i) => `${x(i)},${y(v.value)}`).join(' ');
  const areaPoints = `${x(0)},${h - pad} ${linePoints} ${x(lastIndex)},${h - pad}`;
  return (
    <svg width={w} height={h} className="shrink-0 overflow-visible" role="img" aria-label={`${s.label} 추이 그래프`}>
      {/* 선 아래 옅은 면 (형태를 더 뚜렷하게 보이게. 판단색 아님) */}
      <polygon points={areaPoints} fill="#f1efe9" />
      {/* 최고·최저 값 (숫자는 이미 옆 글에도 있음, 그래프만 보고도 범위를 알 수 있게) */}
      <text x={pad} y={10} fontSize="9" fontFamily="'JetBrains Mono Variable', monospace" fill="#6b6862">{num(max)}</text>
      <text x={pad} y={h - 1} fontSize="9" fontFamily="'JetBrains Mono Variable', monospace" fill="#6b6862">{num(min)}</text>
      <polyline points={linePoints} fill="none" stroke="#6b6862" strokeWidth="1.75" strokeLinejoin="round" strokeLinecap="round" />
      {s.values.map((v, i) => (
        <circle key={i} cx={x(i)} cy={y(v.value)} r={i === lastIndex ? 3 : 2} fill="#1c1b1a">
          <title>{`${mdhm(v.time)} ${num(v.value)}${s.unit ? ` ${s.unit}` : ''}`}</title>
        </circle>
      ))}
    </svg>
  );
}

function LabTable({ list }: { list: Series[] }) {
  return (
    <table className="w-full text-sm">
      <tbody>
        {list.map((s) => (
          <tr key={s.label} className="border-t border-hair align-top">
            <td className="py-2 pr-2 font-semibold text-ink-soft whitespace-nowrap">{short(s.label)}</td>
            <td className="py-2 pr-2 w-[140px]"><Sparkline s={s} /></td>
            <td className="py-2"><Trend s={s} /></td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

// ① 병원체
function PathogenCard({ c, period }: { c: Cards['pathogen']; period?: string }) {
  const negatives = c.others.filter((o) => !/PENDING|GRAM/i.test(o.result) && !/gram/i.test(o.test));
  const pending = c.others.filter((o) => /PENDING/i.test(o.result));
  const gram = c.others.filter((o) => /gram/i.test(o.test));
  return (
    <Card n="①" title="병원체" period={period}>
      {c.status === 'identified' && c.isolates.map((iso: Isolate) => (
        <div key={iso.organism} className="space-y-1.5">
          {/* 균 이름: 이름이라 기본 글꼴(sans) 그대로. 상자 없이 장부처럼 바로 이어짐 */}
          <div className="text-lg font-bold text-ink leading-snug">
            {iso.organism}
            {iso.notes.map((n) => (
              <span key={n} className="ml-1.5 align-middle px-1.5 py-0.5 text-[11px] font-bold rounded border border-hair text-ink-soft">{n}</span>
            ))}
          </div>
          <Muted>
            {specimens(iso.specimens)} · {mdhm(iso.reported)} 보고
          </Muted>
          {/* 현재 투여 중인 항생제 결과만 강조색 줄로 (판단이 아니라 '지금 쓰는 약' 위치 표시). 판정 값·MIC 는 font-mono */}
          {(iso.current.length > 0 || iso.s.length > 0) && (
            <table className="w-full text-sm border border-hair">
              <tbody>
                {iso.current.map((a, i) => (
                  <tr key={`${a.ab}${i}`} className={`${ACTIVE_ROW} font-bold`}>
                    <td className="px-2 py-1.5">{a.ab}<span className="font-normal text-ink-soft">{src(a)}</span> <span className="text-xs font-mono">◀ 현재 투여</span></td>
                    <td className="px-2 py-1.5 text-center w-8 font-mono">{a.interp ?? '-'}</td>
                    <td className="px-2 py-1.5 text-right font-mono w-16">{a.mic}</td>
                  </tr>
                ))}
                {iso.s.map((a, i) => (
                  <tr key={`${a.ab}${i}`} className="border-t border-hair">
                    <td className="px-2 py-1.5">{a.ab}<span className="text-ink-soft">{src(a)}</span></td>
                    <td className="px-2 py-1.5 text-center font-mono">S</td>
                    <td className="px-2 py-1.5 text-right font-mono text-ink-soft">{a.mic}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {iso.s_more.length > 0 && (
            <TagWrap label="S 그 외:" items={iso.s_more.map((a, i) => <span key={i}>{`${a.ab} ${a.mic}`.trim()}{src(a)}</span>)} />
          )}
          {iso.r.length > 0 && (
            <TagWrap label="S 이외:" items={iso.r.map((a, i) => <span key={i}>{`${a.ab} ${a.interp ?? '-'} ${a.mic}`.trim()}{src(a)}</span>)} />
          )}
          {!iso.current.length && !iso.s.length && !iso.r.length && <Muted>감수성 결과 대기</Muted>}
        </div>
      ))}
      {c.status === 'gram' && (
        <div className="space-y-1">
          <div className="text-sm font-bold text-ink">동정 전 (그람 염색)</div>
          {gram.map((g, i) => <Muted key={i}>{g.type.trim()} {mdhm(g.collected)} 채취 · {g.result}</Muted>)}
        </div>
      )}
      {c.status === 'pending' && (
        <Empty>배양 진행 중 · {(pending[0]?.type ?? '').trim()} {pending.length}건 ({md(pending[0]?.collected)} 채취), 아직 균이 보고되지 않음</Empty>
      )}
      {c.status === 'none' && <Empty>배양 기록 없음</Empty>}
      {c.site_labs.length > 0 && (
        <LabTable list={c.site_labs} />
      )}
      {negatives.length > 0 && (
        <TagWrap items={negatives.map((o, i) => <span key={i}>{`${o.type.trim()}(${md(o.collected)}) ${o.result}`}</span>)} />
      )}
    </Card>
  );
}

// ② 항생제
function AbxRow({ a }: { a: Antibiotic }) {
  return (
    <div className="space-y-1.5">
      {/* 지금 쓰고 있는 처방: 강조색 (약 이름은 이름이라 기본 글꼴, 용량·경로는 font-mono) */}
      <div className={`${ACTIVE_BOX} px-3 py-2`}>
        <div className="text-lg font-bold text-ink">{a.drug}</div>
        <div className="text-sm font-bold text-ink-soft font-mono">{a.dose} {a.route} {a.freq}</div>
      </div>
      <table className="w-full text-sm">
        <tbody>
          <tr className="border-t border-hair">
            <td className="py-1.5 text-ink-soft w-20">시작</td>
            <td className="py-1.5">{mdhm(a.start)} · 투여 기록(eMAR) {a.doses}회</td>
          </tr>
          <tr className="border-t border-hair">
            <td className="py-1.5 text-ink-soft">마지막 투여(eMAR)</td>
            <td className="py-1.5">{a.last_admin ? <><b>{mdhm(a.last_admin)}</b> ({ago(a.minutes_before)})</> : '투여 기록 없음'}</td>
          </tr>
          {a.held && (
            <tr className="border-t border-hair">
              <td className="py-1.5 text-ink-soft">보류</td>
              <td className="py-1.5">{mdhm(a.held)} 투여 안 함 (Not Given)</td>
            </tr>
          )}
          <tr className="border-t border-hair">
            <td className="py-1.5 text-ink-soft">분리균 감수성 결과</td>
            <td className="py-1.5">{susceptibility(a)}</td>
          </tr>
        </tbody>
      </table>
    </div>
  );
}

function AntibioticCard({ c, period }: { c: Cards['antibiotics']; period?: string }) {
  return (
    <Card n="②" title="항생제" period={period}>
      {c.current.length ? c.current.map((a) => <AbxRow key={a.drug + a.start} a={a} />) : <Empty>현재 투여 중인 항생제 없음</Empty>}
      {/* 약품 마스터에 분류가 없는 처방: 버리지 않고 이름을 보여 준다 (render.py 와 같은 내용) */}
      {(c.unclassified ?? []).length > 0 && (
        <MutedLines label="분류 없는 처방 (약품 마스터에 분류 없음):"
          items={(c.unclassified ?? []).map((x, i) => <span key={i}>{x.drug} ({mdhm(x.start)} 시작)</span>)} />
      )}
      {/* 그 밖의 항감염제 처방 (전신 아님): 이름·경로·시작·종료, 감수성 연결 없음 (render.py 와 같은 내용) */}
      {(c.other_antiinfectives ?? []).length > 0 && (
        <MutedLines label="그 밖의 항감염제 처방 (전신 아님, 감수성 연결 없음):"
          items={(c.other_antiinfectives ?? []).map((x, i) => (
            <span key={i}>{x.drug} {x.route ?? ''} ({mdhm(x.start)} 시작{x.stop ? ` ~ ${mdhm(x.stop)} 종료` : ''})</span>
          ))} />
      )}
      {/* 최근 종료 항생제: 처방 시작·종료와 실제 투여(횟수, 마지막 투여)를 나란히 보여 준다 (render.py 와 같은 내용) */}
      {c.recent.length > 0 && (
        <Muted>
          최근 종료:
          {c.recent.map((a) => (
            <div key={a.drug + a.start} className="ml-2">
              {a.drug} · 처방 {mdhm(a.start)}~{mdhm(a.stop)} · {a.last_admin ? `투여 기록(eMAR) ${a.doses}회 · 마지막 투여 ${mdhm(a.last_admin)}` : '투여 기록(eMAR) 없음'}
            </div>
          ))}
        </Muted>
      )}
      {/* 중환자실 주입 기록: 처방과 잇지 않고 따로 (render.py 와 같은 내용). 옛 저장본에는 칸이 없음 */}
      {c.icu_inputs === undefined ? <Muted>중환자실 주입 기록: (옛 저장본에는 없음)</Muted>
        : c.icu_inputs.length ? <IcuInputs title="중환자실 주입 기록 (처방과 따로 기록됨)" groups={c.icu_inputs} />
        : <Muted>중환자실 항균제 주입 기록 없음</Muted>}
      {/* 분류는 있지만 항균제·승압제·비전신 항감염제가 아닌 진행 중 처방. 항생제 관련 내용이 끝난 뒤 맨 끝에 (render.py 와 같은 순서) */}
      {c.others.length > 0 && (
        <div className="border-t border-hair pt-1.5">
          <MutedLines label="그 밖의 투여 중인 약:" items={c.others.map((x, i) => <span key={i}>{otherRxText(x)}</span>)} />
        </div>
      )}
    </Card>
  );
}

// 중환자실 주입 기록: 항목마다 한 줄, 시작~종료·상태·양·속도 원문 (세지 않음). render.py 의 _ie_rows 와 같음
const ieRow = (x: IcuInput['rows'][number]) =>
  `${mdhm(x.start)}~${x.end ? mdhm(x.end) : '종료 기록 없음'} ${x.status ?? '-'}`
  + (x.amount !== null ? ` ${num(x.amount)} ${x.unit ?? ''}`.trimEnd() : '')
  + (x.rate !== null ? ` · 속도 ${num(x.rate)} ${x.rate_unit ?? ''}`.trimEnd() : '');
function IcuInputs({ title, groups }: { title: string; groups: IcuInput[] }) {
  return (
    <Muted>
      {title}:
      {groups.map((g) => (
        <div key={g.label} className="ml-2">{g.label}: {g.rows.map(ieRow).join(' / ')}</div>
      ))}
    </Muted>
  );
}

// 분류는 있지만 항균제·승압제·비전신 항감염제가 아닌 진행 중 처방 한 줄. render.py 의 같은 블록과 같음
// 옛 저장본(문자열 하나)은 이름만 보임
const otherRxText = (x: Cards['antibiotics']['others'][number]) =>
  typeof x === 'string' ? x : `${x.drug} ${x.dose} ${x.route ?? ''} (${mdhm(x.start)} 시작)`;

// 처방 하나의 균별 감수성 결과 (판정 값·MIC 원문). render.py 의 _susceptibility 와 같음
// 옛 저장본(susceptibility 가 'R'/'S'/null 글자)은 그 값을 그대로 보임
const susceptibility = (a: Antibiotic) => {
  if (!Array.isArray(a.susceptibility)) return a.susceptibility ?? '결과 없음';
  if (!a.ast_linked) return '감수성 표기 연결 없음 (약품 마스터)';
  if (!a.susceptibility.length) return '결과 없음';
  return a.susceptibility.map((s) => `${s.organism} ${s.interp ?? '-'} ${s.mic}`.trim() + src(s)).join(' · ');
};

// ③ 활력징후·검사
// 단위 표기 (기록 그대로). '%' 는 붙여 쓰고 그 밖은 한 칸 띄움. render.py 의 _unit 과 같음
const unitText = (u?: string) => (!u ? '' : u === '%' ? u : ` ${u}`);
// 활력징후 한 칸 → 글자. 같은 역할의 항목이 여럿이면 ' / ' 로 모두 (단위 변환 없음). render.py 의 _vital 과 같음
// 옛 저장본(숫자 하나)은 그 숫자에 oldSuffix
const vital = (x: VitalCell | undefined, withUnit = true, oldSuffix = '') => {
  if (x === undefined || x === null) return '-';
  if (!Array.isArray(x)) return num(x) + oldSuffix;
  return x.map((r) => (r.value === null ? '-' : num(r.value)) + (withUnit ? unitText(r.unit) : '')).join(' / ') || '-';
};
// 기간 중 가장 높은 체온: 단위마다 하나 (섭씨·화씨를 비교하지 않음). render.py 의 _tmax 와 같음
const tmaxText = (t: Cards['severity']['tmax']) => {
  const rows = Array.isArray(t) ? t : t ? [{ ...t, unit: '' }] : [];
  return rows.map((r) => `${num(r.value)}${unitText(r.unit)} (${mdhm(r.time)})`).join(' · ');
};

function VitalGrid({ v }: { v: Vitals }) {
  const cells: [string, string][] = [
    ['체온', vital(v.temp)], ['맥박', vital(v.hr)],
    ['혈압', v.sbp !== undefined ? `${vital(v.sbp, false)}/${vital(v.dbp, false)}` : '-'], ['호흡', vital(v.rr)],
    ['SpO₂', vital(v.spo2, true, '%')]
  ];
  return (
    <div className="grid grid-cols-3 sm:grid-cols-5 gap-1 text-center">
      {cells.map(([k, val]) => (
        <div key={k} className={`${NEUTRAL_TILE} py-2`}>
          <div className="text-xs text-ink-soft">{k}</div>
          <div className="text-lg font-bold text-ink font-mono">{val}</div>
        </div>
      ))}
    </div>
  );
}

function SeverityCard({ c, period, vdays }: { c: Cards['severity']; period?: string; vdays?: number }) {
  return (
    <Card n="③" title="활력징후·검사" period={period}>
      {c.pressors.map((p) => (
        <div key={p.drug} className={`${ACTIVE_BOX} px-3 py-2 text-base font-bold text-ink`}>
          승압제 처방 {p.drug} <span className="font-mono">{p.dose} ({mdhm(p.start)} 시작)</span>
        </div>
      ))}
      {/* 중환자실 승압제 주입 기록 (활력징후 기간, render.py 와 같은 내용). 옛 저장본에는 칸이 없음 */}
      {c.pressor_inputs === undefined ? <Muted>중환자실 승압제 주입 기록: (옛 저장본에는 없음)</Muted>
        : c.pressor_inputs.length ? <IcuInputs title={`중환자실 승압제 주입 기록 (최근 ${vdays}일)`} groups={c.pressor_inputs} />
        : <Muted>중환자실 승압제 주입 기록 없음 (최근 {vdays}일)</Muted>}
      {c.vitals ? <VitalGrid v={c.vitals} /> : <Empty>활력징후 기록 없음</Empty>}
      {/* 측정 시각·최저 혈압·최고 체온·승압제 없음을 먼저 (추이·검사 값보다 짧아 한눈에 보이게. 아래 추이·검사는 그대로 펼쳐 둠) */}
      <MutedLines items={[
        c.vitals && `${mdhm(c.vitals.time)} 측정`,
        c.lowest_bp && `기간 중 가장 낮은 혈압 ${vital(c.lowest_bp.sbp, false)}/${vital(c.lowest_bp.dbp, false)} (${mdhm(c.lowest_bp.time)})`,
        tmaxText(c.tmax) && `기간 중 가장 높은 체온 ${tmaxText(c.tmax)}`,
        !c.pressors.length && '승압제 처방 없음'
      ].filter((x): x is string => Boolean(x))} />
      {/* 활력징후 추이 (역할별, render.py 와 같은 내용). 옛 저장본에는 칸이 없음 */}
      {c.vitals_series === undefined ? <Muted>활력징후 추이: (옛 저장본에는 없음)</Muted>
        : c.vitals_series.length ? (
          <div>
            <div className="text-xs font-semibold text-ink-soft">활력징후 추이 (최근 {vdays}일)</div>
            <LabTable list={c.vitals_series} />
          </div>
        ) : <Muted>활력징후 추이 기록 없음</Muted>}
      {c.labs.length ? <LabTable list={c.labs} /> : <Empty>혈액 검사 기록 없음</Empty>}
      {c.extra_labs.length > 0 && (
        <div>
          <div className="text-xs font-semibold text-ink-soft">의뢰 내용에 따라 조회한 추가 검사</div>
          <LabTable list={c.extra_labs} />
        </div>
      )}
    </Card>
  );
}

// ④ 신기능·체중·알레르기
// 알레르기 목록 행 → 원문 표기 ('Penicillins (rash) (2180-01-10 등록)', 'NKA (2181-03-28 등록)'). render.py 의 _allergy_list 와 같음
const allergyList = (rows: Cards['safety']['allergy_list'] & object) =>
  rows.length
    ? rows.map((a, i) => (
        <div key={i}>
          {a.status === 'ALLERGY' ? a.allergen : a.status}{a.reaction ? ` (${a.reaction})` : ''} ({a.entered.slice(0, 10)} 등록)
        </div>
      ))
    : '기록 없음';
// 기록 글의 알레르기 줄이 없을 때. 옛 저장본(allergies 칸)은 저장된 원문을 그대로 보임 (발송본과 같은 내용)
const legacyAllergy = (c: Cards['safety']) =>
  c.allergies ? <span className="font-bold">{c.allergies}</span>
    : c.allergy_recorded ? `(옛 저장본: 알레르기 줄 원문 미보관 · 기록 ${c.allergy_source ?? ''})` : '기록 없음';
function SafetyCard({ c, period }: { c: Cards['safety']; period?: string }) {
  const cr = c.creatinine;
  const trend = cr ? cr.trend : [];
  return (
    <Card n="④" title="신기능·체중·알레르기" period={period}>
      {cr ? (
        <>
          <div className="text-xl font-bold text-ink">
            Cr <span className="font-mono">{num(cr.latest.value)} mg/dL</span>
            {cr.ratio !== null && (
              <span className="ml-1.5 text-sm font-semibold text-ink-soft">
                (기저치의 {cr.ratio}배)
              </span>
            )}
          </div>
          {/* 신기능 추정치 (Cockcroft-Gault, render.py 와 같은 내용). 옛 저장본에는 칸이 없음 */}
          {c.crcl === undefined ? (
            <Muted>신기능 추정치 (Cockcroft-Gault): (옛 저장본에는 없음)</Muted>
          ) : (
            <Muted>
              신기능 추정치 (Cockcroft-Gault, 실측 체중 기준): {c.crcl === null
                ? '계산 불가 (나이·성별·체중(kg)·크레아티닌 중 누락)' : `${c.crcl} mL/min`}
            </Muted>
          )}
          <div className="flex flex-col sm:flex-row items-start gap-2">
            {/* ③카드 검사값과 같은 추이 그래프 (판단 없음, 이 환자의 Cr 최소~최대로만) */}
            <Sparkline s={{ label: 'Cr', unit: 'mg/dL', values: cr.baseline_past ? [cr.baseline, ...cr.trend] : cr.trend }} />
            <div className="overflow-x-auto flex-1">
            <table className="w-full text-sm text-center border border-hair font-mono">
              <tbody>
                <tr className="bg-paper text-ink-soft">
                  <td className="py-0.5 whitespace-nowrap font-sans">{cr.baseline_past ? `기저(과거 입원 ${cr.baseline.time.slice(0, 10)})` : '기저(입원 시)'}</td>
                  {trend.map((p) => <td key={p.time} className="py-0.5">{md(p.time)}</td>)}
                </tr>
                <tr className="font-semibold text-ink">
                  <td className="py-0.5">{num(cr.baseline.value)}</td>
                  {trend.map((p, i) => <td key={p.time} className={`py-0.5 ${i === trend.length - 1 ? 'font-bold' : ''}`}>{num(p.value)}</td>)}
                </tr>
              </tbody>
            </table>
            </div>
          </div>
        </>
      ) : <Empty>Creatinine 기록 없음</Empty>}
      <table className="w-full text-sm">
        <tbody>
          <tr className="border-t border-hair">
            <td className="py-1.5 text-ink-soft w-20">체중</td>
            <td className="py-1.5">{c.weight ? `${c.weight.value} (${md(c.weight.time)})` : '기록 없음'}</td>
          </tr>
          {/* 알레르기: 알레르기 목록과 기록 글의 알레르기 줄을 나란히, 원문 그대로 (render.py 와 같은 내용, 차이는 판단하지 않음) */}
          <tr className="border-t border-hair">
            <td className="py-1.5 text-ink-soft">알레르기 목록</td>
            <td className="py-1.5">
              {c.allergy_list === undefined ? '(옛 저장본에는 없음)' : allergyList(c.allergy_list)}
            </td>
          </tr>
          <tr className="border-t border-hair">
            <td className="py-1.5 text-ink-soft">알레르기 (기록 글)</td>
            <td className="py-1.5">
              {c.allergy
                ? <><span className="font-bold">{c.allergy.text}</span> ({c.allergy.kind} {c.allergy.time.slice(0, 10)})</>
                : legacyAllergy(c)}
            </td>
          </tr>
        </tbody>
      </table>
    </Card>
  );
}

// --- 본문 ---
export interface ConsultDocProps {
  cards: Cards;
  sections: Section[];
  questions: Question[];
  isReconsult: boolean;
  memo?: string;
  /** 섹션 문장을 그리는 방법. 미리보기는 문장을 눌러 근거를 보게 하고, 받은 화면은 글만 보여 준다 */
  renderSentences?: (sec: Section) => ReactNode;
  /** 자세히 보기를 처음부터 펼칠지 (검증 경고가 있거나 수정 중일 때) */
  detailOpen?: boolean;
  /** 자세히 보기 제목 옆에 붙일 표시 (검증 경고 수 등. 받은 화면에는 넘기지 않는다) */
  detailBadge?: ReactNode;
  /** 질문 옆에 붙일 조작 (미리보기에서 질문 빼기) */
  questionAction?: (q: Question, i: number) => ReactNode;
  excludedQuestions?: number[];
}

// 카드 4장 (EMR 원자료). 의뢰서 미리보기·받는 화면·카드만 보기(LLM 없음)가 모두 이것을 쓴다
export function CardGrid({ cards }: { cards: Cards }) {
  const per = (d?: number) => (d ? `최근 ${d}일` : undefined);
  return (
    <div className="grid grid-cols-1 gap-2.5 text-ink">
      <PathogenCard c={cards.pathogen} period={per(cards.periods?.micro)} />
      <AntibioticCard c={cards.antibiotics} period={per(cards.periods?.abx)} />
      <SeverityCard c={cards.severity} vdays={cards.periods?.vitals} period={cards.periods ? `활력징후 최근 ${cards.periods.vitals}일 · 검사 최근 ${cards.periods.labs}일` : undefined} />
      <SafetyCard c={cards.safety} period={per(cards.periods?.labs)} />
    </div>
  );
}

const MARK: Record<string, string> = { requester: ' (의뢰의 기재)', requester_edit: ' (의뢰의 수정)' };

export const plainSentences = (sec: Section) => (
  <>
    {sec.sentences.map((s) => (
      <span key={s.sid}>
        {s.text}
        {MARK[s.source] && <span className="text-[11px] font-bold text-amber-700">{MARK[s.source]}</span>}{' '}
      </span>
    ))}
  </>
);

export default function ConsultDoc({
  cards, sections, questions, isReconsult, memo, renderSentences = plainSentences,
  detailOpen, detailBadge, questionAction, excludedQuestions = []
}: ConsultDocProps) {
  const h = cards.header;
  const head = sections.filter((s) => SUMMARY_KEYS.includes(s.key));
  const detail = sections.filter((s) => !SUMMARY_KEYS.includes(s.key));
  const urgent = h.urgency && h.urgency !== '일반';

  return (
    <div className="space-y-3 text-ink">
      {/* 기본 정보: 장부 표지처럼 — 환자 번호는 font-mono, 응급도는 꽉 찬 태그 */}
      <div className="border-b-2 border-ink pb-3">
        <div className="flex items-end justify-between gap-3 flex-wrap mb-1.5">
          <span className="text-2xl font-bold text-ink">
            환자 <span className="font-mono">{h.subject_id}</span>
            <span className="text-base font-medium text-ink-soft ml-2">{h.age}세 · {h.gender}</span>
          </span>
          <span className={`px-2.5 py-1 rounded text-xs font-bold font-mono text-white ${urgent ? 'bg-red-700' : 'bg-blue-700'}`}>
            {isReconsult ? '재협진' : '협진'} · {h.urgency || '-'}
          </span>
        </div>
        <div className="flex flex-wrap gap-x-5 gap-y-1 text-sm text-ink-soft">
          <span>{h.requesting_dept} <b className="text-ink font-semibold">{h.requester}</b> 교수 → 감염내과 ({h.recipient ? `${h.recipient} 교수` : '지정 안 함'})</span>
          <span className="font-mono">기준 시점 {h.as_of.slice(0, 16)}</span>
          <span className="font-mono">입원 {md(h.admittime)}</span>
          <span>{h.dept}{h.ward ? ` · ${h.ward}` : ''}</span>
          <span className="font-mono">{h.weight ?? '체중 기록 없음'}</span>
        </div>
        {h.diagnosis?.trim() && (
          <div className="mt-1.5 text-sm text-ink">주진단 (의뢰의 기재): <b>{h.diagnosis}</b></div>
        )}
      </div>

      <div className="flex flex-wrap gap-3 text-[11px] font-semibold text-ink-soft">
        <span className="flex items-center gap-1"><span className="w-2 h-2 rounded-sm bg-ink-soft" />EMR 원자료 (기록 그대로)</span>
        <span className="flex items-center gap-1"><span className="w-2 h-2 rounded-sm bg-accent" />AI 작성 · 문장마다 근거와 대조</span>
      </div>

      {/* 핵심 요약 */}
      <div className="border-l-[3px] border-accent pl-4 py-0.5 space-y-2">
        {head.map((sec) => (
          <div key={sec.key}>
            <div className="text-[11px] font-bold font-mono text-accent mb-0.5 uppercase tracking-wide">{sec.title} · AI 작성</div>
            <div className="text-base leading-relaxed text-ink">{renderSentences(sec)}</div>
          </div>
        ))}
      </div>

      {/* 카드 4장: 항상 같은 자리 */}
      <CardGrid cards={cards} />

      {/* 의뢰 질문 */}
      <div>
        <h4 className="text-base font-bold text-ink mb-1">의뢰 질문</h4>
        <ol className="bg-white rounded-lg border border-hair shadow-sm divide-y divide-hair text-base">
          {questions.map((q, i) => {
            const excluded = excludedQuestions.includes(i);
            if (excluded && !questionAction) return null;
            return (
              <li key={i} className={`px-3 py-2 flex items-start gap-2 ${excluded ? 'opacity-40 line-through' : ''}`}>
                <span className="shrink-0 font-bold text-ink-soft">{i + 1 - excludedQuestions.filter((x) => x < i).length}.</span>
                <div className="flex-1">
                  {q.text}
                  {q.origin === 'agent' && <span className="ml-1.5 px-1 text-[11px] font-extrabold rounded bg-accent-soft text-accent border border-accent/40">AI 제안 · 의뢰의 포함</span>}
                  {q.origin === 'added' && <span className="ml-1.5 px-1 text-[11px] font-extrabold rounded bg-amber-50 text-amber-700 border border-amber-300">의뢰의 추가</span>}
                </div>
                {questionAction?.(q, i)}
              </li>
            );
          })}
        </ol>
      </div>

      {memo?.trim() && (
        <div>
          <h4 className="text-base font-bold text-ink mb-1">의뢰의 추가 메모</h4>
          <p className="text-base bg-white rounded-lg border border-hair shadow-sm px-3 py-2 whitespace-pre-wrap">{memo}</p>
        </div>
      )}

      {/* 자세히 보기: AI 가 쓴 병력·경과·영상 */}
      {detail.length > 0 && (
        <details open={detailOpen} className="bg-white rounded-lg border border-hair shadow-sm">
          <summary className="cursor-pointer select-none px-3 py-2.5 text-base font-bold text-blue-700 flex flex-wrap items-center gap-2">
            ▸ 자세히 보기
            <span className="text-xs font-semibold text-ink-soft">{detail.map((s) => s.title).join(' · ')}</span>
            <span className="text-[11px] font-bold text-accent">AI 작성</span>
            {detailBadge}
          </summary>
          <div className="px-3 pb-3 space-y-3 text-base leading-relaxed">
            {detail.map((sec) => (
              <div key={sec.key}>
                <b className="text-ink">{sec.title}</b>
                <div className="mt-0.5">{renderSentences(sec)}</div>
              </div>
            ))}
          </div>
        </details>
      )}
    </div>
  );
}
