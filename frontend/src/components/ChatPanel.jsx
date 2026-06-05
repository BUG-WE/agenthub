import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  ArrowDown,
  Bot,
  CalendarDays,
  Check,
  ChevronRight,
  Code2,
  Edit3,
  FileText,
  Globe2,
  Info,
  Loader2,
  Pin,
  Plus,
  Quote,
  RefreshCcw,
  Search,
  Send,
  Settings2,
  SlidersHorizontal,
  Trash2,
  Users,
  WifiOff,
  X,
} from 'lucide-react'
import MessageBubble from './MessageBubble'
import AttachmentPicker, { uploadFilesAsAttachments } from './AttachmentPicker'
import FallbackBanner from './FallbackBanner'
import SchedulerSidebar from './SchedulerSidebar'
import { artifactLooksHtml } from '../artifacts/artifactUtils'
import { fetchTools } from '../api'

function StatusDot({ status }) {
  const map = {
    processing: { dot: 'bg-amber-400 animate-pulse', label: '处理中' },
    success: { dot: 'bg-emerald-500', label: '已完成' },
    failed: { dot: 'bg-red-500', label: '失败' },
    idle: { dot: 'bg-slate-300', label: '空闲' },
  }
  const s = map[status] || map.idle
  return (
    <span
      className={`inline-block w-2 h-2 rounded-full ${s.dot}`}
      title={s.label}
      aria-label={s.label}
    />
  )
}

function TypingSkeleton() {
  return (
    <div className="px-6 py-3">
      <div className="mx-auto flex w-full max-w-[840px] items-start gap-2.5">
        <div className="mt-3 h-8 w-8 shrink-0 animate-pulse rounded-full border border-[#ECE9E4] bg-slate-100" />
        <div className="min-w-0 flex-1 border-t border-[#E8E3DD] pt-3">
          <div className="w-full max-w-[520px] space-y-2.5">
            <div className="h-3 w-24 animate-pulse rounded-full bg-slate-100" />
            <div className="h-3 w-full animate-pulse rounded-full bg-slate-100" />
            <div className="h-3 w-3/4 animate-pulse rounded-full bg-slate-100" />
            <div className="h-3 w-1/2 animate-pulse rounded-full bg-slate-100" />
          </div>
        </div>
      </div>
    </div>
  )
}

const MESSAGE_ROW_STYLE = {
  contain: 'layout paint style',
  contentVisibility: 'auto',
  containIntrinsicSize: '120px',
}

const MessageList = memo(function MessageList({
  messageCount,
  messageViewModels,
  highlightedMessageId,
  planWorkerMessageIds,
  expandedMessageIds,
  showSkeleton,
  messagesScrollRef,
  bottomRef,
  onScroll,
  onOpenArtifact,
  onOpenPreview,
  sessionArtifacts = [],
  onReply,
  onTogglePin,
  onRegenerate,
  onJumpToMessage,
}) {
  return (
    <div
      ref={messagesScrollRef}
      onScroll={onScroll}
      className="h-full overflow-y-auto py-4 space-y-0.5"
    >
      {messageCount === 0 ? (
        <div className="flex items-center justify-center h-full">
          <p className="text-sm text-slate-400">发送第一条消息开始协作</p>
        </div>
      ) : (
        messageViewModels.map(msg => (
          <div
            key={msg.id}
            className={`transition-colors duration-500 ${highlightedMessageId === msg.id ? 'bg-[#fff7d6]' : ''}`}
            style={MESSAGE_ROW_STYLE}
          >
            <MessageBubble
              message={msg}
              foldable={planWorkerMessageIds.has(msg.id)}
              defaultCollapsed={planWorkerMessageIds.has(msg.id) && !expandedMessageIds.has(msg.id)}
              onOpenArtifact={onOpenArtifact}
              onOpenPreview={onOpenPreview}
              availableArtifacts={sessionArtifacts}
              onReply={onReply}
              onTogglePin={onTogglePin}
              onRegenerate={onRegenerate}
              onJumpToMessage={onJumpToMessage}
            />
          </div>
        ))
      )}
      {showSkeleton && <TypingSkeleton />}
      <div ref={bottomRef} />
    </div>
  )
})

function isNearScrollBottom(element, threshold = 96) {
  return element.scrollHeight - element.scrollTop - element.clientHeight <= threshold
}

function scrollElementToTop(container, element, offset = 16) {
  const containerRect = container.getBoundingClientRect()
  const elementRect = element.getBoundingClientRect()
  container.scrollTo({
    top: container.scrollTop + elementRect.top - containerRect.top - offset,
    behavior: 'smooth',
  })
}

function parseTaskPlanMessage(message) {
  if (!message?.content) return null
  try {
    return JSON.parse(message.content)
  } catch {
    return null
  }
}

function buildPlanWorkerMessageIds(messages, planMessage) {
  const plan = parseTaskPlanMessage(planMessage)
  const tasks = Array.isArray(plan?.tasks) ? plan.tasks : []
  if (!planMessage || plan?.strategy !== 'plan' || tasks.length < 2) return new Set()

  const planIndex = messages.findIndex(message => message.id === planMessage.id)
  if (planIndex < 0) return new Set()

  const assignees = new Set(tasks.map(task => (task.assignee || '').trim()).filter(Boolean))
  const workerMessageIds = new Set()
  for (const message of messages.slice(planIndex + 1)) {
    if (message.kind === 'task_plan' || message.isUser) break
    const kind = message.kind || 'message'
    if (kind !== 'message') continue
    if (assignees.has((message.sender || '').trim())) workerMessageIds.add(message.id)
  }
  return workerMessageIds
}

function buildPlanTaskMessageMap(messages, planMessage) {
  const plan = parseTaskPlanMessage(planMessage)
  const tasks = Array.isArray(plan?.tasks) ? plan.tasks : []
  if (!planMessage || tasks.length === 0) return new Map()

  const planIndex = messages.findIndex(message => message.id === planMessage.id)
  if (planIndex < 0) return new Map()

  const taskById = new Map(tasks.map(task => [task.id, task]))
  const mapped = new Map()
  const fallbackQueues = new Map(tasks.map(task => [task.id, []]))

  for (const message of messages.slice(planIndex + 1)) {
    if (message.kind === 'task_plan' || message.isUser) break
    const kind = message.kind || 'message'
    if (kind !== 'message') continue

    if (message.taskId && taskById.has(message.taskId) && !mapped.has(message.taskId)) {
      mapped.set(message.taskId, message.id)
      continue
    }

    for (const task of tasks) {
      if ((message.sender || '').trim() === (task.assignee || '').trim()) {
        fallbackQueues.get(task.id)?.push(message.id)
      }
    }
  }

  for (const task of tasks) {
    if (mapped.has(task.id)) continue
    const queue = fallbackQueues.get(task.id) || []
    const nextId = queue.find(messageId => ![...mapped.values()].includes(messageId))
    if (nextId) mapped.set(task.id, nextId)
  }

  return mapped
}

function buildPlanTaskMessageMetaMap(messages, planMessage) {
  const plan = parseTaskPlanMessage(planMessage)
  const tasks = Array.isArray(plan?.tasks) ? plan.tasks : []
  if (!tasks.length) return new Map()

  const taskMessageMap = buildPlanTaskMessageMap(messages, planMessage)
  const taskById = new Map(tasks.map(task => [task.id, task]))
  const mapped = new Map()

  for (const [taskId, messageId] of taskMessageMap.entries()) {
    const task = taskById.get(taskId)
    if (!task) continue
    mapped.set(messageId, {
      taskId,
      taskTitle: task.title,
    })
  }

  return mapped
}

function shouldHideSingleDecisionNote(message, index, messages) {
  // Hide the "PM 决定：直接由 X 处理" note when the preceding task_plan is
  // already a single-task plan — the SchedulerSidebar and opening PM
  // analysis note already show the same info. Prefer the structured
  // meta.subtype signal, but keep the legacy regex fallback so older
  // messages without meta still collapse.
  if (message.kind !== 'note') return false
  const isDecision = message.meta?.subtype === 'decision'
    || /^PM 决定：直接由 .+ 处理$/.test(message.content || '')
  if (!isDecision) return false
  const previous = messages[index - 1]
  if (!previous || previous.kind !== 'task_plan') return false
  const plan = parseTaskPlanMessage(previous)
  return plan?.strategy === 'single' && Array.isArray(plan.tasks) && plan.tasks.length === 1
}

function artifactItems(artifact) {
  if (!artifact) return []
  if (artifact.type === 'collection' && Array.isArray(artifact.items)) return artifact.items
  return [artifact]
}

function artifactBody(artifact) {
  return artifact?.code || artifact?.content || ''
}

function artifactTypeMeta(artifact) {
  const type = String(artifact?.type || '').toLowerCase()
  if (artifactLooksHtml(artifact)) return { Icon: Globe2, label: '网页', className: 'text-emerald-600 bg-emerald-50 border-emerald-100' }
  if (type === 'diff') return { Icon: Code2, label: 'Diff', className: 'text-amber-600 bg-amber-50 border-amber-100' }
  if (type === 'file') return { Icon: FileText, label: '文件', className: 'text-slate-600 bg-slate-50 border-slate-100' }
  return { Icon: Code2, label: '代码', className: 'text-[#3370ff] bg-[#e4edff] border-blue-100' }
}

function formatArtifactDateLabel(value) {
  if (!value) return '未标日期'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '未标日期'
  return date.toLocaleDateString('zh-CN', {
    year: 'numeric',
    month: 'long',
    day: 'numeric',
  })
}

function collectSessionArtifacts(messages) {
  const collected = []
  for (const message of messages || []) {
    artifactItems(message.artifact).forEach((artifact, index) => {
      if (!artifact) return
      const createdAt = message.createdAt || message.created_at || null
      collected.push({
        ...artifact,
        messageId: artifact.messageId || message.id,
        _key: `${message.id || 'message'}-${artifact.id || artifact.filename || artifact.title || index}`,
        _sender: message.sender || 'Agent',
        _createdAt: createdAt,
        _dateLabel: formatArtifactDateLabel(createdAt),
      })
    })
  }
  return collected.sort((a, b) => {
    const aTime = a._createdAt ? new Date(a._createdAt).getTime() : 0
    const bTime = b._createdAt ? new Date(b._createdAt).getTime() : 0
    if (aTime !== bTime) return bTime - aTime
    return Number(b.messageId || 0) - Number(a.messageId || 0)
  })
}

function groupArtifactsByDate(artifacts) {
  const groups = []
  const groupByLabel = new Map()
  for (const artifact of artifacts) {
    const label = artifact._dateLabel || '未标日期'
    if (!groupByLabel.has(label)) {
      const group = { label, items: [] }
      groupByLabel.set(label, group)
      groups.push(group)
    }
    groupByLabel.get(label).items.push(artifact)
  }
  return groups
}

function ArtifactLibraryCard({ artifact, onOpen }) {
  // Intentionally minimal: icon + name + type chip only.
  // The full-screen ArtifactDrawer handles preview/edit — there's no value
  // duplicating a body snippet here, and the longer cards made the list feel
  // crowded once we added a date header per group.
  const { Icon, label, className } = artifactTypeMeta(artifact)
  const title = artifact.title || artifact.filename || '未命名产物'

  return (
    <button
      type="button"
      onClick={() => onOpen?.(artifact)}
      className="group flex w-full items-center gap-2.5 rounded-lg border border-[#ECE9E4] bg-white px-3 py-2 text-left shadow-sm transition-colors hover:border-[#3370ff] hover:bg-[#FBFCFF]"
    >
      <span className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border ${className}`}>
        <Icon size={15} />
      </span>
      <span className="min-w-0 flex-1 truncate text-[13px] font-medium text-slate-700">{title}</span>
      <span className="shrink-0 rounded-md bg-[#F6F4F1] px-1.5 py-0.5 text-[10px] font-semibold uppercase text-[#9A938B]">
        {label}
      </span>
    </button>
  )
}

function EmptyArtifactState() {
  return (
    <div className="rounded-lg border border-dashed border-[#DEE0E3] bg-[#FAFAF9] px-3 py-5 text-center text-[12px] text-slate-400">
      暂无产物
    </div>
  )
}

function ArtifactSummarySection({ artifacts, onOpenArtifact, onOpenAll }) {
  const previewArtifacts = artifacts.slice(0, 4)
  const groups = groupArtifactsByDate(previewArtifacts)

  return (
    <section className="border-b border-[#ECE9E4] px-5 py-5">
      <div className="mb-3 flex items-center justify-between gap-3">
        <div>
          <div className="text-[13px] font-semibold text-slate-700">产物</div>
          <div className="text-[11px] text-slate-400">{artifacts.length} 个已生成</div>
        </div>
        {artifacts.length > 0 && (
          <button
            type="button"
            onClick={onOpenAll}
            className="inline-flex items-center gap-1 rounded-lg border border-[#dee0e3] bg-white px-2.5 py-1.5 text-[12px] font-medium text-slate-600 hover:border-[#3370ff] hover:text-[#3370ff]"
          >
            查看全部
            <ChevronRight size={13} />
          </button>
        )}
      </div>
      {artifacts.length === 0 ? (
        <EmptyArtifactState />
      ) : (
        <div className="space-y-3">
          {groups.map(group => (
            <div key={group.label}>
              <div className="mb-1.5 flex items-center gap-1.5 text-[10px] font-medium text-slate-400">
                <CalendarDays size={11} />
                {group.label}
              </div>
              <div className="space-y-1.5">
                {group.items.map(artifact => (
                  <ArtifactLibraryCard
                    key={artifact._key}
                    artifact={artifact}
                    onOpen={onOpenArtifact}
                  />
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  )
}

/**
 * Full artifact library, rendered as a right-side flex panel beside the
 * chat column. Shares motion with GroupInfoDrawer and ArtifactDrawer so
 * switching between them feels like the same right-side slot swapping
 * content. Same 420px width as the group info drawer — the library is
 * also a list of metadata rows; only the preview drawer needs more room.
 */
const ArtifactLibraryPanel = memo(function ArtifactLibraryPanel({
  artifacts,
  open,
  onClose,
  onOpenArtifact,
}) {
  const groups = groupArtifactsByDate(artifacts)

  return (
    <div
      className={`flex h-full min-h-0 shrink-0 flex-col overflow-hidden border-l border-[#dee0e3] bg-white shadow-2xl transition-[width,opacity] duration-200 ease-out ${
        open ? 'w-[420px] pointer-events-auto opacity-100' : 'w-0 border-l-0 pointer-events-none opacity-0'
      }`}
    >
      <div className="flex h-full w-[420px] min-h-0 flex-col">
        <div className="flex shrink-0 items-center justify-between border-b border-[#dee0e3] px-5 py-4">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <FileText size={16} className="text-slate-500 shrink-0" />
              <h3 className="truncate text-[14px] font-semibold text-slate-800">产物</h3>
            </div>
            <p className="mt-0.5 text-[11px] text-slate-400">{artifacts.length} 个文件式产物</p>
          </div>
          <button
            onClick={onClose}
            className="shrink-0 rounded-lg p-2 text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-600"
            title="关闭"
          >
            <X size={16} />
          </button>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
          {artifacts.length === 0 ? (
            <EmptyArtifactState />
          ) : (
            <div className="space-y-5">
              {groups.map(group => (
                <section key={group.label}>
                  <div className="sticky top-0 z-10 mb-2 flex items-center gap-1.5 bg-white/95 py-1 text-[11px] font-semibold text-slate-500 backdrop-blur">
                    <CalendarDays size={12} className="text-slate-400" />
                    <span>{group.label}</span>
                    <span className="text-[10px] font-medium text-slate-300">({group.items.length})</span>
                  </div>
                  <div className="grid grid-cols-1 gap-2">
                    {group.items.map(artifact => (
                      <ArtifactLibraryCard
                        key={artifact._key}
                        artifact={artifact}
                        onOpen={onOpenArtifact}
                      />
                    ))}
                  </div>
                </section>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  )
})

function permissionTone(permission) {
  const map = {
    read: 'border-emerald-100 bg-emerald-50 text-emerald-700',
    write_session: 'border-sky-100 bg-sky-50 text-sky-700',
    external: 'border-amber-100 bg-amber-50 text-amber-700',
    local_fs: 'border-red-100 bg-red-50 text-red-700',
    shell: 'border-red-100 bg-red-50 text-red-700',
  }
  return map[permission] || 'border-slate-100 bg-slate-50 text-slate-600'
}

function formatDuration(ms) {
  const value = Number(ms || 0)
  if (!value) return '0ms'
  if (value < 1000) return `${Math.round(value)}ms`
  return `${(value / 1000).toFixed(value < 10000 ? 1 : 0)}s`
}

const ToolManagerPanel = memo(function ToolManagerPanel({
  open,
  onClose,
}) {
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      setData(await fetchTools())
    } catch (err) {
      setError(err.message || '加载工具配置失败')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    if (open) load()
  }, [open, load])

  const tools = data?.tools || []
  const stats = data?.stats || {}
  const dependencies = data?.dependencies || []
  const recentCalls = data?.recent_calls || []

  return (
    <div
      className={`flex h-full min-h-0 shrink-0 flex-col overflow-hidden border-l border-[#dee0e3] bg-white shadow-2xl transition-[width,opacity] duration-200 ease-out ${
        open ? 'w-[420px] pointer-events-auto opacity-100' : 'w-0 border-l-0 pointer-events-none opacity-0'
      }`}
    >
      <div className="flex h-full w-[420px] min-h-0 flex-col">
        <div className="flex shrink-0 items-center justify-between border-b border-[#dee0e3] px-5 py-4">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <SlidersHorizontal size={16} className="shrink-0 text-slate-500" />
              <h3 className="truncate text-[14px] font-semibold text-slate-800">工具配置</h3>
            </div>
            <p className="mt-0.5 text-[11px] text-slate-400">{tools.length || 0} 个内置工具</p>
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            <button
              onClick={load}
              className="rounded-lg p-2 text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-600"
              title="刷新"
            >
              <RefreshCcw size={15} className={loading ? 'animate-spin' : ''} />
            </button>
            <button
              onClick={onClose}
              className="rounded-lg p-2 text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-600"
              title="关闭"
            >
              <X size={16} />
            </button>
          </div>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
          {error && (
            <div className="mb-3 rounded-lg border border-red-100 bg-red-50 px-3 py-2 text-[12px] text-red-600">{error}</div>
          )}
          {loading && !data ? (
            <div className="flex items-center gap-2 rounded-lg border border-[#dee0e3] bg-[#f8f9fb] px-3 py-3 text-[12px] text-slate-500">
              <Loader2 size={14} className="animate-spin" />
              加载工具配置…
            </div>
          ) : (
            <div className="space-y-5">
              <section>
                <div className="mb-2 flex items-center justify-between">
                  <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">依赖健康</div>
                  <span className="text-[11px] text-slate-400">
                    {dependencies.filter(item => item.ok).length}/{dependencies.length} 可用
                  </span>
                </div>
                <div className="space-y-2">
                  {dependencies.map(item => (
                    <div key={`${item.name}-${item.feature}`} className="rounded-lg border border-[#dee0e3] bg-[#f8f9fb] px-3 py-2">
                      <div className="flex items-center justify-between gap-2">
                        <div className="min-w-0">
                          <div className="truncate text-[12px] font-medium text-slate-700">{item.name}</div>
                          <div className="truncate text-[11px] text-slate-400">{item.feature}</div>
                        </div>
                        <span className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-medium ${item.ok ? 'bg-emerald-50 text-emerald-700' : 'bg-amber-50 text-amber-700'}`}>
                          {item.ok ? '可用' : '缺失'}
                        </span>
                      </div>
                      {item.path && <div className="mt-1 truncate font-mono text-[10px] text-slate-400">{item.path}</div>}
                    </div>
                  ))}
                </div>
              </section>

              <section>
                <div className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-slate-400">内置工具</div>
                <div className="space-y-2">
                  {tools.map(tool => {
                    const itemStats = stats[tool.name] || {}
                    return (
                      <div key={tool.name} className="rounded-lg border border-[#dee0e3] bg-white px-3 py-3">
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0">
                            <div className="truncate font-mono text-[12px] font-semibold text-slate-700">{tool.name}</div>
                            <div className="mt-1 line-clamp-2 text-[11px] leading-4 text-slate-400">{tool.description}</div>
                          </div>
                          <span className={`shrink-0 rounded-md border px-1.5 py-0.5 text-[10px] font-medium ${permissionTone(tool.permission)}`}>
                            {tool.permission}
                          </span>
                        </div>
                        <div className="mt-2 flex items-center gap-3 text-[11px] text-slate-400">
                          <span>调用 {itemStats.calls || 0}</span>
                          <span>失败 {itemStats.failures || 0}</span>
                          <span>均时 {formatDuration(itemStats.avg_duration_ms)}</span>
                        </div>
                      </div>
                    )
                  })}
                </div>
              </section>

              <section>
                <div className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-slate-400">最近调用</div>
                {recentCalls.length === 0 ? (
                  <div className="rounded-lg border border-[#dee0e3] bg-[#f8f9fb] px-3 py-4 text-center text-[12px] text-slate-400">暂无调用记录</div>
                ) : (
                  <div className="space-y-2">
                    {recentCalls.slice(0, 8).map(call => (
                      <div key={call.id} className="rounded-lg border border-[#dee0e3] bg-[#f8f9fb] px-3 py-2">
                        <div className="flex items-center justify-between gap-2">
                          <span className="min-w-0 truncate font-mono text-[12px] text-slate-600">{call.tool_name}</span>
                          <span className={`shrink-0 text-[10px] font-medium ${call.status === 'failed' ? 'text-red-500' : 'text-emerald-600'}`}>
                            {call.status}
                          </span>
                        </div>
                        <div className="mt-1 flex items-center gap-2 text-[11px] text-slate-400">
                          <span>{call.agent || 'Agent'}</span>
                          <span>{formatDuration(call.duration_ms)}</span>
                        </div>
                        {(call.error || call.summary) && (
                          <div className={`mt-1 line-clamp-2 text-[11px] ${call.error ? 'text-red-400' : 'text-slate-400'}`}>
                            {call.error || call.summary}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </section>
            </div>
          )}
        </div>
      </div>
    </div>
  )
})

const GroupInfoDrawer = memo(function GroupInfoDrawer({
  session,
  agents,
  members,
  artifacts,
  open,
  onClose,
  onRename,
  onUpdateMembers,
  onOpenArtifact,
  onOpenLibrary,
  onOpenTools,
}) {
  const [editingName, setEditingName] = useState(false)
  const [nameDraft, setNameDraft] = useState(session.title || session.name || '')
  const [showAddPanel, setShowAddPanel] = useState(false)
  const [showAddMenu, setShowAddMenu] = useState(false)
  const [search, setSearch] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    setNameDraft(session.title || session.name || '')
    setEditingName(false)
    setShowAddPanel(false)
    setShowAddMenu(false)
    setSearch('')
    setError('')
  }, [session.id, session.name, session.title])

  const memberIds = useMemo(() => new Set(members.map(member => member.id)), [members])
  const availableAgents = agents.filter(agent => !memberIds.has(agent.id))
  const filteredAgents = availableAgents.filter(agent => {
    const query = search.trim().toLowerCase()
    if (!query) return true
    return [
      agent.name,
      agent.model,
      agent.description,
      ...(agent.tags || []),
    ].filter(Boolean).join(' ').toLowerCase().includes(query)
  })

  const persistMembers = async (nextMembers) => {
    setSaving(true)
    setError('')
    try {
      await onUpdateMembers(nextMembers.map(member => member.name))
      setShowAddPanel(false)
    } catch (err) {
      setError(err.message || '更新群成员失败')
    } finally {
      setSaving(false)
    }
  }

  const addMember = (agent) => {
    if (saving || memberIds.has(agent.id)) return
    persistMembers([...members, agent])
  }

  const removeMember = (agent) => {
    if (saving || members.length <= 1) return
    if (!window.confirm(`将「${agent.name}」移出群聊？`)) return
    persistMembers(members.filter(member => member.id !== agent.id))
  }

  const saveName = async () => {
    const nextName = nameDraft.trim()
    if (!nextName || nextName === (session.title || session.name)) {
      setNameDraft(session.title || session.name || '')
      setEditingName(false)
      return
    }
    setSaving(true)
    setError('')
    try {
      await onRename(nextName)
      setEditingName(false)
    } catch (err) {
      setError(err.message || '更新群名称失败')
    } finally {
      setSaving(false)
    }
  }

  const openArtifact = (artifact) => {
    onOpenArtifact?.(artifact)
    onClose?.()
  }

  const openLibrary = () => {
    onOpenLibrary?.()
    onClose?.()
  }

  const openTools = () => {
    onOpenTools?.()
    onClose?.()
  }

  // Mirrors ArtifactLibraryPanel — narrower than ArtifactDrawer because
  // these "metadata-style" surfaces (group info, library list) are mostly
  // text rows and don't need preview-class width. Same motion as the
  // preview drawer so the right-slot still feels unified.
  return (
    <aside
      aria-hidden={!open}
      className={`flex h-full min-h-0 shrink-0 flex-col overflow-hidden border-l border-[#dee0e3] bg-white shadow-2xl transition-[width,opacity] duration-200 ease-out ${
        open ? 'w-[420px] pointer-events-auto opacity-100' : 'w-0 border-l-0 pointer-events-none opacity-0'
      }`}
    >
      <div className="flex h-full w-[420px] min-h-0 flex-col">
        <div className="px-5 py-4 border-b border-[#dee0e3] flex items-center justify-between shrink-0">
          <div className="flex items-center gap-2">
            <Users size={17} className="text-[#3370ff]" />
            <h3 className="text-[15px] font-semibold text-slate-800">群信息</h3>
          </div>
          <button
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100 hover:text-slate-600 transition-colors"
            title="关闭"
          >
            <X size={16} />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto">
          <section className="px-5 py-5 border-b border-[#ECE9E4]">
          <div className="text-[12px] font-medium text-slate-400 mb-2">群名称</div>
          {editingName ? (
            <div className="flex items-center gap-2">
              <input
                value={nameDraft}
                onChange={event => setNameDraft(event.target.value)}
                onKeyDown={event => {
                  if (event.key === 'Enter') saveName()
                  if (event.key === 'Escape') {
                    setNameDraft(session.title || session.name || '')
                    setEditingName(false)
                  }
                }}
                autoFocus
                className="min-w-0 flex-1 rounded-lg border border-[#3370ff] bg-white px-3 py-2 text-[13px] text-slate-700 outline-none ring-2 ring-blue-100"
              />
              <button
                onClick={saveName}
                disabled={saving || !nameDraft.trim()}
                className="p-2 rounded-lg bg-[#3370ff] text-white hover:bg-[#2860e1] disabled:opacity-50"
                title="保存"
              >
                {saving ? <Loader2 size={14} className="animate-spin" /> : <Check size={14} />}
              </button>
            </div>
          ) : (
            <button
              onClick={() => setEditingName(true)}
              className="w-full flex items-center justify-between gap-3 rounded-lg px-0 py-1 text-left group"
            >
              <span className="min-w-0 flex-1 truncate text-[15px] font-semibold text-slate-800">{session.title}</span>
              <Edit3 size={14} className="shrink-0 text-slate-300 group-hover:text-[#3370ff]" />
            </button>
          )}
          <div className="mt-3 grid grid-cols-2 gap-2 text-[12px]">
            <div className="rounded-lg bg-[#f5f6f7] px-3 py-2">
              <div className="text-slate-400">成员</div>
              <div className="mt-1 font-semibold text-slate-700">{members.length + 1}</div>
            </div>
            <div className="rounded-lg bg-[#f5f6f7] px-3 py-2">
              <div className="text-slate-400">状态</div>
              <div className="mt-1 font-semibold text-slate-700">{session.status === 'archived' ? '已归档' : '活跃'}</div>
            </div>
          </div>
        </section>

          <ArtifactSummarySection
            artifacts={artifacts}
            onOpenArtifact={openArtifact}
            onOpenAll={openLibrary}
          />

          <section className="px-5 py-5">
          <div className="flex items-center justify-between gap-3 mb-3">
            <div>
              <div className="text-[13px] font-semibold text-slate-700">群成员</div>
              <div className="text-[11px] text-slate-400">AI 成员</div>
            </div>
            <div className="relative">
              <button
                onClick={() => setShowAddMenu(prev => !prev)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-[#dee0e3] bg-white px-2.5 py-1.5 text-[12px] font-medium text-slate-600 hover:border-[#3370ff] hover:text-[#3370ff]"
              >
                <Plus size={13} />
                添加
              </button>
              {showAddMenu && (
                <div className="absolute right-0 top-full z-30 mt-2 w-44 overflow-hidden rounded-lg border border-[#dee0e3] bg-white py-1 shadow-xl">
                  <button
                    type="button"
                    onClick={() => {
                      setShowAddPanel(prev => !prev)
                      setShowAddMenu(false)
                    }}
                    className="flex w-full items-center gap-2.5 px-3 py-2 text-left text-[13px] text-slate-600 transition-colors hover:bg-[#f5f6f7]"
                  >
                    <Plus size={15} className="text-slate-400" />
                    <span>添加联系人</span>
                  </button>
                  <button
                    type="button"
                    onClick={openTools}
                    className="flex w-full items-center gap-2.5 px-3 py-2 text-left text-[13px] text-slate-600 transition-colors hover:bg-[#f5f6f7]"
                  >
                    <Settings2 size={15} className="text-slate-400" />
                    <span>工具配置</span>
                  </button>
                </div>
              )}
            </div>
          </div>

          <div className="space-y-1">
            <div className="flex items-center gap-3 rounded-lg px-2.5 py-2 bg-blue-50/60">
              <div className="w-8 h-8 rounded-lg bg-white border border-blue-100 flex items-center justify-center text-[16px]">🤖</div>
              <div className="min-w-0 flex-1">
                <div className="text-[13px] font-medium text-slate-700">Orchestrator</div>
                <div className="text-[11px] text-slate-400 truncate">群聊调度</div>
              </div>
              <span className="rounded-md bg-blue-100 px-1.5 py-0.5 text-[10px] font-medium text-[#3370ff]">群主</span>
            </div>

            {members.map(member => (
              <div key={member.id} className="flex items-center gap-3 rounded-lg px-2.5 py-2 hover:bg-[#f5f6f7] group">
                <div className="w-8 h-8 rounded-lg bg-white border border-[#dee0e3] flex items-center justify-center text-[16px] shrink-0">
                  {member.emoji}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="text-[13px] font-medium text-slate-700 truncate">{member.name}</div>
                  <div className="text-[11px] text-slate-400 truncate">{member.custom ? member.model : (member.tags || []).join(' · ')}</div>
                </div>
                <button
                  onClick={() => removeMember(member)}
                  disabled={saving || members.length <= 1}
                  className="p-1.5 rounded-md text-slate-300 opacity-0 group-hover:opacity-100 hover:bg-red-50 hover:text-red-500 disabled:opacity-30 disabled:hover:bg-transparent disabled:hover:text-slate-300 transition-all"
                  title={members.length <= 1 ? '群聊至少保留一个成员' : '移出群聊'}
                >
                  <Trash2 size={13} />
                </button>
              </div>
            ))}
          </div>

          {showAddPanel && (
            <div className="mt-4 rounded-lg border border-[#dee0e3] bg-[#fafbfc] p-2.5">
              <div className="relative mb-2">
                <Search size={13} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-400" />
                <input
                  value={search}
                  onChange={event => setSearch(event.target.value)}
                  placeholder="搜索联系人"
                  className="w-full rounded-lg border border-[#dee0e3] bg-white py-2 pl-8 pr-3 text-[12px] text-slate-700 outline-none focus:border-[#3370ff] focus:ring-1 focus:ring-blue-100"
                />
              </div>
              <div className="max-h-[220px] overflow-y-auto space-y-1">
                {filteredAgents.length === 0 ? (
                  <div className="py-6 text-center text-[12px] text-slate-400">没有可添加的联系人</div>
                ) : (
                  filteredAgents.map(agent => (
                    <button
                      key={agent.id}
                      onClick={() => addMember(agent)}
                      disabled={saving}
                      className="w-full flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-left hover:bg-white disabled:opacity-50"
                    >
                      <span className="w-7 h-7 rounded-lg bg-white border border-[#dee0e3] flex items-center justify-center text-[15px] shrink-0">{agent.emoji}</span>
                      <span className="min-w-0 flex-1">
                        <span className="block text-[12px] font-medium text-slate-700 truncate">{agent.name}</span>
                        <span className="block text-[10px] text-slate-400 truncate">{agent.custom ? agent.model : (agent.tags || []).join(' · ')}</span>
                      </span>
                      {saving ? <Loader2 size={13} className="animate-spin text-slate-300" /> : <Plus size={13} className="text-slate-300" />}
                    </button>
                  ))
                )}
              </div>
            </div>
          )}

          {error && <div className="mt-3 rounded-lg border border-red-100 bg-red-50 px-3 py-2 text-[12px] text-red-600">{error}</div>}
          </section>
        </div>
      </div>
    </aside>
  )
})

export default function ChatPanel({
  session,
  agents,
  onSend,
  onOpenArtifact,
  onOpenPreview,
  connected,
  onReconnect,
  onRenameSession,
  onUpdateGroupMembers,
  onTogglePinMessage,
  onRegenerateMessage,
  onSearchMessages,
  onOpenTools,
}) {
  const [input, setInput] = useState('')
  const [attachments, setAttachments] = useState([])
  const [showGroupInfo, setShowGroupInfo] = useState(false)
  const [showArtifactLibrary, setShowArtifactLibrary] = useState(false)
  const [showToolManager, setShowToolManager] = useState(false)
  const [mentionQuery, setMentionQuery] = useState(null)
  const [mentionActiveIndex, setMentionActiveIndex] = useState(0)
  const [replyTarget, setReplyTarget] = useState(null)
  const [showSearch, setShowSearch] = useState(false)
  const [searchQuery, setSearchQuery] = useState('')
  const [searchPinnedOnly, setSearchPinnedOnly] = useState(false)
  const [searchResults, setSearchResults] = useState([])
  const [searching, setSearching] = useState(false)
  const [highlightedMessageId, setHighlightedMessageId] = useState(null)
  const [expandedMessageIds, setExpandedMessageIds] = useState(() => new Set())
  const [showScrollToBottom, setShowScrollToBottom] = useState(false)
  const inputRef = useRef(null)
  const messagesScrollRef = useRef(null)
  const shouldAutoScrollRef = useRef(true)
  const programmaticScrollRef = useRef(false)
  const scrollSettleFrameRef = useRef(null)
  const scrollSettleTimerRef = useRef(null)
  const bottomRef = useRef(null)

  const cancelBottomSettle = useCallback(() => {
    if (scrollSettleFrameRef.current !== null) {
      window.cancelAnimationFrame(scrollSettleFrameRef.current)
      scrollSettleFrameRef.current = null
    }
    if (scrollSettleTimerRef.current !== null) {
      window.clearTimeout(scrollSettleTimerRef.current)
      scrollSettleTimerRef.current = null
    }
  }, [])

  const settleScrollToBottom = useCallback((duration = 900) => {
    cancelBottomSettle()
    const startedAt = window.performance.now()
    let lastScrollHeight = -1
    let stableFrames = 0

    const tick = (now) => {
      const container = messagesScrollRef.current
      if (!container || !shouldAutoScrollRef.current) {
        programmaticScrollRef.current = false
        scrollSettleFrameRef.current = null
        return
      }

      container.scrollTop = container.scrollHeight
      const nearBottom = isNearScrollBottom(container, 4)
      const stableHeight = container.scrollHeight === lastScrollHeight
      stableFrames = nearBottom && stableHeight ? stableFrames + 1 : 0
      lastScrollHeight = container.scrollHeight

      if (stableFrames >= 3 || now - startedAt > duration) {
        programmaticScrollRef.current = false
        setShowScrollToBottom(!nearBottom)
        scrollSettleFrameRef.current = null
        return
      }

      scrollSettleFrameRef.current = window.requestAnimationFrame(tick)
    }

    scrollSettleFrameRef.current = window.requestAnimationFrame(tick)
  }, [cancelBottomSettle])

  const scrollToBottom = useCallback((behavior = 'smooth') => {
    cancelBottomSettle()
    const container = messagesScrollRef.current
    if (!container) {
      bottomRef.current?.scrollIntoView({ behavior })
      return
    }
    shouldAutoScrollRef.current = true
    programmaticScrollRef.current = true
    setShowScrollToBottom(false)
    container.scrollTo({ top: container.scrollHeight, behavior })
    if (behavior === 'smooth') {
      scrollSettleTimerRef.current = window.setTimeout(() => settleScrollToBottom(), 220)
    } else {
      settleScrollToBottom()
    }
  }, [cancelBottomSettle, settleScrollToBottom])

  // Drop the pending attachment tray when the user switches sessions —
  // otherwise we'd silently send last session's files to the next chat.
  useEffect(() => {
    setAttachments([])
    setShowGroupInfo(false)
    setShowArtifactLibrary(false)
    setShowToolManager(false)
    setMentionQuery(null)
    setMentionActiveIndex(0)
    setReplyTarget(null)
    setSearchQuery('')
    setSearchResults([])
    setSearchPinnedOnly(false)
    setHighlightedMessageId(null)
    setExpandedMessageIds(new Set())
    shouldAutoScrollRef.current = true
    setShowScrollToBottom(false)
  }, [session?.id])

  useEffect(() => {
    if (!shouldAutoScrollRef.current) return
    window.requestAnimationFrame(() => scrollToBottom('auto'))
  }, [session?.id, session?.messages, session?.task_status, scrollToBottom])

  useEffect(() => () => cancelBottomSettle(), [cancelBottomSettle])

  const canSend = connected && (input.trim().length > 0 || attachments.length > 0)

  const updateMentionState = (value) => {
    if (!isGroup) {
      setMentionQuery(null)
      return
    }
    const caret = inputRef.current?.selectionStart ?? value.length
    const beforeCaret = value.slice(0, caret)
    const match = /(^|\s)@([^\s@]*)$/.exec(beforeCaret)
    if (!match) {
      setMentionQuery(null)
      setMentionActiveIndex(0)
      return
    }
    setMentionQuery(match[2] || '')
    setMentionActiveIndex(0)
  }

  const handleInputChange = (event) => {
    const value = event.target.value
    setInput(value)
    updateMentionState(value)
  }

  const handleSend = () => {
    if (!canSend) return
    shouldAutoScrollRef.current = true
    setShowScrollToBottom(false)
    onSend(input.trim(), null, attachments, {
      replyToMessageId: replyTarget?.id,
    })
    setInput('')
    setAttachments([])
    setMentionQuery(null)
    setReplyTarget(null)
  }

  const jumpToMessage = useCallback((messageId) => {
    if (!messageId) return
    cancelBottomSettle()
    setExpandedMessageIds(prev => {
      const next = new Set(prev)
      next.add(messageId)
      return next
    })
    shouldAutoScrollRef.current = false
    setShowScrollToBottom(true)
    window.requestAnimationFrame(() => {
      window.requestAnimationFrame(() => {
        const container = messagesScrollRef.current
        const element = document.getElementById(`message-${messageId}`)
        if (container && element) {
          scrollElementToTop(container, element)
        } else {
          element?.scrollIntoView({ behavior: 'smooth', block: 'start' })
        }
      })
    })
    setHighlightedMessageId(messageId)
    window.setTimeout(() => setHighlightedMessageId(current => current === messageId ? null : current), 1600)
  }, [])

  const handleMessagesScroll = useCallback(() => {
    const container = messagesScrollRef.current
    if (!container) return
    const nearBottom = isNearScrollBottom(container)
    if (programmaticScrollRef.current) {
      if (nearBottom) setShowScrollToBottom(false)
      return
    }
    shouldAutoScrollRef.current = nearBottom
    setShowScrollToBottom(!nearBottom)
  }, [])

  const handleReplyMessage = useCallback((message) => {
    setReplyTarget(message)
    inputRef.current?.focus()
  }, [])

  const runSearch = async (nextQuery = searchQuery, nextPinnedOnly = searchPinnedOnly) => {
    if (!session?.id || !onSearchMessages) return
    const query = nextQuery.trim()
    if (!query && !nextPinnedOnly) {
      setSearchResults([])
      return
    }
    setSearching(true)
    try {
      const results = await onSearchMessages(session.id, query, { pinned: nextPinnedOnly })
      setSearchResults(results)
    } catch (err) {
      console.error('Search messages failed:', err)
      setSearchResults([])
    } finally {
      setSearching(false)
    }
  }

  // Paste an image straight from clipboard (e.g. snipping tool) — feels native
  // and saves the user a "save as → re-upload" round trip.
  const handlePaste = async (e) => {
    const items = e.clipboardData?.items
    if (!items) return
    const files = []
    for (const it of items) {
      if (it.kind === 'file') {
        const f = it.getAsFile()
        if (f) files.push(f)
      }
    }
    if (files.length === 0) return
    e.preventDefault()
    const uploaded = await uploadFilesAsAttachments(files)
    if (uploaded.length) setAttachments(prev => [...prev, ...uploaded])
  }

  // Hooks must run unconditionally on every render, so compute plan-derived
  // memos here (null-safe) BEFORE the early return for the no-session state.
  const sessionMessages = session?.messages || []
  const latestTaskPlanMessage =
    [...sessionMessages].reverse().find(message => message.kind === 'task_plan') || null
  const planWorkerMessageIds = useMemo(
    () => buildPlanWorkerMessageIds(sessionMessages, latestTaskPlanMessage),
    [sessionMessages, latestTaskPlanMessage],
  )
  const planTaskMessageMap = useMemo(
    () => buildPlanTaskMessageMap(sessionMessages, latestTaskPlanMessage),
    [sessionMessages, latestTaskPlanMessage],
  )
  const planTaskMessageMetaMap = useMemo(
    () => buildPlanTaskMessageMetaMap(sessionMessages, latestTaskPlanMessage),
    [sessionMessages, latestTaskPlanMessage],
  )
  const visibleMessages = useMemo(() => sessionMessages.filter((message, index, messages) => {
    if (message.id === null || message.id === undefined) return false
    if (message.kind === 'fallback') return false
    if (message.kind === 'task_plan') return false
    if (shouldHideSingleDecisionNote(message, index, messages)) return false
    return true
  }), [sessionMessages])
  const messageViewModels = useMemo(() => (
    visibleMessages.map(message => ({
      ...message,
      ...(planTaskMessageMetaMap.get(message.id) || {}),
    }))
  ), [visibleMessages, planTaskMessageMetaMap])
  const parentAgent = useMemo(
    () => (session ? agents.find(a => a.id === session.parent_agent_id) : null),
    [agents, session?.parent_agent_id],
  )
  const isGroup = session?.parent_agent_id === 'orchestrator_group'
  const groupMembers = useMemo(() => (
    isGroup
      ? (session?.group_agents || []).map(id => agents.find(a => a.id === id)).filter(Boolean)
      : []
  ), [isGroup, session?.group_agents, agents])
  const sessionArtifacts = useMemo(
    () => collectSessionArtifacts(sessionMessages),
    [sessionMessages],
  )

  if (!session) {
    return (
      <div className="flex-1 flex items-center justify-center bg-[#fafbfc]">
        <div className="text-center space-y-3">
          <div className="w-14 h-14 rounded-2xl bg-slate-100 flex items-center justify-center mx-auto">
            <Bot size={24} className="text-slate-400" />
          </div>
          <p className="text-sm text-slate-400">选择一个任务开始协作</p>
        </div>
      </div>
    )
  }

  const mentionAllOption = {
    id: '__all__',
    name: 'all',
    emoji: '＠',
    description: '通知所有群成员',
    all: true,
  }
  const mentionOptions = isGroup && mentionQuery !== null
    ? [mentionAllOption, ...groupMembers].filter(member => {
        const query = mentionQuery.trim().toLowerCase()
        if (!query) return true
        return member.name.toLowerCase().includes(query) || (member.all && '全员'.includes(query))
      }).slice(0, 6)
    : []
  const selectMention = (member) => {
    const value = input
    const caret = inputRef.current?.selectionStart ?? value.length
    const beforeCaret = value.slice(0, caret)
    const afterCaret = value.slice(caret)
    const match = /(^|\s)@([^\s@]*)$/.exec(beforeCaret)
    if (!match) return
    const prefix = beforeCaret.slice(0, match.index) + match[1]
    const mentionText = `@${member.name} `
    const nextValue = `${prefix}${mentionText}${afterCaret}`
    const nextCaret = (prefix + mentionText).length
    setInput(nextValue)
    setMentionQuery(null)
    setMentionActiveIndex(0)
    requestAnimationFrame(() => {
      inputRef.current?.focus()
      inputRef.current?.setSelectionRange(nextCaret, nextCaret)
    })
  }
  const updateGroupMembers = (memberNames) => {
    if (!onUpdateGroupMembers) return Promise.resolve(null)
    return onUpdateGroupMembers(session.id, memberNames)
  }
  const renameCurrentSession = (nextName) => {
    if (!onRenameSession) return Promise.resolve(null)
    return onRenameSession(session.id, nextName)
  }
  const realMessages = session.messages.filter(message => message.id !== null && message.id !== undefined)
  const lastMsg = realMessages[realMessages.length - 1]
  const fallbackMessages = session.messages.filter(message => message.kind === 'fallback')
  const isProcessing = session.task_status === 'processing'
  const assistantIsStillEmpty = lastMsg && !lastMsg.isUser && !lastMsg.content && !lastMsg.reasoning && !lastMsg.taskStatus && !lastMsg.artifact && !lastMsg.deployment
  const showSkeleton = isProcessing && (!lastMsg || lastMsg.isUser || assistantIsStillEmpty)

  return (
    <div className="flex-1 flex min-w-0 bg-[#fafbfc]">
      <div className="relative flex-1 flex flex-col min-w-0">
        {/* ── Header ─────────────────────────────────────────────────────────── */}
        <div className="px-5 py-3.5 bg-white border-b border-[#dee0e3] shrink-0">
          <div className="flex items-center justify-between gap-3">
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                {isGroup && <Users size={16} className="text-[#3370ff] shrink-0" />}
                <h2 className="text-[15px] font-semibold text-slate-800 truncate">{session.title}</h2>
                <StatusDot status={session.task_status} />
              </div>
              <div className="text-[12px] text-slate-400 mt-0.5 flex items-center gap-1.5 min-w-0">
                <span className={`inline-block w-1.5 h-1.5 rounded-full shrink-0 ${connected ? 'bg-emerald-400' : 'bg-red-400'}`} />
                {isGroup ? (
                  <>
                    <span className="shrink-0">🤖 Orchestrator · </span>
                    {groupMembers.slice(0, 8).map(m => (
                      <span key={m.id} className="inline-flex items-center gap-0.5 shrink-0" title={m.name}>
                        {m.emoji}
                      </span>
                    ))}
                    {groupMembers.length > 8 && <span className="shrink-0">+{groupMembers.length - 8}</span>}
                    <span className="text-slate-300 shrink-0">{groupMembers.length + 1} 人群聊</span>
                  </>
                ) : (
                  <>
                    <span>{parentAgent?.emoji || '🤖'}</span>
                    <span>{parentAgent?.name || 'Agent'}</span>
                  </>
                )}
              </div>
            </div>
            {isGroup && (
              <div className="flex items-center gap-2">
                <button
                  onClick={() => setShowSearch(prev => !prev)}
                  className={`p-2 rounded-lg border transition-all shrink-0 ${
                    showSearch
                      ? 'border-[#3370ff] bg-[#e4edff] text-[#3370ff]'
                      : 'border-[#dee0e3] bg-white text-slate-400 hover:border-[#3370ff] hover:text-[#3370ff]'
                  }`}
                  title="搜索消息"
                >
                  <Search size={16} />
                </button>
                <button
                  onClick={() => {
                    // Only one right-slot panel can be open at a time.
                    setShowGroupInfo(prev => {
                      const next = !prev
                      if (next) {
                        setShowArtifactLibrary(false)
                        setShowToolManager(false)
                      }
                      return next
                    })
                  }}
                className={`p-2 rounded-lg border transition-all shrink-0 ${
                  showGroupInfo
                    ? 'border-[#3370ff] bg-[#e4edff] text-[#3370ff]'
                    : 'border-[#dee0e3] bg-white text-slate-400 hover:border-[#3370ff] hover:text-[#3370ff]'
                }`}
                title="群信息"
              >
                <Info size={16} />
                </button>
              </div>
            )}
          </div>
        </div>

        {!connected && (
          <div className="flex items-center justify-between gap-3 border-b border-amber-100 bg-amber-50 px-5 py-2 text-[12px] text-amber-700">
            <div className="flex min-w-0 items-center gap-2">
              <WifiOff size={14} className="shrink-0" />
              <span className="truncate">连接已断开，正在自动重连；恢复前暂时无法发送新消息。</span>
            </div>
            <button
              onClick={onReconnect}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-md border border-amber-200 bg-white px-2.5 py-1 font-medium text-amber-700 transition-colors hover:bg-amber-100"
            >
              <RefreshCcw size={12} />
              重新连接
            </button>
          </div>
        )}

        {/* ── Messages ───────────────────────────────────────────────────────── */}
        {fallbackMessages.length > 0 && (
          <div className="border-b border-amber-100 bg-white pt-2">
            {fallbackMessages.map(message => (
              <FallbackBanner key={message.id} content={message.content} />
            ))}
          </div>
        )}

        {showSearch && (
          <div className="border-b border-[#dee0e3] bg-white px-5 py-3">
            <div className="flex items-center gap-2">
              <div className="relative flex-1 min-w-0">
                <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
                <input
                  value={searchQuery}
                  onChange={event => {
                    const value = event.target.value
                    setSearchQuery(value)
                    runSearch(value, searchPinnedOnly)
                  }}
                  onKeyDown={event => {
                    if (event.key === 'Enter') runSearch()
                  }}
                  placeholder="搜索群聊消息"
                  className="w-full rounded-lg border border-[#dee0e3] bg-[#f8f9fb] py-2 pl-8 pr-3 text-[13px] text-slate-700 outline-none focus:border-[#3370ff] focus:ring-1 focus:ring-blue-100"
                />
              </div>
              <button
                type="button"
                onClick={() => {
                  const next = !searchPinnedOnly
                  setSearchPinnedOnly(next)
                  runSearch(searchQuery, next)
                }}
                className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-2 text-[12px] font-medium ${
                  searchPinnedOnly
                    ? 'border-[#3370ff] bg-[#e4edff] text-[#3370ff]'
                    : 'border-[#dee0e3] bg-white text-slate-500 hover:border-[#3370ff] hover:text-[#3370ff]'
                }`}
              >
                <Pin size={13} />
                Pin
              </button>
              {searching && <Loader2 size={15} className="animate-spin text-slate-400" />}
            </div>
            {(searchResults.length > 0 || searchQuery.trim() || searchPinnedOnly) && (
              <div className="mt-2 max-h-[180px] overflow-y-auto rounded-lg border border-[#dee0e3] bg-[#fafbfc]">
                {searchResults.length === 0 ? (
                  <div className="px-3 py-4 text-center text-[12px] text-slate-400">没有匹配消息</div>
                ) : (
                  searchResults.map(result => (
                    <button
                      key={result.id}
                      type="button"
                      onClick={() => jumpToMessage(result.id)}
                      className="w-full border-b border-[#eef0f3] px-3 py-2 text-left last:border-b-0 hover:bg-white"
                    >
                      <div className="flex items-center gap-2 text-[12px] font-medium text-slate-600">
                        {result.pinned && <Pin size={11} className="text-[#3370ff]" />}
                        <span>{result.sender}</span>
                      </div>
                      <div className="mt-0.5 truncate text-[12px] text-slate-400">{result.content || '[产物/附件]'}</div>
                    </button>
                  ))
                )}
              </div>
            )}
          </div>
        )}

        <div className="relative min-h-0 flex-1">
          <MessageList
            messageCount={session.messages.length}
            messageViewModels={messageViewModels}
            highlightedMessageId={highlightedMessageId}
            planWorkerMessageIds={planWorkerMessageIds}
            expandedMessageIds={expandedMessageIds}
            showSkeleton={showSkeleton}
            messagesScrollRef={messagesScrollRef}
            bottomRef={bottomRef}
            onScroll={handleMessagesScroll}
            onOpenArtifact={onOpenArtifact}
            onOpenPreview={onOpenPreview}
            sessionArtifacts={sessionArtifacts}
            onReply={handleReplyMessage}
            onTogglePin={onTogglePinMessage}
            onRegenerate={onRegenerateMessage}
            onJumpToMessage={jumpToMessage}
          />
          {showScrollToBottom && (
            <button
              type="button"
              onClick={() => scrollToBottom('smooth')}
              className="absolute bottom-4 left-1/2 z-20 flex h-11 w-11 -translate-x-1/2 items-center justify-center rounded-full border border-[#E4DED6] bg-white text-[#1F1D1B] shadow-[0_8px_24px_rgba(31,29,27,0.14)] transition hover:-translate-y-0.5 hover:border-[#3370ff] hover:text-[#3370ff] focus:outline-none focus:ring-2 focus:ring-[#3370ff]/20"
              title="滚动到底部"
              aria-label="滚动到底部"
            >
              <ArrowDown size={21} strokeWidth={1.9} />
            </button>
          )}
        </div>

        {/* ── Input bar ──────────────────────────────────────────────────────── */}
        <div className="px-4 py-3 bg-white border-t border-[#dee0e3] shrink-0">
          <div className="bg-[#f5f6f7] rounded-xl px-3 py-2 border border-[#dee0e3] focus-within:border-[#3370ff] focus-within:ring-2 focus-within:ring-blue-100 transition-all">
            {replyTarget && (
              <div className="mb-2 flex items-center gap-2 rounded-lg border border-[#dee0e3] bg-white px-3 py-2">
                <Quote size={13} className="shrink-0 text-[#3370ff]" />
                <div className="min-w-0 flex-1">
                  <div className="text-[11px] font-medium text-[#3370ff]">回复 {replyTarget.sender}</div>
                  <div className="truncate text-[12px] text-slate-500">{replyTarget.content || '[产物/附件]'}</div>
                </div>
                <button
                  type="button"
                  onClick={() => setReplyTarget(null)}
                  className="rounded-md p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
                  title="取消回复"
                >
                  <X size={13} />
                </button>
              </div>
            )}
            <AttachmentPicker
              attachments={attachments}
              onChange={setAttachments}
              disabled={!connected}
            />
            <div className="flex items-center gap-2">
              <div className="relative flex-1 min-w-0">
                {mentionOptions.length > 0 && (
                  <div className="absolute bottom-full left-0 z-20 mb-2 w-[260px] overflow-hidden rounded-lg border border-[#dee0e3] bg-white py-1 shadow-xl">
                    {mentionOptions.map((member, index) => (
                      <button
                        key={member.id}
                        onMouseDown={event => {
                          event.preventDefault()
                          selectMention(member)
                        }}
                        className={`w-full flex items-center gap-2.5 px-3 py-2 text-left transition-colors ${
                          index === mentionActiveIndex ? 'bg-[#e4edff]' : 'hover:bg-[#f5f6f7]'
                        }`}
                      >
                        <span className="w-7 h-7 rounded-lg border border-[#dee0e3] bg-white flex items-center justify-center text-[15px] shrink-0">
                          {member.emoji}
                        </span>
                        <span className="min-w-0 flex-1">
                          <span className="block truncate text-[13px] font-medium text-slate-700">@{member.name}</span>
                          <span className="block truncate text-[10px] text-slate-400">
                            {member.all ? member.description : member.custom ? member.model : (member.tags || []).join(' · ')}
                          </span>
                        </span>
                      </button>
                    ))}
                  </div>
                )}
                <input
                  ref={inputRef}
                  value={input}
                  onChange={handleInputChange}
                  onKeyDown={event => {
                    if (mentionOptions.length > 0) {
                      if (event.key === 'ArrowDown') {
                        event.preventDefault()
                        setMentionActiveIndex(index => (index + 1) % mentionOptions.length)
                        return
                      }
                      if (event.key === 'ArrowUp') {
                        event.preventDefault()
                        setMentionActiveIndex(index => (index - 1 + mentionOptions.length) % mentionOptions.length)
                        return
                      }
                      if (event.key === 'Enter' && !event.shiftKey) {
                        event.preventDefault()
                        selectMention(mentionOptions[mentionActiveIndex] || mentionOptions[0])
                        return
                      }
                      if (event.key === 'Escape') {
                        setMentionQuery(null)
                        return
                      }
                    }
                    if (event.key === 'Enter' && !event.shiftKey) handleSend()
                  }}
                  onPaste={handlePaste}
                  onSelect={event => updateMentionState(event.currentTarget.value)}
                  placeholder={connected ? (isGroup ? '输入消息，@成员定向回复...' : '输入消息或粘贴图片，Enter 发送...') : '正在连接后端...'}
                  className="w-full bg-transparent text-sm text-slate-700 placeholder-slate-400 outline-none py-1"
                />
              </div>
              <button
                onClick={handleSend}
                disabled={!canSend}
                className={`p-1.5 rounded-lg transition-all shrink-0 ${
                  canSend
                    ? 'bg-[#3370ff] text-white shadow-sm hover:bg-[#2860e1]'
                    : 'bg-slate-200 text-slate-400'
                }`}
              >
                <Send size={15} />
              </button>
            </div>
          </div>
        </div>

        {isGroup && (
          <SchedulerSidebar
            planMessage={latestTaskPlanMessage}
            taskMessageMap={planTaskMessageMap}
            onJumpToTask={taskId => jumpToMessage(planTaskMessageMap.get(taskId))}
          />
        )}
      </div>
      {/*
       * GroupInfoDrawer + ArtifactLibraryPanel sit beside the chat column as
       * horizontal flex siblings so they share the same "right-slot" feel as
       * App's ArtifactDrawer — opening one pushes the chat narrower rather
       * than overlaying it. Only one is ever open at a time (the summary
       * "查看全部" handler swaps drawer → library).
       */}
      {isGroup && (
        <GroupInfoDrawer
          session={session}
          agents={agents}
          members={groupMembers}
          artifacts={sessionArtifacts}
          open={showGroupInfo}
          onClose={() => setShowGroupInfo(false)}
          onRename={renameCurrentSession}
          onUpdateMembers={updateGroupMembers}
          onOpenArtifact={onOpenArtifact}
          onOpenLibrary={() => {
            setShowToolManager(false)
            setShowArtifactLibrary(true)
          }}
          onOpenTools={() => {
            setShowGroupInfo(false)
            setShowArtifactLibrary(false)
            onOpenTools?.()
          }}
        />
      )}
      {isGroup && (
        <ArtifactLibraryPanel
          artifacts={sessionArtifacts}
          open={showArtifactLibrary}
          onClose={() => setShowArtifactLibrary(false)}
          onOpenArtifact={(artifact) => {
            // Pass through to App's drawer and close the library so the
            // preview takes over the right slot — mirrors the chat → preview
            // path users already know.
            setShowArtifactLibrary(false)
            onOpenArtifact?.(artifact)
          }}
        />
      )}
      <ToolManagerPanel
        open={showToolManager}
        onClose={() => setShowToolManager(false)}
      />
    </div>
  )
}
