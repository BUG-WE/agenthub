import { CheckCircle2, Loader2, Circle, Code2, Maximize2, ExternalLink } from 'lucide-react'

/* ── Task status card: tree-prefix pipeline ────────────────────────────────── */
function TaskStatusCard({ steps }) {
  if (!steps || steps.length === 0) return null
  return (
    <div className="bg-white border border-[#dee0e3] rounded-xl p-4 space-y-2 min-w-[280px] shadow-sm">
      <div className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider mb-3">任务流水线</div>
      {steps.map((step, i) => {
        const isLast = i === steps.length - 1
        return (
          <div key={i} className="flex items-start gap-2.5">
            {/* Tree prefix */}
            <div className="flex flex-col items-center shrink-0 pt-0.5">
              {step.status === 'success' && <CheckCircle2 size={14} className="text-emerald-500" />}
              {step.status === 'processing' && <Loader2 size={14} className="text-amber-500 animate-spin" />}
              {step.status === 'pending' && <Circle size={14} className="text-slate-300" />}
              {!isLast && <div className="w-px h-5 bg-[#dee0e3] mt-0.5" />}
            </div>
            {/* Step label */}
            <span className={`text-[13px] leading-5 ${
              step.status === 'processing' ? 'text-amber-700 font-medium' :
              step.status === 'success' ? 'text-slate-600' :
              'text-slate-400'
            }`}>
              {step.name}
            </span>
          </div>
        )
      })}
    </div>
  )
}

/* ── Code artifact card: light gray with "查看源码" button ─────────────────── */
function ArtifactCard({ artifact, onOpen }) {
  const lines = (artifact.code || '').split('\n').slice(0, 8)
  return (
    <div className="bg-[#f8f9fb] border border-[#dee0e3] rounded-xl overflow-hidden shadow-sm min-w-[320px]">
      {/* Card header */}
      <div className="flex items-center justify-between px-4 py-2.5 border-b border-[#dee0e3] bg-white/60">
        <div className="flex items-center gap-2 min-w-0">
          <Code2 size={14} className="text-slate-500 shrink-0" />
          <span className="text-[12px] font-medium text-slate-600 truncate">{artifact.title}</span>
        </div>
        <span className="text-[10px] px-1.5 py-0.5 rounded-md bg-slate-100 text-slate-500 uppercase font-medium shrink-0 ml-2">
          {artifact.type}
        </span>
      </div>
      {/* Code preview */}
      <pre className="px-4 py-3 text-[12px] text-slate-500 font-mono leading-5 overflow-hidden max-h-[140px] select-none">
        {lines.map((line, i) => (
          <div key={i} className="flex">
            <span className="text-slate-300 w-7 text-right mr-3 shrink-0 select-none">{i + 1}</span>
            <span className="truncate">{line || ' '}</span>
          </div>
        ))}
        {(artifact.code || '').split('\n').length > 8 && (
          <span className="text-slate-400">...</span>
        )}
      </pre>
      {/* Action bar */}
      <div className="px-4 py-2.5 border-t border-[#dee0e3] bg-white/40 flex items-center gap-3">
        <button
          onClick={onOpen}
          className="flex items-center gap-1.5 text-[12px] text-[#3370ff] hover:text-[#2860e1] font-medium transition-colors"
        >
          <Maximize2 size={12} />
          查看源码
        </button>
        <span className="text-[11px] text-slate-400">{artifact.filename || ''}</span>
      </div>
    </div>
  )
}

/* ── Deployment card: green breathing dot + "实时预览" button ──────────────── */
function DeploymentCard({ deployment, onOpen }) {
  return (
    <div className="bg-white border border-emerald-200 rounded-xl p-4 shadow-sm min-w-[280px]">
      <div className="flex items-center gap-2 mb-3">
        <span className="relative flex h-2.5 w-2.5">
          <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75" />
          <span className="relative inline-flex rounded-full h-2.5 w-2.5 bg-emerald-500" />
        </span>
        <span className="text-[11px] font-semibold text-emerald-700 uppercase tracking-wider">已部署上线</span>
      </div>
      <div className="text-[13px] text-slate-500 mb-3 font-mono truncate bg-slate-50 rounded-lg px-3 py-1.5 border border-[#dee0e3]">
        {deployment.url}
      </div>
      <button
        onClick={onOpen}
        className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-50 text-emerald-700 text-[12px] font-medium hover:bg-emerald-100 transition-colors"
      >
        <ExternalLink size={12} />
        实时预览
      </button>
    </div>
  )
}

/* ─── Main MessageBubble ──────────────────────────────────────────────────── */
export default function MessageBubble({ message, onOpenArtifact, onOpenPreview }) {
  const { sender, avatar, content, isUser, taskStatus, artifact, deployment } = message

  return (
    <div className={`flex gap-2.5 px-5 py-1.5 ${isUser ? 'flex-row-reverse' : ''}`}>
      {/* Avatar — square rounded-lg, fine border */}
      <div className={`w-7 h-7 rounded-lg flex items-center justify-center text-[15px] shrink-0 mt-0.5 ${
        isUser
          ? 'bg-[#3370ff] text-white shadow-sm'
          : 'bg-white border border-[#dee0e3] shadow-sm'
      }`}>
        <span className="leading-none">{avatar}</span>
      </div>

      {/* Content area */}
      <div className={`max-w-[72%] space-y-2 ${isUser ? 'items-end' : 'items-start'}`}>
        {/* Sender label */}
        {!isUser && (
          <div className="text-[11px] font-medium text-slate-500 ml-1">{sender}</div>
        )}

        {/* Text bubble — asymmetric corners */}
        {content && (
          <div className={`px-3.5 py-2.5 text-[13px] leading-relaxed whitespace-pre-wrap ${
            isUser
              ? 'bg-[#3370ff] text-white rounded-xl rounded-tr-md'
              : 'bg-white text-slate-700 border border-[#dee0e3] rounded-xl rounded-tl-md shadow-sm'
          }`}>
            {content}
          </div>
        )}

        {/* Rich media cards */}
        {taskStatus && <TaskStatusCard steps={taskStatus} />}
        {artifact && <ArtifactCard artifact={artifact} onOpen={() => onOpenArtifact(artifact)} />}
        {deployment && <DeploymentCard deployment={deployment} onOpen={() => onOpenPreview(deployment)} />}
      </div>
    </div>
  )
}
