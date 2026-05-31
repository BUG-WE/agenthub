import { CheckCircle2, ChevronDown, ChevronRight, CircleDot, ClipboardList, Loader2, XCircle } from 'lucide-react'
import { useMemo, useState } from 'react'

const STATUS_STYLES = {
  ok: {
    label: '完成',
    icon: CheckCircle2,
    className: 'bg-emerald-50 text-emerald-700 border-emerald-100',
  },
  failed: {
    label: '失败',
    icon: XCircle,
    className: 'bg-red-50 text-red-700 border-red-100',
  },
  blocked: {
    label: '受阻',
    icon: CircleDot,
    className: 'bg-amber-50 text-amber-700 border-amber-100',
  },
  running: {
    label: '执行中',
    icon: Loader2,
    className: 'bg-slate-50 text-slate-700 border-slate-200',
  },
  pending: {
    label: '待执行',
    icon: CircleDot,
    className: 'bg-slate-50 text-slate-500 border-slate-200',
  },
}

function parsePlan(content) {
  if (!content) return null
  try {
    return JSON.parse(content)
  } catch {
    return null
  }
}

function taskStatus(task) {
  return task.status || task.result?.status || 'pending'
}

function StatusBadge({ status }) {
  const config = STATUS_STYLES[status] || STATUS_STYLES.pending
  const Icon = config.icon
  return (
    <span className={`inline-flex h-6 shrink-0 items-center gap-1 rounded-md border px-2 text-[11px] font-medium ${config.className}`}>
      <Icon size={12} className={status === 'running' ? 'animate-spin opacity-70' : ''} />
      {config.label}
    </span>
  )
}

function SingleTaskPlanRow({ plan }) {
  const [open, setOpen] = useState(false)
  const task = plan.tasks[0] || {}
  const status = taskStatus(task)

  return (
    <div className="w-fit max-w-[680px] rounded-md border border-[#ececec] bg-white/80 px-3 py-1.5 text-[12px] leading-5 text-slate-500 shadow-sm">
      <button
        type="button"
        onClick={() => setOpen(value => !value)}
        className="flex max-w-full items-center gap-2 text-left"
      >
        <span className="font-mono text-[13px] text-slate-400">⌁</span>
        <span className="font-medium text-slate-700">PM</span>
        <span className="text-slate-400">→</span>
        <span className="max-w-[140px] truncate rounded-md border border-[#e5e7eb] bg-white px-1.5 py-0.5 text-[11px] font-medium text-slate-600">
          {task.assignee || 'Agent'}
        </span>
        <span className="shrink-0 text-slate-500">直接处理</span>
        <StatusBadge status={status} />
        <ChevronRight size={13} className={`shrink-0 text-slate-400 transition-transform ${open ? 'rotate-90' : ''}`} />
      </button>
      {open && (
        <div className="mt-1.5 border-t border-[#f0f0f0] pt-1.5 text-[12px] text-slate-500">
          <div className="flex min-w-0 gap-2">
            <span className="font-mono text-[11px] font-semibold text-slate-400">{task.id || 't1'}</span>
            <span className="min-w-0 truncate text-slate-600">{task.title || plan.goal}</span>
          </div>
          {task.done_when && <div className="mt-0.5 pl-6 text-slate-400">{task.done_when}</div>}
        </div>
      )}
    </div>
  )
}

export default function TaskPlanPanel({ content }) {
  const [open, setOpen] = useState(false)
  const plan = useMemo(() => parsePlan(content), [content])

  if (!plan || !Array.isArray(plan.tasks)) {
    return (
      <div className="w-full max-w-[680px] rounded-lg border border-[#dee0e3] bg-white px-4 py-3 text-[13px] text-slate-500 shadow-sm">
        {content}
      </div>
    )
  }

  if (plan.strategy === 'single' && plan.tasks.length === 1) {
    return <SingleTaskPlanRow plan={plan} />
  }

  return (
    <div className="w-full max-w-[720px] overflow-hidden rounded-lg border border-[#ececec] bg-white shadow-sm">
      <button
        type="button"
        onClick={() => setOpen(value => !value)}
        className={`flex w-full items-center justify-between gap-3 px-3.5 py-2.5 text-left hover:bg-[#fafbfc] ${open ? 'border-b border-[#eef0f3]' : ''}`}
      >
        <span className="flex min-w-0 items-center gap-2">
          <ClipboardList size={15} className="shrink-0 text-slate-500" />
          <span className="shrink-0 text-[13px] font-semibold text-slate-700">派工单</span>
          <span className="min-w-0 truncate text-[12px] text-slate-400">{plan.goal}</span>
        </span>
        <span className="flex shrink-0 items-center gap-2">
          <span className="rounded-md border border-[#e5e7eb] bg-white px-2 py-0.5 text-[11px] font-medium text-slate-500">{plan.strategy}</span>
          <ChevronDown size={14} className={`text-slate-400 transition-transform ${open ? 'rotate-180' : ''}`} />
        </span>
      </button>

      {open && (
        <div className="divide-y divide-[#eef0f3]">
          {plan.tasks.map(task => {
            const status = taskStatus(task)
            return (
              <div key={task.id} className="grid grid-cols-[50px_minmax(0,1fr)_auto] gap-3 px-3.5 py-2.5">
                <div className="font-mono text-[12px] font-semibold text-slate-400">{task.id}</div>
                <div className="min-w-0 space-y-1">
                  <div className="flex min-w-0 flex-wrap items-center gap-2">
                    <span className="min-w-0 truncate text-[13px] font-semibold text-slate-700">{task.title}</span>
                    <span className="shrink-0 rounded-md border border-[#e5e7eb] bg-white px-2 py-0.5 text-[11px] font-medium text-slate-500">{task.assignee}</span>
                  </div>
                  <div className="text-[12px] leading-5 text-slate-500">{task.done_when}</div>
                  {Array.isArray(task.depends_on) && task.depends_on.length > 0 && (
                    <div className="font-mono text-[11px] text-slate-400">depends_on: {task.depends_on.join(', ')}</div>
                  )}
                </div>
                <StatusBadge status={status} />
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}
