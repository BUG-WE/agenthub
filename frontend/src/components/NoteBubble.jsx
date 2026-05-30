import { Info } from 'lucide-react'
import MarkdownMessage from './MarkdownMessage'

export default function NoteBubble({ content }) {
  return (
    <div className="flex max-w-[680px] items-start gap-2 rounded-lg border border-[#dee0e3] bg-slate-50 px-3.5 py-2.5 text-[13px] leading-relaxed text-slate-600">
      <Info size={14} className="mt-0.5 shrink-0 text-slate-400" />
      <div className="min-w-0">
        <MarkdownMessage content={content} />
      </div>
    </div>
  )
}
