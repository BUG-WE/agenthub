import {
  Ban,
  CheckCircle2,
  ChevronDown,
  Circle,
  ClipboardList,
  GitBranch,
  Github,
  Laptop,
  Loader2,
  Settings2,
  UploadCloud,
  XCircle,
} from 'lucide-react'

function parsePlan(content) {
  if (!content) return null
  try {
    return JSON.parse(content)
  } catch {
    return null
  }
}

function taskStatus(task) {
  return task?.status || task?.result?.status || 'pending'
}

const STATUS = {
  pending: {
    label: '待执行',
    Icon: Circle,
    className: 'text-slate-400',
  },
  running: {
    label: '执行中',
    Icon: Loader2,
    className: 'text-slate-600',
    spin: true,
  },
  ok: {
    label: '完成',
    Icon: CheckCircle2,
    className: 'text-slate-500',
  },
  failed: {
    label: '失败',
    Icon: XCircle,
    className: 'text-red-500',
  },
  blocked: {
    label: '受阻',
    Icon: Ban,
    className: 'text-amber-500',
  },
}

function ProgressRow({ task }) {
  const status = taskStatus(task)
  const config = STATUS[status] || STATUS.pending
  const Icon = config.Icon

  return (
    <div className="flex items-start gap-2.5 py-1.5">
      <Icon
        size={15}
        className={`mt-0.5 shrink-0 ${config.className} ${config.spin ? 'animate-spin' : ''}`}
      />
      <div className="min-w-0 flex-1">
        <div className="line-clamp-2 text-[12px] leading-5 text-slate-600">{task.title}</div>
        <div className="mt-0.5 flex min-w-0 items-center gap-1.5 text-[11px] text-slate-400">
          <span className="truncate">{task.assignee || 'Agent'}</span>
          <span>·</span>
          <span className="shrink-0">{config.label}</span>
        </div>
      </div>
    </div>
  )
}

function EmptyProgress() {
  return (
    <div className="py-2 text-[12px] leading-5 text-slate-400">
      暂无调度计划。发送群聊任务后，这里会显示 PM 拆解、执行进度和任务状态。
    </div>
  )
}

function EnvRow({ icon: Icon, label, value, muted = false, chevron = false }) {
  return (
    <div className={`flex items-center gap-2 py-1.5 text-[12px] ${muted ? 'text-slate-400' : 'text-slate-600'}`}>
      <Icon size={14} className="shrink-0 text-slate-500" />
      <span className="min-w-0 flex-1 truncate">{label}</span>
      {value && <span className="shrink-0 text-slate-400">{value}</span>}
      {chevron && <ChevronDown size={12} className="shrink-0 text-slate-400" />}
    </div>
  )
}

function EnvironmentPlaceholder() {
  return (
    <>
      <div className="mt-4 border-t border-[#ececec] pt-3">
        <div className="mb-2 flex items-center justify-between gap-2">
          <h3 className="text-[12px] font-medium text-slate-400">环境信息</h3>
          <Settings2 size={14} className="text-slate-400" />
        </div>
        <EnvRow icon={ClipboardList} label="变更" value="占位" />
        <EnvRow icon={Laptop} label="本地" value="占位" chevron />
        <EnvRow icon={GitBranch} label="codex/pm" value="占位" chevron />
        <EnvRow icon={UploadCloud} label="提交或推送" value="占位" />
        <EnvRow icon={Github} label="GitHub CLI 不可用" muted />
      </div>

      <div className="mt-4 border-t border-[#ececec] pt-3">
        <h3 className="mb-2 text-[12px] font-medium text-slate-400">来源</h3>
        <div className="text-[12px] text-slate-400">暂无来源</div>
      </div>
    </>
  )
}

export default function SchedulerSidebar({ planMessage }) {
  const plan = parsePlan(planMessage?.content)
  const tasks = Array.isArray(plan?.tasks) ? plan.tasks : []

  return (
    <aside className="hidden w-[330px] shrink-0 border-l border-[#ececec] bg-[#fafbfc] px-4 py-5 xl:block">
      <div className="sticky top-5 rounded-2xl border border-[#ececec] bg-white px-4 py-4 shadow-sm">
        <section>
          <div className="mb-2 flex items-center justify-between gap-2">
            <h3 className="text-[12px] font-medium text-slate-400">进度</h3>
            {plan?.strategy && (
              <span className="rounded-md border border-[#ececec] px-1.5 py-0.5 text-[10px] font-medium text-slate-400">
                {plan.strategy}
              </span>
            )}
          </div>
          {tasks.length > 0 ? (
            <div className="space-y-0.5">
              {tasks.map(task => (
                <ProgressRow key={task.id} task={task} />
              ))}
            </div>
          ) : (
            <EmptyProgress />
          )}
        </section>

        <EnvironmentPlaceholder />
      </div>
    </aside>
  )
}
