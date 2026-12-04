import React, { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  ArrowRight,
  ArrowUp,
  BookOpen,
  Brain,
  ChevronDown,
  ChevronRight,
  Cpu,
  ExternalLink,
  HelpCircle,
  Sparkles,
  Square,
  Trash2,
  X,
} from 'lucide-react';
import { Button, cn } from './ui/button';
import { Thinking_indicator } from './Thinking_indicator';
import { streamQuickChat } from '@/lib/chat-service';
import { LLM_MODEL_OPTIONS, getLlmModelOption, type LlmModelOption } from '@/lib/llm-options';

interface FAQItem {
  id: string;
  question: string;
  answer: string;
}

const HOME_FAQS: FAQItem[] = [
  {
    id: 'faq-1',
    question: 'Đặt cọc mua nhà bằng giấy tay có hiệu lực không?',
    answer:
      'Theo Điều 328 Bộ luật Dân sự 2015, pháp luật không bắt buộc hợp đồng đặt cọc phải công chứng. Hợp đồng vẫn có hiệu lực nếu đáp ứng điều kiện giao dịch dân sự.',
  },
  {
    id: 'faq-2',
    question: 'Nghỉ việc cần báo trước bao nhiêu ngày?',
    answer:
      'Theo Điều 35 Bộ luật Lao động 2019: ít nhất 45 ngày với HĐLĐ không xác định thời hạn, 30 ngày với HĐLĐ xác định thời hạn 12–36 tháng, và 3 ngày làm việc với HĐLĐ dưới 12 tháng.',
  },
  {
    id: 'faq-3',
    question: 'LƯU HÀNH hỗ trợ những lĩnh vực nào?',
    answer:
      'Hệ thống hỗ trợ tra cứu và tư vấn định hướng 4 nhóm trọng tâm: Dân sự & Hợp đồng, Lao động & Bảo hiểm, Đất đai & Nhà ở, Doanh nghiệp & Đầu tư.',
  },
];

export interface FloatingChatbotRequest {
  prompt?: string;
  contextLabel?: string;
  articleSnippet?: string;
  quickPrompts?: string[];
  nonce: number;
}

export interface FloatingChatbotProps {
  mode?: 'home' | 'library';
  lawContext?: {
    lawName: string;
    soHieu?: string;
    activeArticle?: string | null;
  };
  externalRequest?: FloatingChatbotRequest | null;
}

interface PopupMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  contextLabel?: string;
  thinkingContent?: string;
  modelUsed?: string;
  isStreaming?: boolean;
}

const uid = () =>
  typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;

export const Floating_chatbot: React.FC<FloatingChatbotProps> = ({
  mode = 'home',
  lawContext,
  externalRequest,
}) => {
  const navigate = useNavigate();
  const [isOpen, setIsOpen] = useState(false);
  const [selectedFaq, setSelectedFaq] = useState<FAQItem | null>(null);
  const [messages, setMessages] = useState<PopupMessage[]>([]);
  const [input, setInput] = useState('');
  const [isGenerating, setIsGenerating] = useState(false);
  const [attachedContext, setAttachedContext] = useState<{
    label: string;
    snippet?: string;
    quickPrompts?: string[];
  } | null>(null);
  const [thinkingOpenMap, setThinkingOpenMap] = useState<Record<string, boolean>>({});

  const [selectedModelId, setSelectedModelId] = useState<LlmModelOption['id']>(() => {
    const saved = localStorage.getItem('luuhanh_llm_model_id');
    return getLlmModelOption(saved).id;
  });
  const [thinkingEnabled, setThinkingEnabled] = useState<boolean>(() => {
    return localStorage.getItem('luuhanh_thinking_enabled') === 'true';
  });

  const selectedModel = getLlmModelOption(selectedModelId);
  const listRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const abortRef = useRef<AbortController | null>(null);

  // Mở pop-up và gán ngữ cảnh Điều luật / Văn bản khi được gọi từ Library hoặc Law_reader
  const [seenNonce, setSeenNonce] = useState<number | null>(null);
  if (externalRequest && externalRequest.nonce !== seenNonce) {
    setSeenNonce(externalRequest.nonce);
    setIsOpen(true);
    setSelectedFaq(null);
    if (externalRequest.contextLabel) {
      setAttachedContext({
        label: externalRequest.contextLabel,
        snippet: externalRequest.articleSnippet,
        quickPrompts: externalRequest.quickPrompts,
      });
    }
    if (typeof externalRequest.prompt === 'string') {
      setInput(externalRequest.prompt);
    }
  }

  useEffect(() => {
    if (!isOpen) return;
    requestAnimationFrame(() => {
      const el = inputRef.current;
      if (el) {
        el.focus();
        el.setSelectionRange(el.value.length, el.value.length);
      }
    });
  }, [isOpen, seenNonce]);

  useEffect(() => {
    const el = listRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages, isGenerating]);

  useEffect(() => {
    return () => abortRef.current?.abort();
  }, []);

  const handleSelectModel = (id: LlmModelOption['id']) => {
    setSelectedModelId(id);
    localStorage.setItem('luuhanh_llm_model_id', id);
  };

  const toggleThinkingMode = () => {
    const next = !thinkingEnabled;
    setThinkingEnabled(next);
    localStorage.setItem('luuhanh_thinking_enabled', String(next));
  };

  const toggleThinkingMsg = (msg: PopupMessage) => {
    const open = msg.id in thinkingOpenMap ? thinkingOpenMap[msg.id] : (!!msg.isStreaming && !msg.content);
    setThinkingOpenMap((prev) => ({ ...prev, [msg.id]: !open }));
  };

  const isThinkingOpen = (msg: PopupMessage) =>
    msg.id in thinkingOpenMap ? thinkingOpenMap[msg.id] : (!!msg.isStreaming && !msg.content);

  const handleSend = async (overrideText?: string) => {
    const raw = (overrideText ?? input).trim();
    if (!raw || isGenerating) return;

    const ctxLabel =
      attachedContext?.label ||
      (mode === 'library' && lawContext
        ? lawContext.activeArticle
          ? `Điều ${lawContext.activeArticle} · ${lawContext.lawName}`
          : lawContext.lawName
        : undefined);

    if (!overrideText) setInput('');
    setSelectedFaq(null);

    const historySnapshot = messages
      .filter((m) => !m.isStreaming && m.content.trim())
      .map((m) => ({ role: m.role, content: m.content }));

    const userMsg: PopupMessage = {
      id: `u-${uid()}`,
      role: 'user',
      content: raw,
      contextLabel: ctxLabel,
    };
    const aiId = `a-${uid()}`;
    const aiMsg: PopupMessage = {
      id: aiId,
      role: 'assistant',
      content: '',
      isStreaming: true,
    };

    setMessages((prev) => [...prev, userMsg, aiMsg]);
    setIsGenerating(true);

    const ctrl = new AbortController();
    abortRef.current = ctrl;

    await streamQuickChat(
      raw,
      {
        onThinkingChunk: (thinkingContent) => {
          setMessages((prev) =>
            prev.map((m) => (m.id === aiId ? { ...m, thinkingContent, isStreaming: true } : m)),
          );
        },
        onChunk: (chunkText) => {
          setMessages((prev) =>
            prev.map((m) => (m.id === aiId ? { ...m, content: chunkText, isStreaming: true } : m)),
          );
        },
        onComplete: (fullText, _info, meta) => {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === aiId
                ? {
                    ...m,
                    content: fullText,
                    isStreaming: false,
                    thinkingContent: meta?.thinkingContent ?? m.thinkingContent,
                    modelUsed: meta?.modelUsed,
                  }
                : m,
            ),
          );
          setIsGenerating(false);
        },
        onError: (err) => {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === aiId ? { ...m, content: `⚠️ Lỗi: ${err.message}`, isStreaming: false } : m,
            ),
          );
          setIsGenerating(false);
        },
      },
      ctrl.signal,
      {
        history: historySnapshot,
        mode,
        contextLabel: ctxLabel,
        contextText: attachedContext?.snippet,
        llmProvider: selectedModel.provider,
        llmModel: selectedModel.model,
        thinking: selectedModel.supportsNativeThinking && thinkingEnabled,
      },
    );
  };

  const handleStop = () => {
    abortRef.current?.abort();
    setMessages((prev) =>
      prev.map((m) => (m.isStreaming ? { ...m, isStreaming: false } : m)),
    );
    setIsGenerating(false);
  };

  const defaultLibraryQuickPrompts = lawContext
    ? [
        lawContext.activeArticle
          ? `Giải thích dễ hiểu Điều ${lawContext.activeArticle} (${lawContext.lawName})`
          : `Tóm tắt phạm vi điều chỉnh của ${lawContext.lawName}`,
        lawContext.activeArticle
          ? `Ví dụ áp dụng thực tế Điều ${lawContext.activeArticle}`
          : `Những điểm quan trọng cần lưu ý trong ${lawContext.lawName}`,
      ]
    : [
        'Hợp đồng đặt cọc mua bán nhà đất cần lưu ý điều gì?',
        'Thời hạn báo trước khi đơn phương chấm dứt hợp đồng lao động?',
      ];

  const quickPrompts = attachedContext?.quickPrompts?.length
    ? attachedContext.quickPrompts
    : defaultLibraryQuickPrompts;

  return (
    <div className="fixed bottom-6 right-6 z-50 flex flex-col items-end">
      {/* CHAT POPOVER WINDOW */}
      {isOpen && (
        <div className="mb-3 flex h-[min(560px,calc(100dvh-7rem))] w-[calc(100vw-2rem)] sm:w-[420px] flex-col rounded-2xl border border-slate-200 bg-white shadow-2xl overflow-hidden font-sans editorial-rise">
          {/* Header */}
          <div className="flex shrink-0 items-center justify-between gap-2 border-b border-slate-200 bg-[#0F172A] px-4 py-3 text-white">
            <div className="flex min-w-0 items-center gap-2.5">
              <div className="relative flex size-8 shrink-0 items-center justify-center rounded-lg bg-white p-0.5 overflow-hidden">
                <img src="/logo.png" alt="Logo" className="size-full object-contain" />
              </div>
              <div className="min-w-0">
                <h3 className="font-bold text-sm leading-tight truncate">
                  {mode === 'library' ? 'Hỏi Đáp Điều Luật AI' : 'Trợ lý Nhanh LƯU HÀNH'}
                </h3>
                <p className="mt-0.5 flex items-center gap-1 text-[11px] text-blue-300 truncate">
                  <Sparkles className="size-3 shrink-0" />
                  <span className="truncate">
                    {attachedContext?.label ||
                      (mode === 'library' && lawContext
                        ? lawContext.activeArticle
                          ? `Đang đọc Điều ${lawContext.activeArticle} · ${lawContext.lawName}`
                          : lawContext.lawName
                        : 'Trả lời nhanh theo ngữ cảnh')}
                  </span>
                </p>
              </div>
            </div>

            <div className="flex shrink-0 items-center gap-1">
              {messages.length > 0 && (
                <button
                  type="button"
                  onClick={() => {
                    handleStop();
                    setMessages([]);
                  }}
                  title="Xoá hội thoại trong pop-up"
                  aria-label="Xoá hội thoại"
                  className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white cursor-pointer"
                >
                  <Trash2 className="size-4" />
                </button>
              )}
              <button
                type="button"
                onClick={() => {
                  setIsOpen(false);
                  navigate('/tro-ly', {
                    state: input.trim()
                      ? { prefill: input.trim() }
                      : attachedContext?.label
                      ? { prefill: `Theo ${attachedContext.label}, ` }
                      : undefined,
                  });
                }}
                title="Mở trang Trợ lý đầy đủ"
                aria-label="Mở trang Trợ lý đầy đủ"
                className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white cursor-pointer"
              >
                <ExternalLink className="size-4" />
              </button>
              <button
                type="button"
                onClick={() => setIsOpen(false)}
                aria-label="Đóng pop-up"
                className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white cursor-pointer"
              >
                <X className="size-4" />
              </button>
            </div>
          </div>

          {/* Messages / Empty State Body */}
          <div ref={listRef} className="lib-scroll min-h-0 flex-1 overflow-y-auto bg-[#F8FAFC] p-3.5 space-y-3">
            {messages.length === 0 ? (
              selectedFaq ? (
                <div className="space-y-3">
                  <button
                    type="button"
                    onClick={() => setSelectedFaq(null)}
                    className="inline-flex items-center gap-1 text-xs font-semibold text-[#2563EB] hover:underline cursor-pointer"
                  >
                    ← Quay lại
                  </button>
                  <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-xs">
                    <h4 className="font-bold text-sm text-[#0F172A]">{selectedFaq.question}</h4>
                    <p className="mt-2 text-xs leading-relaxed text-slate-600">{selectedFaq.answer}</p>
                    <Button
                      variant="accent"
                      size="sm"
                      onClick={() => handleSend(selectedFaq.question)}
                      className="mt-3 w-full justify-center gap-1.5 text-xs"
                    >
                      <span>Hỏi AI chi tiết hơn</span>
                      <ArrowRight className="size-3.5" />
                    </Button>
                  </div>
                </div>
              ) : (
                <div className="space-y-3">
                  {mode === 'library' ? (
                    <>
                      <div className="rounded-xl border border-blue-200/80 bg-blue-50/70 p-3 text-xs text-slate-700 leading-relaxed">
                        <div className="flex items-center gap-1.5 font-semibold text-[#2563EB] mb-1">
                          <BookOpen className="size-3.5" />
                          <span>
                            {attachedContext?.label ||
                              (lawContext ? lawContext.lawName : 'Hỏi đáp trong Thư viện pháp luật')}
                          </span>
                        </div>
                        <p>
                          Nhập câu hỏi hoặc tình huống của bạn bên dưới để AI giải thích và đối chiếu trực tiếp ngay tại đây.
                        </p>
                      </div>

                      <div className="space-y-1.5">
                        <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                          Gợi ý hỏi nhanh
                        </p>
                        {quickPrompts.map((q, idx) => (
                          <button
                            key={idx}
                            type="button"
                            onClick={() => handleSend(q)}
                            className="group flex w-full items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-left text-xs font-medium text-[#0F172A] transition-all hover:border-[#2563EB] hover:bg-blue-50/40 cursor-pointer"
                          >
                            <span className="line-clamp-2">{q}</span>
                            <ChevronRight className="size-3.5 shrink-0 text-slate-400 group-hover:text-[#2563EB]" />
                          </button>
                        ))}
                      </div>
                    </>
                  ) : (
                    <>
                      <div className="rounded-xl border border-slate-200 bg-white p-3 text-xs text-slate-600 leading-relaxed">
                        Nhập trực tiếp câu hỏi pháp lý bên dưới để nhận phản hồi RAG AI ngay tại trang chủ, hoặc chọn nhanh:
                      </div>

                      <div className="space-y-1.5">
                        <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase text-slate-500">
                          <HelpCircle className="size-3.5 text-[#2563EB]" />
                          <span>Câu hỏi thường gặp</span>
                        </div>
                        {HOME_FAQS.map((faq) => (
                          <button
                            key={faq.id}
                            type="button"
                            onClick={() => setSelectedFaq(faq)}
                            className="group flex w-full items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white p-2.5 text-left text-xs font-medium text-[#0F172A] transition-all hover:border-[#2563EB] hover:bg-slate-50 cursor-pointer"
                          >
                            <span className="line-clamp-2">{faq.question}</span>
                            <ChevronRight className="size-4 shrink-0 text-slate-400 group-hover:text-[#2563EB]" />
                          </button>
                        ))}
                      </div>
                    </>
                  )}
                </div>
              )
            ) : (
              <>
                {messages.map((msg) => (
                  <div
                    key={msg.id}
                    className={cn('flex flex-col', msg.role === 'user' ? 'items-end' : 'items-start')}
                  >
                    {msg.role === 'user' ? (
                      <div className="max-w-[88%] rounded-2xl rounded-tr-sm bg-[#0F172A] px-3.5 py-2.5 text-xs leading-relaxed text-white shadow-xs">
                        {msg.contextLabel && (
                          <p className="mb-1 text-[10px] font-medium text-blue-300 truncate">
                            📌 {msg.contextLabel}
                          </p>
                        )}
                        <p className="whitespace-pre-wrap">{msg.content}</p>
                      </div>
                    ) : (
                      <>
                        <div className="w-full rounded-2xl rounded-tl-sm border border-slate-200 bg-white p-3 text-xs leading-relaxed text-[#0F172A] shadow-xs">
                          {msg.content ? (
                            <div className={cn('space-y-2', msg.isStreaming && 'typing-cursor')}>
                              <ReactMarkdown
                                remarkPlugins={[remarkGfm]}
                                components={{
                                  p: ({ children }) => <p className="mb-2 last:mb-0 leading-relaxed">{children}</p>,
                                  strong: ({ children }) => <strong className="font-semibold text-[#0F172A]">{children}</strong>,
                                  ul: ({ children }) => <ul className="list-disc list-inside space-y-1 my-1">{children}</ul>,
                                  ol: ({ children }) => <ol className="list-decimal list-inside space-y-1 my-1">{children}</ol>,
                                  li: ({ children }) => <li className="leading-relaxed">{children}</li>,
                                  code: ({ children }) => (
                                    <code className="rounded bg-slate-100 px-1 py-0.5 font-mono text-[11px] text-[#2563EB]">
                                      {children}
                                    </code>
                                  ),
                                }}
                              >
                                {msg.content}
                              </ReactMarkdown>
                            </div>
                          ) : (
                            <Thinking_indicator className="text-xs" />
                          )}
                        </div>

                        {(msg.thinkingContent || (msg.modelUsed && !msg.isStreaming)) && (
                          <div className="mt-1.5 w-full px-1 space-y-1.5 text-[11px] text-slate-500">
                            <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
                              {msg.thinkingContent && (
                                <button
                                  type="button"
                                  onClick={() => toggleThinkingMsg(msg)}
                                  className="inline-flex items-center gap-1 text-[11px] text-slate-500 hover:text-slate-700 transition-colors cursor-pointer"
                                >
                                  <Brain className={cn('size-3', msg.isStreaming && !msg.content && 'animate-pulse')} />
                                  <span>
                                    {msg.isStreaming && !msg.content
                                      ? 'Đang suy nghĩ (Thinking)...'
                                      : 'Đã suy nghĩ (Thinking)'}
                                  </span>
                                  {isThinkingOpen(msg) ? (
                                    <ChevronDown className="size-3" />
                                  ) : (
                                    <ChevronRight className="size-3" />
                                  )}
                                </button>
                              )}

                              {msg.modelUsed && !msg.isStreaming && (
                                <span className="font-mono text-[10px] text-slate-400">
                                  {msg.modelUsed}
                                </span>
                              )}
                            </div>

                            {msg.thinkingContent && isThinkingOpen(msg) && (
                              <div className="max-h-40 overflow-y-auto border-l-2 border-slate-200 pl-2.5 py-0.5 text-[11px] text-slate-500 whitespace-pre-wrap leading-relaxed">
                                {msg.thinkingContent}
                              </div>
                            )}
                          </div>
                        )}
                      </>
                    )}
                  </div>
                ))}

                {/* Gợi ý nhanh thêm khi vừa mở ngữ cảnh Điều luật mới */}
                {attachedContext?.quickPrompts && !isGenerating && (
                  <div className="flex flex-wrap gap-1.5 pt-1">
                    {attachedContext.quickPrompts.map((q, i) => (
                      <button
                        key={i}
                        type="button"
                        onClick={() => handleSend(q)}
                        className="rounded-lg border border-blue-200 bg-blue-50/70 px-2.5 py-1 text-[11px] font-medium text-[#2563EB] hover:bg-blue-100/70 cursor-pointer"
                      >
                        {q}
                      </button>
                    ))}
                  </div>
                )}
              </>
            )}
          </div>

          {/* Interactive Input Footer */}
          <div className="shrink-0 border-t border-slate-200 bg-white p-2.5 space-y-2">
            {attachedContext && (
              <div className="flex items-center justify-between gap-2 rounded-lg bg-blue-50 px-2.5 py-1 text-[11px] text-[#2563EB]">
                <span className="truncate font-medium">📌 Ngữ cảnh: {attachedContext.label}</span>
                <button
                  type="button"
                  onClick={() => setAttachedContext(null)}
                  aria-label="Bỏ ngữ cảnh"
                  className="shrink-0 rounded p-0.5 hover:bg-blue-100 cursor-pointer"
                >
                  <X className="size-3" />
                </button>
              </div>
            )}

            <form
              onSubmit={(e) => {
                e.preventDefault();
                void handleSend();
              }}
              className="flex items-end gap-2 rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 focus-within:border-[#2563EB] focus-within:ring-2 focus-within:ring-[#2563EB]/15"
            >
              <textarea
                ref={inputRef}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                    e.preventDefault();
                    void handleSend();
                  }
                }}
                rows={1}
                placeholder={
                  attachedContext
                    ? `Hỏi về ${attachedContext.label}…`
                    : mode === 'library'
                    ? 'Nhập câu hỏi về văn bản hoặc điều luật…'
                    : 'Nhập câu hỏi pháp lý của bạn…'
                }
                className="max-h-24 flex-1 resize-none bg-transparent py-1 text-xs leading-relaxed text-[#0F172A] placeholder-slate-400 focus:outline-none"
              />
              {isGenerating ? (
                <button
                  type="button"
                  onClick={handleStop}
                  aria-label="Dừng"
                  className="mb-0.5 flex size-7 shrink-0 items-center justify-center rounded-lg bg-red-50 text-red-600 hover:bg-red-100 cursor-pointer"
                >
                  <Square className="size-3 fill-current" />
                </button>
              ) : (
                <button
                  type="submit"
                  disabled={!input.trim()}
                  aria-label="Gửi câu hỏi"
                  className="mb-0.5 flex size-7 shrink-0 items-center justify-center rounded-lg bg-[#2563EB] text-white transition-colors hover:bg-[#1D4ED8] disabled:bg-slate-200 disabled:text-slate-400 cursor-pointer disabled:cursor-default"
                >
                  <ArrowUp className="size-3.5" />
                </button>
              )}
            </form>

            {/* Compact Model + Qwen3-only Thinking bar */}
            <div className="flex items-center justify-between gap-2">
              <label className="inline-flex min-w-0 flex-1 items-center gap-1 rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] text-slate-600">
                <Cpu className="size-3 shrink-0 text-[#2563EB]" />
                <select
                  aria-label="Chọn mô hình AI"
                  value={selectedModelId}
                  onChange={(e) => handleSelectModel(e.target.value as LlmModelOption['id'])}
                  className="w-full truncate bg-transparent text-[11px] font-medium focus:outline-none cursor-pointer"
                >
                  {LLM_MODEL_OPTIONS.map((opt) => (
                    <option key={opt.id} value={opt.id}>
                      {opt.shortLabel}
                    </option>
                  ))}
                </select>
              </label>

              {selectedModel.supportsNativeThinking && (
                <button
                  type="button"
                  onClick={toggleThinkingMode}
                  aria-pressed={thinkingEnabled}
                  className={cn(
                    'inline-flex shrink-0 items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] font-semibold transition-colors cursor-pointer',
                    thinkingEnabled
                      ? 'border-[#2563EB] bg-[#2563EB]/10 text-[#2563EB]'
                      : 'border-slate-200 bg-slate-50 text-slate-600 hover:border-slate-300',
                  )}
                >
                  <Brain className="size-3" />
                  <span>Thinking</span>
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      {/* FLOATING BUTTON */}
      <button
        type="button"
        onClick={() => setIsOpen((o) => !o)}
        aria-label={isOpen ? 'Thu gọn trợ lý AI' : 'Mở trợ lý AI'}
        className="group relative flex size-14 items-center justify-center rounded-full bg-[#0F172A] text-white shadow-2xl transition-transform hover:scale-110 focus:outline-none focus:ring-4 focus:ring-[#2563EB]/40 border-2 border-white cursor-pointer"
      >
        <span className="absolute -inset-1 rounded-full bg-[#2563EB] opacity-40 animate-ping" />
        <img
          src="/sparkles.png"
          alt="Sparkle"
          className="absolute -top-1.5 -right-1.5 size-5 animate-pulse drop-shadow-md"
        />
        <div className="relative z-10 flex size-9 items-center justify-center rounded-full bg-white p-1 overflow-hidden shadow-xs">
          <img src="/logo.png" alt="Logo Bot" className="size-full object-contain" />
        </div>
      </button>
    </div>
  );
};
