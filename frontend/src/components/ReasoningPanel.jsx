import { useState } from 'react'
import { Brain, ChevronRight, Loader2 } from 'lucide-react'

/**
 * Inline reasoning indicator — modelled on Claude desktop / ChatGPT o1.
 *
 * Visual design rules:
 *   - No bubble shell. The row is a single line of muted metadata, not a
 *     message — that's how we make it visually distinct from the answer
 *     bubble below it.
 *   - Collapsed: a brain icon + "已思考" / "思考中…" label + chevron, all in
 *     slate-400. Hover lifts to slate-600. Same typographic weight as the
 *     sender name above it.
 *   - Expanded: a thin vertical accent rail on the left, mono-spaced gray
 *     text, scrollable max-height.
 *
 * Why this matches the spec'd UX: the user said it should "严格对齐正常的
 * LLM 思考展示" — Claude/o1 both render thinking as **annotation** of the
 * message, not as a sibling message. This component dropped into the bubble
 * column reads as a footnote-style heading, not a competing card.
 */
export default function ReasoningPanel({ reasoning, streaming = false }) {
  const [open, setOpen] = useState(false)
  const text = (reasoning || '').trim()
  if (!text && !streaming) return null

  return (
    <div className="text-[11px] leading-snug self-stretch">
      <button
        type="button"
        onClick={() => setOpen(o => !o)}
        className="inline-flex items-center gap-1.5 text-slate-400 hover:text-slate-600 transition-colors group"
      >
        {streaming && !text
          ? <Loader2 size={11} className="shrink-0 animate-spin" />
          : <Brain size={11} className="shrink-0 opacity-70" />
        }
        <span className="font-medium">
          {streaming ? '思考中…' : '已思考'}
        </span>
        {text && (
          <ChevronRight
            size={11}
            className={`shrink-0 opacity-70 transition-transform ${open ? 'rotate-90' : ''}`}
          />
        )}
      </button>

      {open && text && (
        <div className="mt-1.5 pl-3 border-l-2 border-slate-200 text-slate-400 font-mono whitespace-pre-wrap leading-relaxed max-h-[320px] overflow-auto">
          {text}
        </div>
      )}
    </div>
  )
}
