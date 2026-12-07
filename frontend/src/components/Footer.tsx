import React from 'react';
import { ExternalLink } from 'lucide-react';

export const Footer: React.FC = () => (
  <footer className="border-t border-slate-200 bg-white">
    <div className="mx-auto flex max-w-7xl flex-col gap-8 px-5 py-10 md:flex-row md:items-end md:justify-between md:px-10">
      <div>
        <p className="font-display text-2xl uppercase text-[#0F172A]">LƯU HÀNH</p>
        <p className="mt-2 text-base text-slate-500">
          Pháp luật Việt Nam được trình bày để dễ tiếp cận &amp; áp dụng.
        </p>
        <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-sm text-slate-600">
          <span className="text-xs font-semibold uppercase tracking-wide text-slate-400">
            Thực hiện:
          </span>
          <a
            href="https://github.com/dquocvinh"
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1.5 font-medium text-[#0F172A] transition-colors hover:text-[#2563EB]"
          >
            <ExternalLink className="size-3.5 text-slate-400" />
            <span>Dương Quốc Vinh</span>
          </a>
          <span className="text-slate-300">·</span>
          <a
            href="https://github.com/VuThanh2"
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1.5 font-medium text-[#0F172A] transition-colors hover:text-[#2563EB]"
          >
            <ExternalLink className="size-3.5 text-slate-400" />
            <span>Châu Thanh Vũ</span>
          </a>
        </div>
      </div>

      <div className="flex flex-col gap-2 text-sm text-slate-500 md:text-right">
        <span>© 2026 LƯU HÀNH Legal RAG · Nội dung mang tính chất tham khảo</span>
        <span className="text-xs text-slate-400">Tích hợp Supabase Engine &amp; AI RAG System</span>
      </div>
    </div>
  </footer>
);
