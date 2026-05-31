import { useState } from 'react'
import { ChevronRight, Loader2 } from 'lucide-react'

export default function ReasoningPanel({ reasoning, streaming = false }) {
  const [open, setOpen] = useState(false)
  const text = (reasoning || '').trim()
  if (!text && !streaming) return null

  return (
    <div className="w-full border-b border-[#ececec] pb-2 text-[12px] leading-snug">
      <button
        type="button"
        onClick={() => setOpen(value => !value)}
        className="inline-flex items-center gap-1.5 text-slate-400 transition-colors hover:text-slate-600"
      >
        {streaming && !text && <Loader2 size={12} className="shrink-0 animate-spin" />}
        <span>{streaming ? '思考中' : '已处理'}</span>
        {text && (
          <ChevronRight
            size={13}
            className={`shrink-0 transition-transform ${open ? 'rotate-90' : ''}`}
          />
        )}
      </button>

      {open && text && (
        <div className="mt-2 whitespace-pre-wrap rounded-md bg-[#f4f4f5] px-3 py-2 font-mono text-[12px] leading-5 text-slate-500">
          {text}
        </div>
      )}
    </div>
  )
}
