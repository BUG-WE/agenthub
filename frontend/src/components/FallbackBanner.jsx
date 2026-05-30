import { AlertTriangle } from 'lucide-react'

export default function FallbackBanner({ content }) {
  return (
    <div className="mx-5 mb-2 rounded-lg border border-amber-200 bg-amber-50 px-3.5 py-2 text-[12px] text-amber-800">
      <div className="flex min-w-0 items-center gap-2">
        <AlertTriangle size={14} className="shrink-0" />
        <span className="min-w-0 truncate">{content}</span>
      </div>
    </div>
  )
}
