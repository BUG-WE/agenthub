import {
  Activity,
  Archive,
  BarChart3,
  Bot,
  CheckCircle2,
  Clock3,
  Edit3,
  Hash,
  Loader2,
  MessageSquareText,
  MoreHorizontal,
  Pin,
  PinOff,
  PlayCircle,
  RefreshCcw,
  RotateCcw,
  Signal,
  Timer,
  Trash2,
  Zap,
} from 'lucide-react'
import { useEffect, useState } from 'react'
import AgentEditorModal from './AgentEditorModal'

function formatNumber(value) {
  return new Intl.NumberFormat('zh-CN').format(Number(value || 0))
}

function formatMinutes(minutes) {
  const value = Number(minutes || 0)
  if (value < 60) return `${value} 分钟`
  const hours = Math.floor(value / 60)
  const rest = value % 60
  return rest ? `${hours} 小时 ${rest} 分钟` : `${hours} 小时`
}

function formatRelativeTime(value) {
  if (!value) return '暂无记录'
  const time = new Date(value).getTime()
  if (Number.isNaN(time)) return '暂无记录'
  const diffMinutes = Math.max(0, Math.round((Date.now() - time) / 60000))
  if (diffMinutes < 1) return '刚刚'
  if (diffMinutes < 60) return `${diffMinutes} 分钟前`
  const hours = Math.round(diffMinutes / 60)
  if (hours < 24) return `${hours} 小时前`
  const days = Math.round(hours / 24)
  return `${days} 天前`
}

function getTaskStatus(task, localTask) {
  if (localTask?.task_status === 'processing') return 'processing'
  if (localTask?.task_status === 'failed') return 'failed'
  if ((localTask?.status || task.status) === 'archived') return 'archived'
  return 'active'
}

function TaskStatusDot({ status }) {
  const map = {
    processing: { label: '执行中', dot: 'bg-amber-400 animate-pulse' },
    failed: { label: '失败', dot: 'bg-red-500' },
    archived: { label: '已完成', dot: 'bg-emerald-500' },
    active: { label: '空闲', dot: 'bg-slate-300' },
  }
  const item = map[status] || map.active
  return (
    <span
      className={`mt-1 h-2 w-2 shrink-0 rounded-full ${item.dot}`}
      title={item.label}
      aria-label={item.label}
    />
  )
}

function TaskActionsMenu({ task, onRename, onArchive, onRestore, onTogglePin, onDelete, onClose }) {
  const isArchived = task.status === 'archived'

  return (
    <div className="absolute right-0 top-8 z-20 w-40 rounded-lg border border-[#dee0e3] bg-white py-1 shadow-xl">
      <button
        onClick={() => {
          onRename(task.id, task.title || task.name || '')
          onClose()
        }}
        className="flex w-full items-center gap-2 px-3 py-2 text-left text-[12px] text-slate-600 transition-colors hover:bg-slate-50"
      >
        <Edit3 size={13} />
        <span>重命名</span>
      </button>
      <button
        onClick={() => {
          onTogglePin(task.id)
          onClose()
        }}
        className="flex w-full items-center gap-2 px-3 py-2 text-left text-[12px] text-slate-600 transition-colors hover:bg-slate-50"
      >
        {task.pinned ? <PinOff size={13} /> : <Pin size={13} />}
        <span>{task.pinned ? '取消置顶' : '置顶'}</span>
      </button>
      <button
        onClick={() => {
          isArchived ? onRestore(task.id) : onArchive(task.id)
          onClose()
        }}
        className="flex w-full items-center gap-2 px-3 py-2 text-left text-[12px] text-slate-600 transition-colors hover:bg-slate-50"
      >
        {isArchived ? <RotateCcw size={13} /> : <Archive size={13} />}
        <span>{isArchived ? '恢复任务' : '归档任务'}</span>
      </button>
      <button
        onClick={() => {
          if (window.confirm(`确定删除「${task.title || task.name}」吗？该操作会同时删除消息记录。`)) {
            onDelete(task.id)
            onClose()
          }
        }}
        className="flex w-full items-center gap-2 px-3 py-2 text-left text-[12px] text-red-500 transition-colors hover:bg-red-50"
      >
        <Trash2 size={13} />
        <span>删除</span>
      </button>
    </div>
  )
}

function ManagedTaskCard({
  task,
  variant = 'default',
  children,
  onSelectSession,
  onRename,
  onArchive,
  onRestore,
  onTogglePin,
  onDelete,
}) {
  const [showActions, setShowActions] = useState(false)
  const className = variant === 'running'
    ? 'border-amber-100 bg-amber-50/60 hover:border-amber-200 hover:bg-amber-50'
    : 'border-[#dee0e3] bg-white hover:border-[#3370ff] hover:bg-[#fbfdff]'

  return (
    <div
      role="button"
      tabIndex={0}
      onClick={() => onSelectSession(task.id)}
      onKeyDown={(event) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault()
          onSelectSession(task.id)
        }
      }}
      className={`group relative w-full border px-4 py-3 text-left transition-colors ${className}`}
    >
      {children}
      <div className="absolute right-2 top-2">
        <button
          type="button"
          onClick={(event) => {
            event.stopPropagation()
            setShowActions(prev => !prev)
          }}
          className={`rounded-md p-1 text-slate-400 opacity-0 transition-all hover:bg-white hover:text-[#3370ff] group-hover:opacity-100 ${
            showActions ? 'bg-white text-[#3370ff] opacity-100' : ''
          }`}
          title="任务操作"
        >
          <MoreHorizontal size={14} />
        </button>
        {showActions && (
          <div onClick={event => event.stopPropagation()}>
            <TaskActionsMenu
              task={task}
              onRename={onRename}
              onArchive={onArchive}
              onRestore={onRestore}
              onTogglePin={onTogglePin}
              onDelete={onDelete}
              onClose={() => setShowActions(false)}
            />
          </div>
        )}
      </div>
    </div>
  )
}

function MetricCard({ icon, label, value, hint }) {
  return (
    <div className="border border-[#dee0e3] bg-white px-4 py-3">
      <div className="flex items-center gap-2 text-[12px] text-slate-500">
        <span className="text-[#3370ff]">{icon}</span>
        <span>{label}</span>
      </div>
      <div className="mt-2 text-[24px] leading-none font-semibold text-slate-800">{value}</div>
      {hint && <div className="mt-1 text-[11px] text-slate-400">{hint}</div>}
    </div>
  )
}

function EmptyTasks({ agent }) {
  return (
    <div className="border border-dashed border-[#dee0e3] bg-white px-5 py-10 text-center">
      <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-lg bg-slate-100 text-slate-400">
        <Bot size={20} />
      </div>
      <div className="mt-3 text-sm font-medium text-slate-700">还没有给 {agent.name} 分配任务</div>
      <div className="mt-1 text-[12px] text-slate-400">从左侧新建独立任务后，这里会沉淀执行记录和使用统计。</div>
    </div>
  )
}

export default function AgentDashboard({
  agent,
  stats,
  loading,
  error,
  sessions,
  onRefresh,
  onSelectSession,
  onCreateTask,
  onUpdateAgent,
  onDeleteAgent,
  onRenameSession,
  onArchiveSession,
  onRestoreSession,
  onTogglePinSession,
  onDeleteSession,
  onTestConnection,
  connected,
}) {
  const [showEditor, setShowEditor] = useState(false)
  const [testingConnection, setTestingConnection] = useState(false)
  const [connectionResult, setConnectionResult] = useState(null)

  useEffect(() => {
    setTestingConnection(false)
    setConnectionResult(null)
  }, [agent?.id])

  if (!agent) return null

  const localTasks = sessions.filter(session => session.parent_agent_id === agent.id)
  const groupChatCount = sessions.filter(session =>
    session.type === 'group' &&
    ((session.agents || []).includes(agent.name) || (session.group_agents || []).includes(agent.id)),
  ).length
  const groupCount = (agent.tags || []).length
  const localTaskById = new Map(localTasks.map(task => [task.id, task]))
  const mergeLocalTask = (task) => ({ ...task, ...(localTaskById.get(task.id) || {}) })
  const runningLocalTasks = localTasks.filter(task => task.task_status === 'processing')
  const runningTasks = runningLocalTasks.length
    ? runningLocalTasks
    : (stats?.running_tasks || []).map(mergeLocalTask)
  const recentTasks = (stats?.recent_tasks?.length ? stats.recent_tasks : localTasks.slice(0, 8))
    .map(mergeLocalTask)

  const activeTaskCount = localTasks.length
    ? localTasks.filter(task => task.status !== 'archived').length
    : stats?.active_task_count || 0
  const completedTaskCount = localTasks.length
    ? localTasks.filter(task => task.status === 'archived').length
    : stats?.completed_task_count || 0
  const runningTaskCount = runningLocalTasks.length || stats?.running_task_count || 0
  const configuredTools = Array.isArray(agent.toolNames) ? agent.toolNames : null
  const isCliProvider = ['claude_code', 'codex_cli', 'gemini_cli'].includes(agent.provider)
  const nativeCapabilities = Array.isArray(agent.nativeCapabilities) ? agent.nativeCapabilities : []
  const toolSummary = configuredTools === null
    ? '默认全工具'
    : configuredTools.length
      ? `${formatNumber(configuredTools.length)} 个`
      : '已禁用'

  const handleTestConnection = async () => {
    if (!onTestConnection || testingConnection) return
    setTestingConnection(true)
    setConnectionResult(null)
    try {
      const result = await onTestConnection(agent.name)
      setConnectionResult(result)
    } catch (err) {
      setConnectionResult({ ok: false, message: err.message || '测试连接失败' })
    } finally {
      setTestingConnection(false)
    }
  }

  return (
    <div className="flex-1 min-w-0 overflow-y-auto bg-[#fafbfc]">
      <div className="border-b border-[#dee0e3] bg-white px-6 py-4">
        <div className="flex items-center justify-between gap-4">
          <div className="flex min-w-0 items-center gap-3">
            <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-lg border border-[#dee0e3] bg-[#f5f6f7] text-2xl">
              {agent.emoji}
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <h2 className="truncate text-[16px] font-semibold text-slate-800">{agent.name}</h2>
                <span className={`inline-flex items-center gap-1.5 rounded-md px-2 py-0.5 text-[11px] font-medium ${
                  connected ? 'bg-emerald-50 text-emerald-700' : 'bg-red-50 text-red-600'
                }`}>
                  <span className={`h-1.5 w-1.5 rounded-full ${connected ? 'bg-emerald-400' : 'bg-red-400'}`} />
                  {connected ? '在线' : '离线'}
                </span>
              </div>
              <div className="mt-1 flex min-w-0 items-center gap-2 text-[12px] text-slate-400">
                <span className="truncate">{agent.model || agent.provider || 'Agent'}</span>
                <span>·</span>
                <span>{formatNumber(stats?.message_count || 0)} 条消息</span>
                <span>·</span>
                <span>{formatRelativeTime(stats?.generated_at)}刷新</span>
              </div>
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <button
              onClick={handleTestConnection}
              disabled={testingConnection || !onTestConnection}
              className="inline-flex h-9 items-center gap-2 rounded-lg border border-[#dee0e3] bg-white px-3 text-[13px] font-medium text-slate-600 transition-colors hover:border-[#3370ff] hover:text-[#3370ff] disabled:opacity-50"
            >
              {testingConnection ? <Loader2 size={14} className="animate-spin" /> : <Signal size={14} />}
              {testingConnection ? '测试中...' : '测试连接'}
            </button>
            <button
              onClick={() => setShowEditor(true)}
              className="inline-flex h-9 items-center gap-2 rounded-lg border border-[#dee0e3] bg-white px-3 text-[13px] font-medium text-slate-600 transition-colors hover:border-[#3370ff] hover:text-[#3370ff]"
            >
              <Edit3 size={14} />
              编辑
            </button>
            <button
              onClick={onRefresh}
              disabled={loading}
              className="inline-flex h-9 items-center gap-2 rounded-lg border border-[#dee0e3] bg-white px-3 text-[13px] font-medium text-slate-600 transition-colors hover:border-[#3370ff] hover:text-[#3370ff] disabled:opacity-50"
            >
              {loading ? <Loader2 size={14} className="animate-spin" /> : <RefreshCcw size={14} />}
              刷新
            </button>
            <button
              onClick={() => onCreateTask(agent.id, `${agent.name} 的新任务`)}
              className="inline-flex h-9 items-center gap-2 rounded-lg bg-[#3370ff] px-3 text-[13px] font-medium text-white shadow-sm transition-colors hover:bg-[#2860e1]"
            >
              <PlayCircle size={15} />
              新建任务
            </button>
          </div>
        </div>
      </div>

      <div className="mx-auto max-w-6xl px-6 py-5">
        {error && (
          <div className="mb-4 border border-red-100 bg-red-50 px-4 py-3 text-[13px] text-red-600">
            {error}
          </div>
        )}
        {connectionResult && (
          <div className={`mb-4 border px-4 py-3 text-[13px] ${
            connectionResult.ok
              ? 'border-emerald-100 bg-emerald-50 text-emerald-700'
              : 'border-red-100 bg-red-50 text-red-600'
          }`}>
            {connectionResult.ok ? '连接状态：正常' : '连接状态：失败'}
            <span className="ml-2 break-words text-slate-500">{connectionResult.message}</span>
          </div>
        )}

        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <MetricCard
            icon={<Activity size={15} />}
            label="正在执行"
            value={formatNumber(runningTaskCount)}
            hint={`${formatNumber(activeTaskCount)} 个活跃任务`}
          />
          <MetricCard
            icon={<CheckCircle2 size={15} />}
            label="已完成任务"
            value={formatNumber(completedTaskCount)}
            hint={`${formatNumber(stats?.total_task_count || localTasks.length)} 个总任务`}
          />
          <MetricCard
            icon={<Zap size={15} />}
            label="消耗 Token"
            value={formatNumber(stats?.estimated_total_tokens || 0)}
            hint={stats?.token_source === 'estimated' ? '按内容长度估算' : '模型回传统计'}
          />
          <MetricCard
            icon={<Timer size={15} />}
            label="今日工作时长"
            value={formatMinutes(stats?.today_work_minutes || 0)}
            hint={`累计 ${formatMinutes(stats?.total_work_minutes || 0)}`}
          />
        </div>

        <div className="mt-5 grid gap-5 lg:grid-cols-[1.1fr_0.9fr]">
          <section className="min-w-0">
            <div className="mb-2 flex items-center justify-between">
              <div className="flex items-center gap-2 text-[13px] font-semibold text-slate-700">
                <BarChart3 size={15} className="text-[#3370ff]" />
                使用情况
              </div>
              <div className="text-[11px] text-slate-400">今日 {formatNumber(stats?.today_task_count || 0)} 个任务</div>
            </div>
            <div className="grid gap-3 sm:grid-cols-3">
              <div className="border border-[#dee0e3] bg-white px-4 py-3">
                <div className="flex items-center gap-2 text-[12px] text-slate-500">
                  <MessageSquareText size={14} className="text-[#3370ff]" />
                  助手回复
                </div>
                <div className="mt-2 text-xl font-semibold text-slate-800">{formatNumber(stats?.assistant_message_count || 0)}</div>
              </div>
              <div className="border border-[#dee0e3] bg-white px-4 py-3">
                <div className="flex items-center gap-2 text-[12px] text-slate-500">
                  <Clock3 size={14} className="text-[#3370ff]" />
                  今日 Token
                </div>
                <div className="mt-2 text-xl font-semibold text-slate-800">{formatNumber(stats?.estimated_today_tokens || 0)}</div>
              </div>
              <div className="border border-[#dee0e3] bg-white px-4 py-3">
                <div className="flex items-center gap-2 text-[12px] text-slate-500">
                  <Archive size={14} className="text-[#3370ff]" />
                  完成率
                </div>
                <div className="mt-2 text-xl font-semibold text-slate-800">
                  {stats?.total_task_count ? `${Math.round((completedTaskCount / stats.total_task_count) * 100)}%` : '0%'}
                </div>
              </div>
            </div>

            <div className="mt-5">
              <div className="mb-2 flex items-center gap-2 text-[13px] font-semibold text-slate-700">
                <Hash size={15} className="text-[#3370ff]" />
                最近任务
              </div>
              {recentTasks.length === 0 ? (
                <EmptyTasks agent={agent} />
              ) : (
                <div className="space-y-2">
                  {recentTasks.map(task => {
                    const status = getTaskStatus(task, localTaskById.get(task.id))
                    return (
                      <ManagedTaskCard
                        key={task.id}
                        task={task}
                        onSelectSession={onSelectSession}
                        onRename={onRenameSession}
                        onArchive={onArchiveSession}
                        onRestore={onRestoreSession}
                        onTogglePin={onTogglePinSession}
                        onDelete={onDeleteSession}
                      >
                        <div className="flex items-start justify-between gap-8">
                          <div className="min-w-0">
                            <div className="flex min-w-0 items-center gap-1.5">
                              {task.pinned && <Pin size={12} className="shrink-0 text-[#3370ff]" />}
                              <div className="truncate text-[13px] font-medium text-slate-700">{task.title || task.name}</div>
                            </div>
                            <div className="mt-1 line-clamp-1 text-[12px] text-slate-400">{task.preview || '暂无最近摘要'}</div>
                          </div>
                          <TaskStatusDot status={status} />
                        </div>
                        <div className="mt-2 flex items-center gap-3 text-[11px] text-slate-400">
                          <span>{formatRelativeTime(task.last_active_at || task.created_at)}</span>
                          <span>{formatNumber(task.message_count || 0)} 条消息</span>
                          <span>{formatNumber(task.estimated_tokens || 0)} token</span>
                        </div>
                      </ManagedTaskCard>
                    )
                  })}
                </div>
              )}
            </div>
          </section>

          <aside className="min-w-0">
            <div className="mb-2 flex items-center gap-2 text-[13px] font-semibold text-slate-700">
              <Loader2 size={15} className={runningTaskCount ? 'animate-spin text-amber-500' : 'text-slate-300'} />
              当前执行
            </div>
            {runningTasks.length === 0 ? (
              <div className="border border-[#dee0e3] bg-white px-5 py-5">
                <div className="text-[13px] font-medium text-slate-700">当前没有执行中的任务</div>
                <div className="mt-1 text-[12px] text-slate-400">选择某个任务发送消息后，这里会显示实时执行状态。</div>
              </div>
            ) : (
              <div className="space-y-2">
                {runningTasks.map(task => (
                  <ManagedTaskCard
                    key={task.id}
                    task={task}
                    variant="running"
                    onSelectSession={onSelectSession}
                    onRename={onRenameSession}
                    onArchive={onArchiveSession}
                    onRestore={onRestoreSession}
                    onTogglePin={onTogglePinSession}
                    onDelete={onDeleteSession}
                  >
                    <div className="flex items-center gap-2 pr-8 text-[13px] font-medium text-slate-700">
                      <Loader2 size={14} className="shrink-0 animate-spin text-amber-500" />
                      <span className="truncate">{task.title || task.name}</span>
                    </div>
                    <div className="mt-1 line-clamp-2 text-[12px] text-slate-500">{task.preview || '正在等待 Agent 输出...'}</div>
                  </ManagedTaskCard>
                ))}
              </div>
            )}

            <div className="mt-5 border border-[#dee0e3] bg-white px-4 py-4">
              <div className="text-[13px] font-semibold text-slate-700">联系人信息</div>
              <div className="mt-3 space-y-2 text-[12px] text-slate-500">
                <div className="flex justify-between gap-3">
                  <span>平台类型</span>
                  <span className="truncate text-slate-700">{agent.provider || '内置 Agent'}</span>
                </div>
                <div className="flex justify-between gap-3">
                  <span>底层模型</span>
                  <span className="truncate text-slate-700">{agent.model || '默认'}</span>
                </div>
                <div className="flex items-start justify-between gap-3">
                  <span>标签</span>
                  <div className="flex max-w-[220px] flex-wrap justify-end gap-1">
                    {(agent.tags || []).length ? (agent.tags || []).slice(0, 6).map(tag => (
                      <span key={tag} className="rounded-md border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[11px] font-medium text-slate-600">
                        {tag}
                      </span>
                    )) : <span className="text-slate-400">未设置</span>}
                  </div>
                </div>
                <div className="flex justify-between gap-3">
                  <span>群聊</span>
                  <span className="truncate text-slate-700">{formatNumber(groupChatCount)} 个</span>
                </div>
                <div className="flex justify-between gap-3">
                  <span>标签数</span>
                  <span className="truncate text-slate-700">{formatNumber(groupCount)} 个</span>
                </div>
              </div>
              <div className="mt-3 border-t border-[#dee0e3] pt-3 text-[12px] text-slate-500">
                <div className="flex justify-between gap-3">
                  <span>{isCliProvider ? 'CLI 命令' : 'API Base'}</span>
                  <span className="truncate text-slate-700">{isCliProvider ? (agent.commandPath || '自动探测') : (agent.apiBase || '系统配置')}</span>
                </div>
                <div className="mt-2 flex justify-between gap-3">
                  <span>AgentHub 工具</span>
                  <span className="truncate text-slate-700">{toolSummary}</span>
                </div>
                {nativeCapabilities.length > 0 && (
                  <div className="mt-2 flex items-start justify-between gap-3">
                    <span>平台内置能力</span>
                    <div className="flex max-w-[260px] flex-wrap justify-end gap-1">
                      {nativeCapabilities.map(capability => (
                        <span key={capability.name || capability.label} className="rounded-md border border-amber-100 bg-amber-50 px-1.5 py-0.5 text-[10px] text-amber-700">
                          {capability.label || capability.name}
                        </span>
                      ))}
                    </div>
                  </div>
                )}
                {configuredTools && configuredTools.length > 0 && (
                  <div className="mt-2 flex items-start justify-between gap-3">
                    <span>可用工具</span>
                    <div className="flex max-w-[260px] flex-wrap justify-end gap-1">
                      {configuredTools.slice(0, 8).map(name => (
                        <span key={name} className="rounded-md border border-slate-200 bg-slate-50 px-1.5 py-0.5 font-mono text-[10px] text-slate-600">
                          {name}
                        </span>
                      ))}
                      {configuredTools.length > 8 && <span className="text-slate-400">+{configuredTools.length - 8}</span>}
                    </div>
                  </div>
                )}
              </div>
              {agent.description && (
                <div className="mt-3 border-t border-[#dee0e3] pt-3 text-[12px] leading-5 text-slate-500">
                  {agent.description}
                </div>
              )}
            </div>
          </aside>
        </div>
      </div>

      {showEditor && (
        <AgentEditorModal
          agent={agent}
          sessions={sessions}
          onUpdateAgent={onUpdateAgent}
          onDeleteAgent={onDeleteAgent}
          onClose={() => setShowEditor(false)}
        />
      )}
    </div>
  )
}
