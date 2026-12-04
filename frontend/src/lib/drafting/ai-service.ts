import type { ChatMessage, DraftTemplate, FieldValue, FieldValues } from './types';
import type { LlmProvider } from '../llm-options';

// Gọi trợ lý soạn thảo ở backend (backend/src/api/routers/drafting.py). Trình duyệt không gọi thẳng
// LM Studio được (bị chặn CORS), nên mọi yêu cầu đi qua FastAPI.

const RAG_BACKEND_URL = import.meta.env.VITE_RAG_BACKEND_URL || 'http://localhost:8000';

export interface AssistResult {
  reply: string;
  edits: { field: string; value: FieldValue }[];
  dropped: { field: string; reason: string }[];
  model?: string;
  thinking?: string;
}

export interface AssistantStatus {
  available: boolean;
  model?: string;
  detail?: string;
}

export async function getAssistantStatus(
  options?: { llmProvider?: LlmProvider; llmModel?: string },
  signal?: AbortSignal,
): Promise<AssistantStatus> {
  try {
    const params = new URLSearchParams();
    if (options?.llmProvider) params.set('llm_provider', options.llmProvider);
    if (options?.llmModel) params.set('llm_model', options.llmModel);
    const qs = params.toString();
    const url = `${RAG_BACKEND_URL}/api/drafting/status${qs ? `?${qs}` : ''}`;
    const res = await fetch(url, { signal });
    if (!res.ok) return { available: false };
    return (await res.json()) as AssistantStatus;
  } catch {
    return { available: false };
  }
}

export async function askAssistant(
  args: {
    template: DraftTemplate;
    values: FieldValues;
    history: ChatMessage[];
    message: string;
    focusField?: string | null;
    llmProvider?: LlmProvider;
    llmModel?: string;
    thinking?: boolean;
  },
  signal?: AbortSignal,
): Promise<AssistResult> {
  const { template, values, history, message, focusField, llmProvider, llmModel, thinking } = args;
  const body = {
    template_title: template.title,
    fields: template.fields.map((f) => ({
      id: f.id,
      label: f.label,
      kind: f.kind,
      group: template.groups.find((g) => g.id === f.group)?.label,
      hint: f.hint,
      required: !!f.required,
    })),
    values,
    // Tin lỗi không gửi lại cho model
    history: history.filter((m) => !m.error).map((m) => ({ role: m.role, content: m.content })),
    message,
    focus_field: focusField ?? null,
    llm_provider: llmProvider ?? null,
    llm_model: llmModel ?? null,
    thinking: !!thinking,
    custom_mode: !!template.isCustomBlank,
  };

  let res: Response;
  try {
    res = await fetch(`${RAG_BACKEND_URL}/api/drafting/assist`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal,
    });
  } catch (e) {
    if (e instanceof DOMException && e.name === 'AbortError') throw e;
    throw new Error('Không kết nối được máy chủ trợ lý. Kiểm tra backend đã chạy chưa.', { cause: e });
  }

  if (!res.ok) {
    const detail = await res
      .json()
      .then((d: { detail?: unknown }) => (typeof d.detail === 'string' ? d.detail : null))
      .catch(() => null);
    throw new Error(detail ?? `Trợ lý gặp lỗi (${res.status}).`);
  }
  return (await res.json()) as AssistResult;
}

export async function askAssistantStream(
  args: {
    template: DraftTemplate;
    values: FieldValues;
    history: ChatMessage[];
    message: string;
    focusField?: string | null;
    llmProvider?: LlmProvider;
    llmModel?: string;
    thinking?: boolean;
  },
  callbacks?: { onThinking?: (thinking: string) => void },
  signal?: AbortSignal,
): Promise<AssistResult> {
  const { template, values, history, message, focusField, llmProvider, llmModel, thinking } = args;
  const body = {
    template_title: template.title,
    fields: template.fields.map((f) => ({
      id: f.id,
      label: f.label,
      kind: f.kind,
      group: template.groups.find((g) => g.id === f.group)?.label,
      hint: f.hint,
      required: !!f.required,
    })),
    values,
    history: history.filter((m) => !m.error).map((m) => ({ role: m.role, content: m.content })),
    message,
    focus_field: focusField ?? null,
    llm_provider: llmProvider ?? null,
    llm_model: llmModel ?? null,
    thinking: !!thinking,
    custom_mode: !!template.isCustomBlank,
  };

  let res: Response;
  try {
    res = await fetch(`${RAG_BACKEND_URL}/api/drafting/assist/stream`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal,
    });
  } catch (e) {
    if (e instanceof DOMException && e.name === 'AbortError') throw e;
    throw new Error('Không kết nối được máy chủ trợ lý. Kiểm tra backend đã chạy chưa.', { cause: e });
  }

  if (res.status === 404) {
    return askAssistant(args, signal);
  }

  if (!res.ok || !res.body) {
    const detail = await res
      .json()
      .then((d: { detail?: unknown }) => (typeof d.detail === 'string' ? d.detail : null))
      .catch(() => null);
    throw new Error(detail ?? `Trợ lý gặp lỗi (${res.status}).`);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let thinkingAccum = '';
  let finalResult: AssistResult | null = null;

  const processEvent = (rawEvent: string) => {
    const dataLines = rawEvent
      .split('\n')
      .filter((l) => l.startsWith('data:'))
      .map((l) => l.slice(5).trim());
    if (!dataLines.length) return;
    let ev: { type?: string; delta?: string; data?: AssistResult; detail?: string };
    try {
      ev = JSON.parse(dataLines.join('\n')) as typeof ev;
    } catch {
      return;
    }
    if (ev.type === 'thinking' && ev.delta) {
      thinkingAccum += ev.delta;
      callbacks?.onThinking?.(thinkingAccum);
    } else if (ev.type === 'result' && ev.data) {
      finalResult = ev.data;
    } else if (ev.type === 'error') {
      throw new Error(ev.detail ?? 'Trợ lý gặp lỗi.');
    }
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split('\n\n');
    buffer = parts.pop() ?? '';
    for (const part of parts) {
      processEvent(part);
    }
  }
  if (buffer.trim()) {
    processEvent(buffer);
  }

  if (!finalResult) {
    throw new Error('Trợ lý không trả về kết quả.');
  }
  return finalResult;
}
