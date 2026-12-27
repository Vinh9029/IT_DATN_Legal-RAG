import React from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { Status_badge } from '@/components/Status_badge';

export interface MarkdownResponseProps {
  content: string;
  /** 'default' cho trang Trợ lý đầy đủ; 'compact' cho Floating_chatbot & Assistant_panel */
  variant?: 'default' | 'compact';
  /** Tự động chuyển bold chứa trạng thái hiệu lực thành Status_badge */
  enableStatusBadge?: boolean;
}

/**
 * Bộ render Markdown đồng bộ UI/UX cho toàn bộ phản hồi AI/Chatbot:
 * - Bullet/số thứ tự dùng màu nhấn thương hiệu (#2563EB / dark:blue-400) & thụt lề chuẩn.
 * - Bold dùng xanh navy (#1E3A8A / dark:blue-300), Italic dùng xanh lam (#0284C7 / dark:sky-300).
 * - Hỗ trợ đầy đủ dark mode, blockquote, code block, bảng GFM và liên kết.
 */
export const Markdown_response: React.FC<MarkdownResponseProps> = ({
  content,
  variant = 'default',
  enableStatusBadge = false,
}) => {
  const isCompact = variant === 'compact';

  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm]}
      components={{
        p: ({ children }) => (
          <p className={isCompact ? 'mb-2 last:mb-0 leading-relaxed' : 'mb-3.5 last:mb-0 leading-relaxed'}>
            {children}
          </p>
        ),
        h1: ({ children }) => (
          <h1
            className={
              isCompact
                ? 'mt-3 mb-1.5 border-b border-slate-200 dark:border-slate-700/80 pb-1 text-sm font-bold text-[#0F172A] dark:text-white'
                : 'mt-6 mb-3 border-b border-slate-200 dark:border-slate-700/80 pb-2 text-2xl font-bold text-[#0F172A] dark:text-white'
            }
          >
            {children}
          </h1>
        ),
        h2: ({ children }) => (
          <h2
            className={
              isCompact
                ? 'mt-2.5 mb-1 text-sm font-bold text-[#0F172A] dark:text-slate-100'
                : 'mt-5 mb-2 text-xl font-bold text-[#0F172A] dark:text-slate-100'
            }
          >
            {children}
          </h2>
        ),
        h3: ({ children }) => (
          <h3
            className={
              isCompact
                ? 'mt-2 mb-1 text-xs font-bold text-[#2563EB] dark:text-blue-400'
                : 'mt-4 mb-2 text-lg font-bold text-[#2563EB] dark:text-blue-400'
            }
          >
            {children}
          </h3>
        ),
        h4: ({ children }) => (
          <h4
            className={
              isCompact
                ? 'mt-2 mb-1 text-xs font-semibold text-[#1E3A8A] dark:text-blue-300'
                : 'mt-3 mb-1 text-base font-semibold text-[#1E3A8A] dark:text-blue-300'
            }
          >
            {children}
          </h4>
        ),
        ul: ({ children }) => (
          <ul
            className={
              isCompact
                ? 'my-1.5 list-disc pl-4 space-y-1 marker:text-[#2563EB] dark:marker:text-blue-400 [&_ul]:mt-1 [&_ul]:mb-0.5 [&_ul]:list-[circle] [&_ul]:marker:text-[#0284C7] dark:[&_ul]:marker:text-sky-400'
                : 'mb-4 list-disc pl-5 space-y-2 marker:text-[#2563EB] dark:marker:text-blue-400 [&_ul]:mt-1.5 [&_ul]:mb-1 [&_ul]:list-[circle] [&_ul]:marker:text-[#0284C7] dark:[&_ul]:marker:text-sky-400'
            }
          >
            {children}
          </ul>
        ),
        ol: ({ children }) => (
          <ol
            className={
              isCompact
                ? 'my-1.5 list-decimal pl-4 space-y-1 marker:font-semibold marker:text-[#2563EB] dark:marker:text-blue-400 [&_ol]:mt-1 [&_ol]:mb-0.5'
                : 'mb-4 list-decimal pl-5 space-y-2 marker:font-semibold marker:text-[#2563EB] dark:marker:text-blue-400 [&_ol]:mt-1.5 [&_ol]:mb-1'
            }
          >
            {children}
          </ol>
        ),
        li: ({ children }) => (
          <li className="leading-relaxed [&>p]:mb-1 [&>p:last-child]:mb-0">{children}</li>
        ),
        strong: ({ children }) => {
          if (enableStatusBadge) {
            const text = String(children);
            if (
              text.includes('Status Badge:') ||
              text.includes('Còn hiệu lực') ||
              text.includes('Hết hiệu lực') ||
              text.includes('Sửa đổi')
            ) {
              return <Status_badge status={text} />;
            }
          }
          return (
            <strong className="font-semibold text-[#1E3A8A] dark:text-blue-300">
              {children}
            </strong>
          );
        },
        em: ({ children }) => (
          <em className="italic text-[#0284C7] dark:text-sky-300">{children}</em>
        ),
        blockquote: ({ children }) => (
          <blockquote
            className={
              isCompact
                ? 'my-2 border-l-[3px] border-[#2563EB] dark:border-blue-400 bg-[#2563EB]/8 dark:bg-blue-500/10 px-3 py-2 rounded-r-lg italic text-slate-700 dark:text-slate-200 [&>p:last-child]:mb-0'
                : 'my-4 border-l-4 border-[#2563EB] dark:border-blue-400 bg-[#2563EB]/8 dark:bg-blue-500/10 px-4 py-3 rounded-r-lg italic text-slate-700 dark:text-slate-200 [&>p:last-child]:mb-0'
            }
          >
            {children}
          </blockquote>
        ),
        a: ({ href, children }) => (
          <a
            href={href}
            target="_blank"
            rel="noopener noreferrer"
            className="font-medium text-[#2563EB] dark:text-blue-400 underline decoration-[#2563EB]/40 dark:decoration-blue-400/40 underline-offset-2 transition-colors hover:text-[#1D4ED8] dark:hover:text-blue-300"
          >
            {children}
          </a>
        ),
        pre: ({ children }) => (
          <pre
            className={
              isCompact
                ? 'my-2 overflow-x-auto rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900/80 p-2.5 font-mono text-[11px] leading-relaxed text-slate-800 dark:text-slate-200 [&>code]:border-0 [&>code]:bg-transparent [&>code]:p-0 [&>code]:text-inherit [&>code]:font-normal'
                : 'my-3.5 overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900/80 p-3.5 font-mono text-xs leading-relaxed text-slate-800 dark:text-slate-200 [&>code]:border-0 [&>code]:bg-transparent [&>code]:p-0 [&>code]:text-inherit [&>code]:font-normal'
            }
          >
            {children}
          </pre>
        ),
        code: ({ children }) => (
          <code
            className={
              isCompact
                ? 'rounded bg-slate-100 dark:bg-slate-800 px-1 py-0.5 font-mono text-[11px] text-[#2563EB] dark:text-blue-300 font-medium border border-slate-200/80 dark:border-slate-700'
                : 'rounded bg-slate-100 dark:bg-slate-800 px-1.5 py-0.5 font-mono text-xs text-[#2563EB] dark:text-blue-300 font-medium border border-slate-200/80 dark:border-slate-700'
            }
          >
            {children}
          </code>
        ),
        hr: () => <hr className="my-3.5 border-t border-slate-200 dark:border-slate-700/80" />,
        table: ({ children }) => (
          <div className="my-3 overflow-x-auto rounded-lg border border-slate-200 dark:border-slate-700">
            <table className="w-full border-collapse text-left text-xs">{children}</table>
          </div>
        ),
        thead: ({ children }) => (
          <thead className="bg-slate-50 dark:bg-slate-800/70 text-[#0F172A] dark:text-slate-100">
            {children}
          </thead>
        ),
        th: ({ children }) => (
          <th className="border-b border-slate-200 dark:border-slate-700 px-3 py-2 font-semibold">
            {children}
          </th>
        ),
        td: ({ children }) => (
          <td className="border-b border-slate-100 dark:border-slate-800 px-3 py-2 align-top">
            {children}
          </td>
        ),
      }}
    >
      {content}
    </ReactMarkdown>
  );
};
