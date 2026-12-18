import React, { useMemo, useState } from 'react';
import { ShieldCheck, AlertTriangle, XCircle, HelpCircle, ChevronDown, ChevronRight, Wrench, Database, Clock, BookOpen } from 'lucide-react';
import { lawPath, normalizeArticleNumber } from '@/lib/library/library-service';
import type { CitationCheck, CitationReport, LegalChunk, VerboseRAGInfo } from '@/lib/session-store';

/**
 * Stage 6 — hiển thị kết quả kiểm chứng trích dẫn dưới câu trả lời, kèm các nguồn RAG (Top-K) đã đưa cho model.
 * Gộp các lần trích cùng một Điều; trạng thái xấu nhất đại diện cho cả nhóm.
 */

type Status = CitationCheck['status'];

const STATUS_META: Record<Status, { label: string; hint: string; icon: React.ElementType; cls: string; rank: number }> = {
  invalid: { label: 'Không hợp lệ', icon: XCircle, rank: 0,
    hint: 'Điều không tồn tại, văn bản đã hết hiệu lực, hoặc nội dung Điều không nói điều câu trả lời nêu.',
    cls: 'bg-[#FEE2E2] text-[#DC2626] border-[#DC2626]/20 dark:bg-red-950/40 dark:text-red-300' },
  unverifiable: { label: 'Không kiểm chứng được', icon: HelpCircle, rank: 1,
    hint: 'Văn bản không có trong cơ sở dữ liệu nên chưa kiểm được — không có nghĩa là sai.',
    cls: 'bg-slate-100 text-slate-600 border-slate-300 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-600' },
  warning: { label: 'Lưu ý', icon: AlertTriangle, rank: 2,
    hint: 'Văn bản hết hiệu lực một phần / chưa rõ hiệu lực, hoặc Điều chỉ khớp một phần nhận định.',
    cls: 'bg-[#FEF3C7] text-[#B45309] border-[#D97706]/20 dark:bg-amber-950/40 dark:text-amber-300' },
  valid: { label: 'Hợp lệ', icon: ShieldCheck, rank: 3,
    hint: 'Điều tồn tại, văn bản còn hiệu lực và nội dung khớp nhận định.',
    cls: 'bg-[#DCFCE7] text-[#16A34A] border-[#16A34A]/20 dark:bg-green-950/40 dark:text-green-300' },
};

const STATUS_ORDER: Status[] = ['valid', 'warning', 'invalid', 'unverifiable'];

function citationLabel(c: CitationCheck): string {
  const parts = [c.diem && `điểm ${c.diem}`, c.khoan && `khoản ${c.khoan}`, `Điều ${c.dieu}`].filter(Boolean);
  const doc = [c.loai, c.so_hieu].filter(Boolean).join(' ');
  return `${parts.join(' ')}${doc ? ` · ${doc}` : ''}`;
}

const articleKey = (docId?: string | null, dieu?: string | null) =>
  `${docId || ''}|${normalizeArticleNumber(dieu) || ''}`;

interface Props {
  report?: CitationReport;
  verboseInfo?: VerboseRAGInfo;
  isDark?: boolean;
  resolveLibraryLaw?: (doc: LegalChunk) => { id: string } | undefined;
}

export const Citation_report: React.FC<Props> = ({ report, verboseInfo, isDark = false, resolveLibraryLaw }) => {
  const nInvalid = report?.counts?.invalid || 0;
  const [open, setOpen] = useState(nInvalid > 0);

  const groups = useMemo(() => {
    const map = new Map<string, { item: CitationCheck; reasons: Set<string>; n: number }>();
    for (const c of report?.citations || []) {
      const key = `${c.doc_id || c.text}|${c.dieu}|${c.khoan || ''}`;
      const g = map.get(key);
      if (!g) {
        map.set(key, { item: c, reasons: new Set(c.reason_texts || []), n: 1 });
      } else {
        g.n += 1;
        (c.reason_texts || []).forEach((r) => g.reasons.add(r));
        if (STATUS_META[c.status].rank < STATUS_META[g.item.status].rank) g.item = c;
      }
    }
    return [...map.values()].sort((a, b) => STATUS_META[a.item.status].rank - STATUS_META[b.item.status].rank);
  }, [report]);

  const topKDocs = verboseInfo?.topKDocs || [];

  // Ánh xạ hai chiều trích dẫn ↔ nguồn RAG theo (văn bản, Điều)
  const docRank = useMemo(() => {
    const m = new Map<string, number>();
    topKDocs.forEach((d, i) => {
      const k = articleKey(d.doc_id, d.dieu);
      if (!m.has(k)) m.set(k, i + 1);
    });
    return m;
  }, [topKDocs]);

  const citedStatus = useMemo(() => {
    const m = new Map<string, Status>();
    for (const c of report?.citations || []) {
      if (!c.doc_id) continue;
      const k = articleKey(c.doc_id, c.dieu);
      const prev = m.get(k);
      if (!prev || STATUS_META[c.status].rank < STATUS_META[prev].rank) m.set(k, c.status);
    }
    return m;
  }, [report]);

  const hasCitations = !!report && report.n_citations > 0;
  if (!hasCitations && topKDocs.length === 0) return null;

  const counts = report?.counts || {};
  const repaired = report?.repair?.accepted;
  const muted = isDark ? 'text-slate-400' : 'text-slate-500';

  return (
    <div className={`mt-4 rounded-xl border text-sm ${isDark ? 'border-slate-800 bg-slate-950/40' : 'border-slate-200 bg-slate-50/70'}`}>
      <button
        onClick={() => setOpen(!open)}
        className="flex w-full items-center justify-between gap-2 px-3 py-2 cursor-pointer"
        aria-expanded={open}
      >
        <span className="flex flex-wrap items-center gap-1.5 font-semibold">
          <ShieldCheck className="size-4 text-[#2563EB]" />
          <span className={isDark ? 'text-slate-200' : 'text-slate-700'}>Kiểm chứng trích dẫn</span>
          {STATUS_ORDER.map((s) =>
            counts[s] ? (
              <span key={s} className={`rounded-md border px-1.5 py-0.5 text-xs font-semibold ${STATUS_META[s].cls}`}>
                {counts[s]} {STATUS_META[s].label.toLowerCase()}
              </span>
            ) : null
          )}
          {topKDocs.length > 0 && (
            <span className={`rounded-md border px-1.5 py-0.5 text-xs font-medium ${isDark ? 'border-slate-700 bg-slate-800/80 text-slate-300' : 'border-slate-200 bg-white text-slate-600'}`}>
              {topKDocs.length} nguồn RAG
            </span>
          )}
          {verboseInfo?.timeTaken !== undefined && (
            <span className={`inline-flex items-center gap-1 text-xs font-normal ${muted}`}>
              <Clock className="size-3" />
              {verboseInfo.timeTaken.toFixed(2)}s
            </span>
          )}
        </span>
        <ChevronDown className={`size-4 shrink-0 transition-transform ${open ? 'rotate-180' : ''} ${muted}`} />
      </button>

      {repaired && (
        <p className={`flex items-center gap-1.5 px-3 pb-2 text-xs ${muted}`}>
          <Wrench className="size-3.5" />
          Câu trả lời đã được tự động viết lại để sửa {report?.repair?.invalid_before} trích dẫn không hợp lệ.
        </p>
      )}

      {nInvalid > 0 && (
        <p className="flex items-start gap-1.5 px-3 pb-2 text-[13px] font-medium text-[#DC2626] dark:text-red-300">
          <XCircle className="mt-0.5 size-3.5 shrink-0" />
          <span>Câu trả lời vẫn chứa {nInvalid} trích dẫn không hợp lệ — kiểm tra lại trước khi dùng.</span>
        </p>
      )}

      {open && (
        <div className={`space-y-3 border-t px-3 py-2.5 ${isDark ? 'border-slate-800' : 'border-slate-200'}`}>
          {groups.length > 0 && (
            <ul className="space-y-1.5">
              {groups.map(({ item, reasons, n }) => {
                const meta = STATUS_META[item.status];
                const Icon = meta.icon;
                const rank = item.doc_id ? docRank.get(articleKey(item.doc_id, item.dieu)) : undefined;
                return (
                  <li key={`${item.doc_id}-${item.dieu}-${item.khoan}-${item.start}`} className="flex items-start gap-2">
                    <span className={`mt-0.5 inline-flex shrink-0 items-center gap-1 rounded-md border px-1.5 py-0.5 text-xs font-semibold ${meta.cls}`}
                          title={meta.hint}>
                      <Icon className="size-3.5" />
                      {meta.label}
                    </span>
                    <div className="min-w-0">
                      <p className={`font-medium ${isDark ? 'text-slate-200' : 'text-slate-800'}`}>
                        {citationLabel(item)}
                        {n > 1 && <span className="ml-1 text-xs text-slate-400">×{n}</span>}
                        {rank ? (
                          <span className="ml-1.5 rounded bg-[#2563EB]/10 px-1.5 py-0.5 text-xs font-semibold text-[#2563EB]"
                                title="Vị trí của Điều này trong danh sách nguồn RAG bên dưới">
                            Nguồn #{rank}
                          </span>
                        ) : item.doc_id && !item.in_context ? (
                          <span className="ml-1.5 rounded bg-slate-200/70 px-1.5 py-0.5 text-xs text-slate-600 dark:bg-slate-800 dark:text-slate-300"
                                title="Model tự nêu Điều này, không lấy từ nguồn RAG">
                            Ngoài nguồn RAG
                          </span>
                        ) : null}
                      </p>
                      {item.title && (
                        <p className={`truncate text-[13px] ${isDark ? 'text-slate-400' : 'text-slate-600'}`} title={item.title}>{item.title}</p>
                      )}
                      {reasons.size > 0 && (
                        <p className={`text-[13px] ${isDark ? 'text-slate-300' : 'text-slate-700'}`}>{[...reasons].join(' · ')}</p>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          )}

          {topKDocs.length > 0 && (
            <div className={`space-y-2 ${groups.length > 0 ? `border-t pt-2.5 ${isDark ? 'border-slate-800' : 'border-slate-200'}` : ''}`}>
              <div className={`flex items-center justify-between text-xs font-semibold ${muted}`}>
                <span className="flex items-center gap-1.5">
                  <Database className="size-3.5 text-[#2563EB]" />
                  Nguồn pháp lý đã đối chiếu ({topKDocs.length}) · xếp theo độ liên quan, không theo độ đúng
                </span>
                {verboseInfo?.stageTimings && (
                  <span className="font-mono text-[11px] font-normal text-slate-400">
                    Evol {verboseInfo.stageTimings.queryEvolution?.toFixed(2)}s · RRF {verboseInfo.stageTimings.retrieval?.toFixed(2)}s · Rerank {verboseInfo.stageTimings.rerank?.toFixed(2)}s
                  </span>
                )}
              </div>
              <div className="max-h-60 space-y-1.5 overflow-y-auto pr-1">
                {topKDocs.map((doc, docIdx) => {
                  const law = resolveLibraryLaw?.(doc);
                  const status = citedStatus.get(articleKey(doc.doc_id, doc.dieu));
                  return (
                    <div
                      key={doc.chunk_id || docIdx}
                      className={`rounded-lg border p-2.5 text-xs ${isDark ? 'border-slate-800 bg-slate-900/70' : 'border-slate-200 bg-white'}`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-1.5 font-mono">
                          <span className="rounded bg-[#2563EB] px-1.5 py-0.5 text-[11px] font-bold text-white">
                            #{docIdx + 1}
                          </span>
                          <span className={`font-semibold ${isDark ? 'text-slate-200' : 'text-slate-800'}`}>
                            {doc.metadata?.so_hieu || doc.doc_id}
                          </span>
                          {doc.dieu && (
                            <span className={`rounded px-1.5 py-0.5 text-[11px] ${isDark ? 'bg-slate-800 text-slate-300' : 'bg-slate-100 text-slate-600'}`}>
                              Điều {doc.dieu}
                            </span>
                          )}
                          {hasCitations && (status ? (
                            <span className={`rounded border px-1.5 py-0.5 font-sans text-xs font-semibold ${STATUS_META[status].cls}`}
                                  title={STATUS_META[status].hint}>
                              Được trích · {STATUS_META[status].label}
                            </span>
                          ) : (
                            <span className="rounded border border-slate-200 px-1.5 py-0.5 font-sans text-xs text-slate-500 dark:border-slate-700 dark:text-slate-400"
                                  title="Câu trả lời không có trích dẫn ghi rõ Điều này (trích chỉ ghi khoản/điểm mà thiếu số Điều thì chưa nhận ra được)">
                              Không thấy trích
                            </span>
                          ))}
                        </div>
                        <span className="font-mono text-[11px] font-semibold text-emerald-600 dark:text-emerald-400">
                          {doc.score.toFixed(3)}
                        </span>
                      </div>
                      <p className={`mt-1 line-clamp-2 leading-relaxed ${isDark ? 'text-slate-300' : 'text-slate-600'}`}>
                        {doc.content}
                      </p>
                      {law && (
                        <a
                          href={lawPath(law.id, normalizeArticleNumber(doc.dieu))}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="group/lib mt-1.5 inline-flex items-center gap-1 font-semibold text-[#2563EB] hover:underline underline-offset-2"
                        >
                          <BookOpen className="size-3" />
                          Đọc toàn văn trong Thư viện
                          <ChevronRight className="size-3 transition-transform group-hover/lib:translate-x-0.5" />
                        </a>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          <p className={`text-xs ${muted}`}>
            Rê chuột lên nhãn để xem ý nghĩa. “Không kiểm chứng được” không có nghĩa là sai.
          </p>
        </div>
      )}
    </div>
  );
};
