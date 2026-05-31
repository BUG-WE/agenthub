import { Info } from 'lucide-react'
import MarkdownMessage from './MarkdownMessage'

export default function NoteBubble({ content }) {
  return (
    <div className="flex max-w-[680px] items-center gap-1.5 rounded-md px-2 py-1 text-[12px] leading-5 text-slate-500">
      <Info size={12} className="shrink-0 text-slate-400" />
      <div className="min-w-0">
        <MarkdownMessage content={content} />
      </div>
    </div>
  )
}
