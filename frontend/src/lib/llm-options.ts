export type LlmProvider = 'lmstudio' | 'ollama' | 'gemini';

export type LlmModelId =
  // | 'qwen25-lmstudio'
  // | 'qwen3-ollama'
  // | 'qwen3-8b-ollama'
  | 'qwen35-ollama'
  | 'qwen35-legal-ollama'
  | 'vn-legal-qwen35-ollama'
  | 'gemini-3.8-flash'
  | 'gemini-3.8-pro';

export interface LlmModelOption {
  id: LlmModelId;
  label: string;
  shortLabel: string;
  provider: LlmProvider;
  model?: string;
  engineTag: string;
  supportsNativeThinking: boolean;
  supportsVision?: boolean;
}

export const LLM_MODEL_OPTIONS: LlmModelOption[] = [
  // {
  //   id: 'qwen25-lmstudio',
  //   label: 'Qwen 2.5B Instruct (LM Studio)',
  //   shortLabel: 'Qwen 2.5B · LM Studio',
  //   provider: 'lmstudio',
  //   engineTag: 'LM Studio',
  //   supportsNativeThinking: false,
  // },
  // {
  //   id: 'qwen3-ollama',
  //   label: 'Qwen3 4B (Ollama Local)',
  //   shortLabel: 'Qwen3 4B · Ollama',
  //   provider: 'ollama',
  //   model: 'qwen3:4b',
  //   engineTag: 'Ollama',
  //   supportsNativeThinking: true,
  // },
  // {
  //   id: 'qwen3-8b-ollama',
  //   label: 'Qwen3 8B (Ollama Local)',
  //   shortLabel: 'Qwen3 8B · Ollama',
  //   provider: 'ollama',
  //   model: 'qwen3:8b',
  //   engineTag: 'Ollama',
  //   supportsNativeThinking: true,
  // },
  {
    id: 'gemini-3.8-flash',
    label: 'Gemini 3.8 Flash (Google AI)',
    shortLabel: 'Gemini 3.8 Flash',
    provider: 'gemini',
    model: 'gemini-3.8-flash',
    engineTag: 'Google Gemini',
    supportsNativeThinking: false,
  },
  {
    id: 'qwen35-ollama',
    label: 'Qwen3.5 4B (Ollama Vision)',
    shortLabel: 'Qwen3.5 4B · Vision',
    provider: 'ollama',
    model: 'qwen3.5:4b',
    engineTag: 'Ollama',
    supportsNativeThinking: true,
    supportsVision: true,
  },
  {
    id: 'qwen35-legal-ollama',
    label: 'Qwen3.5 4B Legal Fine-tuned (Ollama Vision)',
    shortLabel: 'Qwen3.5 4B Legal · FT',
    provider: 'ollama',
    model: 'vn-legal-qwen',
    engineTag: 'Ollama',
    // Fine-tune với thinking tắt (HF: ThanhVu101/Vietnamese-Legal-Qwen3.5-4B-GGUF)
    supportsNativeThinking: false,
    supportsVision: true,
  },
];

// const qwen38bOption = LLM_MODEL_OPTIONS.find((m) => m.id === 'qwen3-8b-ollama')!;
const qwen35Option = LLM_MODEL_OPTIONS.find((m) => m.id === 'qwen35-ollama')!;

export const GEMINI_DRAFTING_MODELS: LlmModelOption[] = [
  {
    id: 'gemini-3.8-flash',
    label: 'Gemini 3.8 Flash (Google AI)',
    shortLabel: 'Gemini 3.8 Flash',
    provider: 'gemini',
    model: 'gemini-3.8-flash',
    engineTag: 'Google Gemini',
    supportsNativeThinking: false,
  },
  {
    id: 'gemini-3.8-pro',
    label: 'Gemini 3.8 Pro (Google AI)',
    shortLabel: 'Gemini 3.8 Pro',
    provider: 'gemini',
    model: 'gemini-3.8-pro',
    engineTag: 'Google Gemini',
    supportsNativeThinking: false,
  },
  qwen35Option,
  // qwen38bOption,
];

export const DEFAULT_LLM_MODEL_ID: LlmModelOption['id'] = 'qwen35-ollama';
export const DEFAULT_GEMINI_DRAFTING_MODEL_ID: LlmModelOption['id'] = 'gemini-3.8-flash';

export function getLlmModelOption(
  id?: string | null,
  pool: LlmModelOption[] = LLM_MODEL_OPTIONS,
): LlmModelOption {
  return pool.find((m) => m.id === id) ?? pool[0];
}

export interface SlashCommandDef {
  command: string;
  title: string;
  description: string;
  example: string;
  badge: string;
  kind: 'portal' | 'search' | 'fetch' | 'tools' | 'rag';
}

export const SLASH_COMMANDS: SlashCommandDef[] = [
  {
    command: '/vbpl',
    title: 'Cổng VBPL Quốc gia (vbpl.vn)',
    description: 'Tìm kiếm & trích xuất văn bản quy phạm pháp luật từ Cổng thông tin Quốc gia.',
    example: '/vbpl Luật Đất đai 2024',
    badge: 'vbpl.vn',
    kind: 'portal',
  },
  {
    command: '/thuvien',
    title: 'Thư viện Pháp luật',
    description: 'Tra cứu văn bản, tình trạng hiệu lực và hướng dẫn trên thuvienphapluat.vn.',
    example: '/thuvien Nghị định 168/2024 xử phạt giao thông',
    badge: 'thuvienphapluat.vn',
    kind: 'portal',
  },
  {
    command: '/luatvn',
    title: 'LuatVietnam',
    description: 'Tìm văn bản mới ban hành, nghị định và thông tư trên luatvietnam.vn.',
    example: '/luatvn mức lương tối thiểu vùng 2026',
    badge: 'luatvietnam.vn',
    kind: 'portal',
  },
  {
    command: '/congbao',
    title: 'Công báo Chính phủ',
    description: 'Tra cứu văn bản pháp luật đăng Công báo Chính phủ (congbao.chinhphu.vn).',
    example: '/congbao Nghị định hướng dẫn Luật Bảo hiểm xã hội',
    badge: 'congbao.chinhphu.vn',
    kind: 'portal',
  },
  {
    command: '/websearch',
    title: 'Tìm kiếm Web Pháp lý',
    description: 'Tìm kiếm thông tin pháp luật, án lệ và văn bản mới nhất trên Internet.',
    example: '/websearch quy định mới về thuế TNCN',
    badge: 'Web Search',
    kind: 'search',
  },
  {
    command: '/fetch',
    title: 'Đọc trang văn bản từ URL',
    description: 'Tải và tóm tắt nội dung trực tiếp từ một đường dẫn văn bản pháp luật.',
    example: '/fetch https://vbpl.vn/...',
    badge: 'URL Reader',
    kind: 'fetch',
  },
  {
    command: '/tools',
    title: 'AI Tự gọi hàm tra cứu (Function Calling)',
    description: 'Để model tự chọn hàm tra cứu cổng VBPL, Web Search hoặc đọc trang phù hợp.',
    example: '/tools kiểm tra hiệu lực Luật Nhà ở 2023',
    badge: 'Auto Tools',
    kind: 'tools',
  },
  {
    command: '/rag',
    title: 'Chỉ tra cứu RAG nội bộ',
    description: 'Chỉ truy vấn Hybrid RAG + Neo4j Graph nội bộ, không gọi công cụ web.',
    example: '/rag Điều 328 Bộ luật Dân sự 2015',
    badge: 'Local RAG',
    kind: 'rag',
  },
];
