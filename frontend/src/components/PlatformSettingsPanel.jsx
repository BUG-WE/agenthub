import { Bell, Bot, Check, ChevronLeft, Copy, Database, ExternalLink, LayoutList, Loader2, MonitorCog, PanelLeft, Pin, PinOff, RotateCcw, Sparkles, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import { fetchPinnedMessages, updateMessage } from '../api'
import { ToolManagerSettings } from './ToolManagerPanel'

export const DEFAULT_PLATFORM_SETTINGS = {
  sidebarDensity: 'comfortable',
  showArchivedTasks: true,
  showEmptyAgents: true,
  showUnreadBadges: true,
  showStatusLegend: true,
  expandAgentOnSelect: true,
  showToolShortcut: true,
}

export function normalizePlatformSettings(value = {}) {
  const next = { ...DEFAULT_PLATFORM_SETTINGS, ...(value || {}) }
  if (!['comfortable', 'compact'].includes(next.sidebarDensity)) {
    next.sidebarDensity = DEFAULT_PLATFORM_SETTINGS.sidebarDensity
  }
  for (const key of Object.keys(DEFAULT_PLATFORM_SETTINGS)) {
    if (key !== 'sidebarDensity') next[key] = Boolean(next[key])
  }
  return next
}

function Section({ icon: Icon, title, children }) {
  return (
    <section className="space-y-2">
      <div className="flex items-center gap-2 px-1">
        <Icon size={14} className="text-slate-400" />
        <h3 className="text-[12px] font-semibold text-slate-600">{title}</h3>
      </div>
      <div className="overflow-hidden rounded-lg border border-[#dee0e3] bg-white">
        {children}
      </div>
    </section>
  )
}

function SegmentedControl({ value, onChange, options }) {
  return (
    <div className="grid grid-cols-2 gap-1 rounded-lg bg-slate-100 p-1">
      {options.map(option => {
        const active = value === option.value
        const Icon = option.icon
        return (
          <button
            key={option.value}
            type="button"
            onClick={() => onChange(option.value)}
            className={`flex h-8 items-center justify-center gap-1.5 rounded-md text-[12px] font-medium transition-all ${
              active ? 'bg-white text-[#3370ff] shadow-sm' : 'text-slate-500 hover:text-slate-700'
            }`}
          >
            <Icon size={13} />
            <span>{option.label}</span>
          </button>
        )
      })}
    </div>
  )
}

function Toggle({ checked, onChange, label }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      onClick={() => onChange(!checked)}
      className={`relative h-6 w-11 shrink-0 rounded-full transition-colors ${
        checked ? 'bg-[#3370ff]' : 'bg-slate-300'
      }`}
    >
      <span
        className={`absolute top-0.5 flex h-5 w-5 items-center justify-center rounded-full bg-white shadow-sm transition-transform ${
          checked ? 'translate-x-[21px]' : 'translate-x-0.5'
        }`}
      >
        {checked && <Check size={12} className="text-[#3370ff]" />}
      </span>
    </button>
  )
}

function ToggleRow({ label, description, checked, onChange }) {
  return (
    <div className="flex items-center justify-between gap-3 border-b border-[#eef0f3] px-3 py-3 last:border-b-0">
      <div className="min-w-0">
        <div className="text-[13px] font-medium text-slate-700">{label}</div>
        <div className="mt-0.5 text-[11px] leading-4 text-slate-400">{description}</div>
      </div>
      <Toggle checked={checked} onChange={onChange} label={label} />
    </div>
  )
}

function ActionButton({ icon: Icon, label, description, onClick }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="flex w-full items-center gap-3 border-b border-[#eef0f3] px-3 py-3 text-left transition-colors last:border-b-0 hover:bg-[#f5f6f7]"
    >
      <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-[#dee0e3] bg-white text-slate-400">
        <Icon size={15} />
      </span>
      <span className="min-w-0 flex-1">
        <span className="block text-[13px] font-medium text-slate-700">{label}</span>
        <span className="block truncate text-[11px] text-slate-400">{description}</span>
      </span>
    </button>
  )
}

function RoadmapRow({ title, description }) {
  return (
    <div className="flex items-center justify-between gap-3 border-b border-[#eef0f3] px-3 py-3 last:border-b-0">
      <div className="min-w-0">
        <div className="text-[13px] font-medium text-slate-500">{title}</div>
        <div className="mt-0.5 text-[11px] leading-4 text-slate-400">{description}</div>
      </div>
      <span className="rounded-md bg-slate-100 px-2 py-1 text-[10px] font-medium text-slate-400">规划中</span>
    </div>
  )
}

const SETTINGS_MENU = [
  {
    id: 'tools',
    title: '工具配置',
    description: '依赖、工具与调用',
    icon: MonitorCog,
  },
  {
    id: 'pins',
    title: '置顶消息',
    description: '查看、跳转与取消置顶',
    icon: Pin,
  },
  {
    id: 'interface',
    title: '界面偏好',
    description: '侧栏、状态与未读',
    icon: PanelLeft,
  },
  {
    id: 'agents',
    title: 'Agent 与入口',
    description: '自定义 Agent 接入',
    icon: Bot,
  },
  {
    id: 'data',
    title: '本地偏好',
    description: '导出与恢复默认',
    icon: Database,
  },
  {
    id: 'roadmap',
    title: '后续规划',
    description: '路由、通知与保留策略',
    icon: Sparkles,
  },
]

function formatPinnedTime(value) {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  const pad = n => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

function pinnedMessagePreview(message) {
  const content = String(message?.content || '').trim()
  if (content) return content
  const artifact = message?.artifact
  const items = artifact?.type === 'collection' ? artifact.items || [] : artifact ? [artifact] : []
  const filename = items.map(item => item?.filename || item?.title).filter(Boolean)[0]
  if (filename) return `[产物] ${filename}`
  return '（无文本内容）'
}

function PinnedMessagesSettings({ active, onJumpToMessage }) {
  const [items, setItems] = useState([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [busyId, setBusyId] = useState(null)

  useEffect(() => {
    if (!active) return
    let cancelled = false
    setLoading(true)
    setError('')
    fetchPinnedMessages()
      .then(data => {
        if (!cancelled) setItems(Array.isArray(data) ? data : [])
      })
      .catch(() => {
        if (!cancelled) setError('置顶消息加载失败，请稍后重试')
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => { cancelled = true }
  }, [active])

  const unpin = async (message) => {
    setBusyId(message.id)
    setError('')
    try {
      await updateMessage(message.id, { pinned: false })
      setItems(prev => prev.filter(item => item.id !== message.id))
    } catch (err) {
      setError('取消置顶失败，请稍后重试')
    } finally {
      setBusyId(null)
    }
  }

  return (
    <div className="min-w-0 space-y-2">
      <div className="flex items-center justify-between px-1">
        <div className="flex items-center gap-2">
          <Pin size={14} className="text-slate-400" />
          <h3 className="text-[12px] font-semibold text-slate-600">已置顶的消息</h3>
        </div>
        <span className="text-[11px] text-slate-400">{loading ? '' : `共 ${items.length} 条`}</span>
      </div>
      {error && (
        <div className="rounded-lg border border-red-100 bg-red-50 px-3 py-2 text-[12px] text-red-500">{error}</div>
      )}
      <div className="overflow-hidden rounded-lg border border-[#dee0e3] bg-white">
        {loading ? (
          <div className="flex items-center justify-center gap-2 px-3 py-10 text-[12px] text-slate-400">
            <Loader2 size={14} className="animate-spin" />
            正在加载置顶消息…
          </div>
        ) : items.length === 0 ? (
          <div className="px-3 py-10 text-center">
            <Pin size={20} className="mx-auto mb-2 text-slate-300" />
            <div className="text-[13px] font-medium text-slate-500">暂无置顶消息</div>
            <div className="mt-1 text-[11px] text-slate-400">在聊天中通过消息的「置顶」操作收藏重要内容</div>
          </div>
        ) : (
          items.map(message => (
            <div key={message.id} className="border-b border-[#eef0f3] px-3 py-3 last:border-b-0">
              <div className="flex items-center gap-2 text-[11px] text-slate-400">
                <span className="max-w-[160px] truncate rounded bg-slate-100 px-1.5 py-0.5 font-medium text-slate-500">
                  {message.session_name || `会话 ${message.session_id}`}
                </span>
                <span className="truncate">{message.is_user ? '我' : message.sender}</span>
                <span className="ml-auto shrink-0">{formatPinnedTime(message.pinned_at || message.created_at)}</span>
              </div>
              <div className="mt-1.5 break-words text-[13px] leading-5 text-slate-700 [display:-webkit-box] [-webkit-box-orient:vertical] [-webkit-line-clamp:2] overflow-hidden">
                {pinnedMessagePreview(message)}
              </div>
              <div className="mt-2 flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => onJumpToMessage?.(message.session_id, message.id)}
                  className="flex items-center gap-1 rounded-md border border-[#dee0e3] px-2 py-1 text-[11px] font-medium text-slate-500 transition-colors hover:border-[#3370ff] hover:text-[#3370ff]"
                >
                  <ExternalLink size={11} />
                  跳转查看
                </button>
                <button
                  type="button"
                  disabled={busyId === message.id}
                  onClick={() => unpin(message)}
                  className="flex items-center gap-1 rounded-md border border-[#dee0e3] px-2 py-1 text-[11px] font-medium text-slate-500 transition-colors hover:border-red-300 hover:text-red-500 disabled:opacity-50"
                >
                  {busyId === message.id ? <Loader2 size={11} className="animate-spin" /> : <PinOff size={11} />}
                  取消置顶
                </button>
              </div>
            </div>
          ))
        )}
      </div>
    </div>
  )
}

function MenuItem({ item, active, onClick }) {
  const Icon = item.icon
  return (
    <button
      type="button"
      onClick={onClick}
      className={`flex w-full items-center gap-3 rounded-lg border px-3 py-3 text-left transition-all ${
        active
          ? 'border-[#3370ff] bg-[#e4edff] text-[#3370ff] shadow-sm'
          : 'border-transparent bg-transparent text-slate-600 hover:border-[#dee0e3] hover:bg-white'
      }`}
    >
      <span className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border ${
        active ? 'border-blue-100 bg-white text-[#3370ff]' : 'border-[#dee0e3] bg-white text-slate-400'
      }`}>
        <Icon size={16} />
      </span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-[13px] font-semibold">{item.title}</span>
        <span className={`mt-0.5 block truncate text-[11px] ${active ? 'text-blue-500' : 'text-slate-400'}`}>{item.description}</span>
      </span>
    </button>
  )
}

export default function PlatformSettingsPanel({
  open,
  settings,
  sectionRequest = null,
  onChange,
  onReset,
  onClose,
  onAddAgent,
  onJumpToMessage,
}) {
  const [copyStatus, setCopyStatus] = useState('')
  const [activeSection, setActiveSection] = useState('tools')
  const [detailOpen, setDetailOpen] = useState(false)
  const current = normalizePlatformSettings(settings)
  const activeMenuItem = SETTINGS_MENU.find(item => item.id === activeSection) || SETTINGS_MENU[0]

  useEffect(() => {
    if (!copyStatus) return undefined
    const timer = window.setTimeout(() => setCopyStatus(''), 1800)
    return () => window.clearTimeout(timer)
  }, [copyStatus])

  useEffect(() => {
    if (!sectionRequest?.section) return
    setActiveSection(sectionRequest.section)
    setDetailOpen(true)
  }, [sectionRequest?.id])

  const update = (key, value) => {
    onChange?.(key, value)
  }

  const selectSection = (section) => {
    setActiveSection(section)
    setDetailOpen(true)
  }

  const copySettings = async () => {
    try {
      await navigator.clipboard.writeText(JSON.stringify(current, null, 2))
      setCopyStatus('已复制')
    } catch (err) {
      setCopyStatus('复制失败')
    }
  }

  return (
    <aside
      className={`absolute left-full top-0 z-40 flex h-full w-[calc(100vw-280px)] min-w-0 flex-col border-l border-[#dee0e3] bg-[#f8f9fb] shadow-2xl transition-all duration-200 ease-out ${
        open ? 'translate-x-0 opacity-100' : 'pointer-events-none -translate-x-3 opacity-0'
      }`}
      aria-hidden={!open}
    >
      <div className="flex items-center justify-between border-b border-[#dee0e3] bg-white px-6 py-4">
        <div className="flex min-w-0 items-center gap-3">
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-[#3370ff] text-white shadow-sm shadow-blue-200">
            <Sparkles size={16} />
          </span>
          <div className="min-w-0">
            <h2 className="truncate text-[15px] font-semibold text-slate-800">AgentHub 设置</h2>
            <p className="truncate text-[11px] text-slate-400">本地偏好与平台入口</p>
          </div>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="rounded-lg p-1.5 text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-600"
          title="关闭"
        >
          <X size={16} />
        </button>
      </div>

      <div className="relative min-h-0 flex-1 overflow-hidden">
        <div className="grid h-full min-h-0 grid-cols-1 min-[760px]:grid-cols-[260px_minmax(0,1fr)] xl:grid-cols-[280px_minmax(0,1fr)]">
          <nav className="h-full min-h-0 overflow-y-auto border-r border-[#dee0e3] bg-[#f5f6f7] px-4 py-5">
            <div className="space-y-2">
              {SETTINGS_MENU.map(item => (
                <MenuItem
                  key={item.id}
                  item={item}
                  active={activeSection === item.id}
                  onClick={() => selectSection(item.id)}
                />
              ))}
            </div>
          </nav>

          <div
            className={`absolute inset-0 z-10 min-h-0 bg-[#f8f9fb] transition-transform duration-200 ease-out min-[760px]:static min-[760px]:z-auto min-[760px]:translate-x-0 ${
              detailOpen ? 'translate-x-0' : 'translate-x-full min-[760px]:translate-x-0'
            }`}
          >
            <div className="flex h-full min-h-0 flex-col">
              <div className="flex shrink-0 items-center justify-between border-b border-[#dee0e3] bg-white px-5 py-3 min-[760px]:hidden">
                <button
                  type="button"
                  onClick={() => setDetailOpen(false)}
                  className="flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-[12px] font-medium text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-700"
                >
                  <ChevronLeft size={15} />
                  设置
                </button>
                <div className="truncate text-[13px] font-semibold text-slate-700">{activeMenuItem.title}</div>
                <span className="w-[56px]" aria-hidden="true" />
              </div>

              <div className="min-h-0 flex-1 overflow-y-auto px-5 py-5 xl:px-6 xl:py-6">
                {activeSection === 'tools' && (
                  <ToolManagerSettings active={open && activeSection === 'tools'} />
                )}

                {activeSection === 'pins' && (
                  <PinnedMessagesSettings
                    active={open && activeSection === 'pins'}
                    onJumpToMessage={onJumpToMessage}
                  />
                )}

                {activeSection === 'interface' && (
                  <div className="grid min-w-0 grid-cols-1 gap-5 xl:grid-cols-2">
                    <Section icon={PanelLeft} title="侧栏">
                      <div className="border-b border-[#eef0f3] px-3 py-3">
                        <div className="mb-2 flex items-center justify-between gap-3">
                          <div className="min-w-0">
                            <div className="text-[13px] font-medium text-slate-700">侧栏密度</div>
                            <div className="mt-0.5 text-[11px] text-slate-400">调整 Agent 与任务列表的间距</div>
                          </div>
                        </div>
                        <SegmentedControl
                          value={current.sidebarDensity}
                          onChange={value => update('sidebarDensity', value)}
                          options={[
                            { value: 'comfortable', label: '舒展', icon: LayoutList },
                            { value: 'compact', label: '紧凑', icon: PanelLeft },
                          ]}
                        />
                      </div>
                      <ToggleRow
                        label="显示归档任务"
                        description="归档会话保留在对应 Agent 下"
                        checked={current.showArchivedTasks}
                        onChange={value => update('showArchivedTasks', value)}
                      />
                      <ToggleRow
                        label="显示空联系人"
                        description="没有任务的 Agent 也保留在列表中"
                        checked={current.showEmptyAgents}
                        onChange={value => update('showEmptyAgents', value)}
                      />
                      <ToggleRow
                        label="选择 Agent 时展开任务"
                        description="打开 Agent 看板时同步展开侧栏任务"
                        checked={current.expandAgentOnSelect}
                        onChange={value => update('expandAgentOnSelect', value)}
                      />
                    </Section>

                    <Section icon={Bell} title="状态">
                      <ToggleRow
                        label="显示未读徽标"
                        description="在 Agent 头像角标提示未读消息"
                        checked={current.showUnreadBadges}
                        onChange={value => update('showUnreadBadges', value)}
                      />
                      <ToggleRow
                        label="显示底部状态图例"
                        description="保留处理、完成、失败、空闲状态点"
                        checked={current.showStatusLegend}
                        onChange={value => update('showStatusLegend', value)}
                      />
                      <ToggleRow
                        label="新建菜单显示工具入口"
                        description="加号菜单中保留工具配置快捷项"
                        checked={current.showToolShortcut}
                        onChange={value => update('showToolShortcut', value)}
                      />
                    </Section>
                  </div>
                )}

                {activeSection === 'agents' && (
                  <div className="grid min-w-0 grid-cols-1 gap-5 xl:grid-cols-2">
                    <Section icon={MonitorCog} title="快捷入口">
                      <ActionButton
                        icon={Bot}
                        label="添加自定义 Agent"
                        description="接入 API 或 CLI Agent"
                        onClick={onAddAgent}
                      />
                    </Section>
                  </div>
                )}

                {activeSection === 'data' && (
                  <div className="grid min-w-0 grid-cols-1 gap-5 xl:grid-cols-2">
                    <Section icon={Database} title="本地偏好">
                      <ActionButton
                        icon={Copy}
                        label={copyStatus || '复制设置'}
                        description="导出当前本地设置 JSON"
                        onClick={copySettings}
                      />
                      <ActionButton
                        icon={RotateCcw}
                        label="恢复默认"
                        description="重置本地偏好设置"
                        onClick={onReset}
                      />
                    </Section>
                  </div>
                )}

                {activeSection === 'roadmap' && (
                  <div className="grid min-w-0 grid-cols-1 gap-5 xl:grid-cols-2">
                    <Section icon={Sparkles} title="后续规划">
                      <RoadmapRow title="模型路由默认策略" description="按任务类型选择默认 Agent 与模型" />
                      <RoadmapRow title="通知授权" description="接入桌面通知与声音提醒" />
                      <RoadmapRow title="数据保留策略" description="管理缓存、归档与历史清理规则" />
                    </Section>
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>
      </div>
    </aside>
  )
}
