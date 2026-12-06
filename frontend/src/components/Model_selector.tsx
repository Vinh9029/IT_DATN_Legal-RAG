import React, { useEffect, useRef, useState } from 'react';
import { Check, ChevronDown, Cpu } from 'lucide-react';
import { cn } from '@/components/ui/button';
import { getLlmModelOption, type LlmModelOption } from '@/lib/llm-options';

interface ModelSelectorProps {
  options: LlmModelOption[];
  value: LlmModelOption['id'];
  onChange: (id: LlmModelOption['id']) => void;
  isDark?: boolean;
  compact?: boolean;
  fullWidth?: boolean;
  className?: string;
}

export const Model_selector: React.FC<ModelSelectorProps> = ({
  options,
  value,
  onChange,
  isDark = false,
  compact = false,
  fullWidth = false,
  className,
}) => {
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const selected = getLlmModelOption(value, options);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    window.addEventListener('mousedown', onPointerDown);
    window.addEventListener('keydown', onKeyDown);
    return () => {
      window.removeEventListener('mousedown', onPointerDown);
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [open]);

  return (
    <div
      ref={containerRef}
      className={cn('relative', fullWidth ? 'min-w-0 flex-1' : 'inline-block', className)}
    >
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label="Chọn mô hình AI"
        className={cn(
          'flex items-center justify-between gap-1.5 border text-left transition-all duration-200 cursor-pointer',
          fullWidth ? 'w-full' : 'w-auto',
          compact ? 'rounded-lg px-2 py-1 text-[11px]' : 'rounded-xl px-2.5 py-1 text-xs',
          open
            ? isDark
              ? 'border-[#2563EB] bg-[#2563EB]/15 text-white ring-2 ring-[#2563EB]/20'
              : 'border-[#2563EB] bg-blue-50/50 text-[#0F172A] ring-2 ring-[#2563EB]/15'
            : isDark
              ? 'border-slate-700 bg-slate-900 text-slate-200 hover:border-slate-600'
              : 'border-slate-200 bg-slate-50/90 text-slate-700 hover:border-slate-300 hover:bg-white',
        )}
      >
        <span className="flex min-w-0 items-center gap-1.5">
          <Cpu className={cn('shrink-0 text-[#2563EB]', compact ? 'size-3' : 'size-3.5')} />
          <span className="truncate font-semibold">{selected.shortLabel}</span>
        </span>
        <span className="flex shrink-0 items-center gap-1">
          {!compact && (
            <span
              className={cn(
                'hidden sm:inline rounded-md border px-1.5 py-0.5 text-[10px] font-medium',
                isDark
                  ? 'border-slate-700 bg-slate-800 text-slate-300'
                  : 'border-slate-200/80 bg-white text-slate-500',
              )}
            >
              {selected.engineTag}
            </span>
          )}
          <ChevronDown
            className={cn(
              'text-slate-400 transition-transform duration-200',
              compact ? 'size-3' : 'size-3.5',
              open && 'rotate-180 text-[#2563EB]',
            )}
          />
        </span>
      </button>

      {open && (
        <div
          role="listbox"
          aria-label="Danh sách mô hình AI"
          className={cn(
            'community-rise absolute bottom-full left-0 z-50 mb-1.5 overflow-hidden rounded-xl border p-1 shadow-xl',
            fullWidth ? 'right-0' : 'w-64 sm:w-72',
            isDark ? 'border-slate-700 bg-slate-900 text-white' : 'border-slate-200 bg-white text-[#0F172A]',
          )}
        >
          <div className="max-h-64 overflow-y-auto space-y-0.5">
            {options.map((opt) => {
              const active = opt.id === selected.id;
              return (
                <button
                  key={opt.id}
                  type="button"
                  role="option"
                  aria-selected={active}
                  onClick={() => {
                    onChange(opt.id);
                    setOpen(false);
                  }}
                  className={cn(
                    'flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs transition-colors duration-150 cursor-pointer',
                    active
                      ? isDark
                        ? 'bg-[#2563EB]/20 text-white'
                        : 'bg-[#2563EB]/10 text-[#0F172A]'
                      : isDark
                        ? 'text-slate-200 hover:bg-slate-800/80'
                        : 'text-slate-700 hover:bg-slate-100/80',
                  )}
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className={cn('truncate font-semibold', active && 'text-[#2563EB]')}>
                        {opt.shortLabel}
                      </span>
                      {opt.supportsNativeThinking && (
                        <span
                          className={cn(
                            'rounded px-1.5 py-0.5 text-[10px] font-medium',
                            isDark ? 'bg-violet-950/70 text-violet-300' : 'bg-violet-50 text-violet-700',
                          )}
                        >
                          Thinking
                        </span>
                      )}
                      {opt.supportsVision && (
                        <span
                          className={cn(
                            'rounded px-1.5 py-0.5 text-[10px] font-medium',
                            isDark ? 'bg-emerald-950/70 text-emerald-300' : 'bg-emerald-50 text-emerald-700',
                          )}
                        >
                          Vision
                        </span>
                      )}
                    </div>
                    <p className={cn('mt-0.5 truncate text-[11px]', isDark ? 'text-slate-400' : 'text-slate-400')}>
                      {opt.engineTag}
                      {opt.model ? ` · ${opt.model}` : ''}
                    </p>
                  </div>
                  {active && <Check className="size-3.5 shrink-0 text-[#2563EB]" />}
                </button>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
};
