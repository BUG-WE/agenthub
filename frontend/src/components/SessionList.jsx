import { useEffect, useState } from 'react'
import { fetchCliInfo } from '../api'
import PlatformSettingsPanel, { DEFAULT_PLATFORM_SETTINGS, normalizePlatformSettings } from './PlatformSettingsPanel'
import {
  Archive,
  Bot,
  Check,
  ChevronDown,
  Edit3,
  Loader2,
  MoreHorizontal,
  Hash,
  KeyRound,
  MessageCircle,
  Plus,
  Pin,
  PinOff,
  Search,
  Signal,
  Settings2,
  Sparkles,
  Trash2,
  RotateCcw,
  Users,
  X,
} from 'lucide-react'

const PLATFORM_SETTINGS_STORAGE_KEY = 'agenthub.platformSettings'

function StatusDot({ status }) {
  const base = 'inline-block w-2 h-2 rounded-full shrink-0'
  const labels = {
    processing: '处理中',
    success: '已完成',
    failed: '失败',
    idle: '空闲',
  }
  const title = labels[status] || labels.idle
  switch (status) {
    case 'processing': return <span className={`${base} bg-amber-400 animate-pulse`} title={title} aria-label={title} />
    case 'success': return <span className={`${base} bg-emerald-500`} title={title} aria-label={title} />
    case 'failed': return <span className={`${base} bg-red-500`} title={title} aria-label={title} />
    default: return <span className={`${base} bg-slate-300`} title={title} aria-label={title} />
  }
}

function formatUnreadCount(value) {
  const count = Number(value || 0)
  if (count <= 0) return ''
  return count > 99 ? '99+' : String(count)
}

function readStoredPlatformSettings() {
  try {
    const raw = window.localStorage.getItem(PLATFORM_SETTINGS_STORAGE_KEY)
    return raw ? normalizePlatformSettings(JSON.parse(raw)) : DEFAULT_PLATFORM_SETTINGS
  } catch (err) {
    return DEFAULT_PLATFORM_SETTINGS
  }
}

function savePlatformSettings(settings) {
  try {
    window.localStorage.setItem(PLATFORM_SETTINGS_STORAGE_KEY, JSON.stringify(settings))
  } catch (err) {
    // Local storage can be unavailable in private or restricted environments.
  }
}

function TaskActionsMenu({ task, onRename, onArchive, onRestore, onTogglePin, onDelete, onClose }) {
  const isArchived = task.status === 'archived'

  return (
    <div className="absolute right-1 top-8 z-30 w-40 rounded-lg border border-[#dee0e3] bg-white shadow-xl py-1">
      <button
        onClick={() => {
          onRename(task.id, task.title || task.name || '')
          onClose()
        }}
        className="w-full flex items-center gap-2 px-3 py-2 text-left text-[12px] text-slate-600 hover:bg-slate-50 transition-colors"
      >
        <Edit3 size={13} />
        <span>重命名</span>
      </button>
      <button
        onClick={() => {
          onTogglePin(task.id)
          onClose()
        }}
        className="w-full flex items-center gap-2 px-3 py-2 text-left text-[12px] text-slate-600 hover:bg-slate-50 transition-colors"
      >
        {task.pinned ? <PinOff size={13} /> : <Pin size={13} />}
        <span>{task.pinned ? '取消置顶' : '置顶'}</span>
      </button>
      <button
        onClick={() => {
          isArchived ? onRestore(task.id) : onArchive(task.id)
          onClose()
        }}
        className="w-full flex items-center gap-2 px-3 py-2 text-left text-[12px] text-slate-600 hover:bg-slate-50 transition-colors"
      >
        {isArchived ? <RotateCcw size={13} /> : <Archive size={13} />}
        <span>{isArchived ? '恢复任务' : '归档任务'}</span>
      </button>
      <button
        onClick={() => {
          if (window.confirm(`确定删除「${task.title}」吗？该操作会同时删除消息记录。`)) {
            onDelete(task.id)
            onClose()
          }
        }}
        className="w-full flex items-center gap-2 px-3 py-2 text-left text-[12px] text-red-500 hover:bg-red-50 transition-colors"
      >
        <Trash2 size={13} />
        <span>删除</span>
      </button>
    </div>
  )
}

function TaskRow({ task, activeId, icon, compact = false, onSelect, onRename, onArchive, onRestore, onTogglePin, onDelete }) {
  const [showActions, setShowActions] = useState(false)
  const isActive = activeId === task.id

  return (
    <div className="relative group">
      <div
        className={`w-full flex items-center gap-2.5 rounded-lg transition-all ${
          isActive ? 'bg-[#e4edff]' : 'hover:bg-white/60'
        }`}
      >
        <button
          onClick={() => onSelect(task.id)}
          className={`min-w-0 flex-1 flex items-center gap-2.5 px-2.5 ${compact ? 'py-1.5' : 'py-2'} text-left`}
        >
          {icon(isActive)}
          {task.pinned && <Pin size={11} className={isActive ? 'text-[#3370ff]' : 'text-slate-400'} />}
          <span className={`flex-1 text-[13px] truncate ${isActive ? 'text-[#3370ff] font-medium' : 'text-slate-600'}`}>{task.title}</span>
          <StatusDot status={task.task_status} />
        </button>
        <button
          onClick={(event) => {
            event.stopPropagation()
            setShowActions(prev => !prev)
          }}
          className={`mr-1 p-1 rounded-md text-slate-400 hover:text-[#3370ff] hover:bg-white transition-all ${
            showActions ? 'bg-white text-[#3370ff]' : ''
          }`}
          title="任务操作"
        >
          <MoreHorizontal size={14} />
        </button>
      </div>
      {showActions && (
        <TaskActionsMenu
          task={task}
          onRename={onRename}
          onArchive={onArchive}
          onRestore={onRestore}
          onTogglePin={onTogglePin}
          onDelete={onDelete}
          onClose={() => setShowActions(false)}
        />
      )}
    </div>
  )
}

function ModalShell({ title, icon, children, footer, onClose, width = 'w-[420px]' }) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/15" onClick={onClose}>
      <div className={`${width} bg-white rounded-2xl shadow-2xl overflow-hidden`} onClick={e => e.stopPropagation()}>
        <div className="px-5 py-4 border-b border-[#dee0e3] flex items-center justify-between">
          <div className="flex items-center gap-2">
            {icon}
            <h3 className="text-[15px] font-semibold text-slate-800">{title}</h3>
          </div>
          <button onClick={onClose} className="p-1.5 rounded-lg hover:bg-slate-100 text-slate-400 hover:text-slate-600 transition-colors">
            <X size={16} />
          </button>
        </div>
        <div className="p-5 space-y-4">{children}</div>
        <div className="px-5 py-3 bg-slate-50 border-t border-[#dee0e3] flex justify-end gap-2">{footer}</div>
      </div>
    </div>
  )
}

function TextField({ label, value, onChange, placeholder, type = 'text', autoFocus = false }) {
  return (
    <label className="block">
      <span className="block text-xs font-medium text-slate-500 mb-2">{label}</span>
      <input
        value={value}
        onChange={e => onChange(e.target.value)}
        type={type}
        placeholder={placeholder}
        autoFocus={autoFocus}
        className="w-full px-3.5 py-2.5 bg-slate-50 border border-[#dee0e3] rounded-xl text-sm text-slate-700 placeholder-slate-400 outline-none focus:border-[#3370ff] focus:ring-2 focus:ring-blue-100 transition-all"
      />
    </label>
  )
}

function SelectField({ label, value, onChange, options }) {
  return (
    <label className="block">
      <span className="block text-xs font-medium text-slate-500 mb-2">{label}</span>
      <select
        value={value}
        onChange={e => onChange(e.target.value)}
        className="w-full px-3.5 py-2.5 bg-slate-50 border border-[#dee0e3] rounded-xl text-sm text-slate-700 outline-none focus:border-[#3370ff] focus:ring-2 focus:ring-blue-100 transition-all"
      >
        {options.map(option => (
          <option key={option.value} value={option.value}>{option.label}</option>
        ))}
      </select>
    </label>
  )
}

const CUSTOM_PROVIDER_OPTIONS = [
  { value: 'openai_compatible', label: 'OpenAI-compatible' },
  { value: 'anthropic', label: 'Anthropic Claude' },
  { value: 'claude_code', label: 'Claude Code CLI' },
  { value: 'codex_cli', label: 'Codex CLI' },
  { value: 'gemini_cli', label: 'Gemini CLI' },
]

function isCliAgentProvider(provider) {
  return provider === 'claude_code' || provider === 'codex_cli' || provider === 'gemini_cli'
}

function buildAgentDetailForm(agent) {
  return {
    name: agent?.name || '',
    avatar: agent?.emoji || agent?.avatar || '🤖',
    provider: agent?.provider || 'openai_compatible',
    tags: (agent?.tags || []).join(', '),
    description: agent?.description || '',
    model: agent?.model || '',
    apiBase: agent?.apiBase || '',
    systemPrompt: agent?.systemPrompt || '',
    commandPath: agent?.commandPath || '',
  }
}

function CreateTaskModal({ agents, onSubmit, onClose }) {
  const [agentId, setAgentId] = useState(agents[0]?.id || '')
  const [title, setTitle] = useState('')

  const handleSubmit = () => {
    if (!title.trim() || !agentId) return
    onSubmit(agentId, title.trim())
    onClose()
  }

  return (
    <ModalShell
      title="新建独立任务"
      icon={<Hash size={17} className="text-[#3370ff]" />}
      onClose={onClose}
      footer={(
        <>
          <button onClick={onClose} className="px-4 py-2 rounded-lg text-sm text-slate-600 hover:bg-slate-100 transition-colors">取消</button>
          <button onClick={handleSubmit} disabled={!title.trim()} className="px-5 py-2 rounded-lg bg-[#3370ff] hover:bg-[#2860e1] text-white text-sm font-medium disabled:opacity-50 transition-all shadow-sm">创建任务</button>
        </>
      )}
    >
      <div>
        <label className="block text-xs font-medium text-slate-500 mb-2">选择父级 Agent</label>
        <div className="space-y-1 max-h-[220px] overflow-y-auto">
          {agents.map(agent => (
            <button
              key={agent.id}
              onClick={() => setAgentId(agent.id)}
              className={`w-full flex items-center gap-3 px-3 py-2.5 rounded-xl text-left transition-all border ${
                agentId === agent.id ? 'border-[#3370ff] bg-[#e4edff]' : 'border-[#dee0e3] hover:border-slate-300 bg-white'
              }`}
            >
              <span className="text-lg">{agent.emoji}</span>
              <span className="text-sm font-medium text-slate-700">{agent.name}</span>
            </button>
          ))}
        </div>
      </div>
      <TextField label="任务描述" value={title} onChange={setTitle} placeholder="例如：React 登录页开发" autoFocus />
    </ModalShell>
  )
}

function CreateGroupModal({ agents, onSubmit, onClose }) {
  const [title, setTitle] = useState('')
  const [selected, setSelected] = useState(new Set())

  const toggleAgent = (id) => {
    setSelected(prev => {
      const next = new Set(prev)
      next.has(id) ? next.delete(id) : next.add(id)
      return next
    })
  }

  const handleSubmit = () => {
    if (!title.trim() || selected.size === 0) return
    onSubmit([...selected], title.trim())
    onClose()
  }

  return (
    <ModalShell
      title="创建群聊"
      icon={<Users size={18} className="text-[#3370ff]" />}
      onClose={onClose}
      width="w-[440px]"
      footer={(
        <>
          <button onClick={onClose} className="px-4 py-2 rounded-lg text-sm text-slate-600 hover:bg-slate-100 transition-colors">取消</button>
          <button onClick={handleSubmit} disabled={!title.trim() || selected.size === 0} className="px-5 py-2 rounded-lg bg-[#3370ff] hover:bg-[#2860e1] text-white text-sm font-medium disabled:opacity-50 transition-all shadow-sm">创建群聊</button>
        </>
      )}
    >
      <TextField label="群聊名称" value={title} onChange={setTitle} placeholder="例如：登录页全栈开发小组" autoFocus />
      <div>
        <label className="block text-xs font-medium text-slate-500 mb-2">选择参与 Agent ({selected.size} 个已选)</label>
        <div className="space-y-1 max-h-[260px] overflow-y-auto">
          {agents.map(agent => {
            const isSelected = selected.has(agent.id)
            return (
              <button
                key={agent.id}
                onClick={() => toggleAgent(agent.id)}
                className={`w-full flex items-center gap-3 px-3 py-3 rounded-xl text-left transition-all border ${
                  isSelected ? 'border-[#3370ff] bg-[#e4edff]' : 'border-[#dee0e3] hover:border-slate-300 bg-white'
                }`}
              >
                <span className="text-lg shrink-0">{agent.emoji}</span>
                <div className="flex-1 min-w-0">
                  <div className="text-[13px] font-medium text-slate-700">{agent.name}</div>
                  <div className="text-[11px] text-slate-400 truncate">{agent.tags.join(' · ')}</div>
                </div>
                <div className={`w-5 h-5 rounded-md border-2 flex items-center justify-center shrink-0 transition-all ${
                  isSelected ? 'bg-[#3370ff] border-[#3370ff]' : 'border-[#dee0e3]'
                }`}>
                  {isSelected && <Check size={12} className="text-white" />}
                </div>
              </button>
            )
          })}
        </div>
      </div>
    </ModalShell>
  )
}

function AddAgentModal({ onSubmit, onTestConnection, onClose }) {
  const [form, setForm] = useState({
    name: '',
    avatar: '🤖',
    provider: 'openai_compatible',
    model: '',
    apiBase: '',
    apiKey: '',
    description: '',
    systemPrompt: '',
  })
  const [error, setError] = useState('')
  const [testResult, setTestResult] = useState(null)
  const [testing, setTesting] = useState(false)
  const [saving, setSaving] = useState(false)

  const setField = (key, value) => {
    setForm(prev => ({ ...prev, [key]: value }))
    setTestResult(null)
  }
  const isCliProvider = form.provider === 'claude_code' || form.provider === 'codex_cli' || form.provider === 'gemini_cli'
  // Only Anthropic strictly needs an api key — vLLM / Ollama / lm-studio /
  // self-hosted OpenAI-compatible endpoints often run without auth.
  const requiresApiKey = form.provider === 'anthropic'
  const hasHttpBasics = form.model.trim() && form.apiBase.trim() && (!requiresApiKey || form.apiKey.trim())
  const isValid = form.name.trim() && (isCliProvider || hasHttpBasics)
  const canTest = isCliProvider || hasHttpBasics

  const buildPayload = () => ({
    name: form.name.trim(),
    avatar: form.avatar.trim() || '🤖',
    model: form.model.trim(),
    apiBase: form.apiBase.trim(),
    apiKey: form.apiKey.trim(),
    description: form.description.trim(),
    systemPrompt: form.systemPrompt.trim(),
    provider: form.provider,
  })

  const handleTestConnection = async () => {
    if (!canTest || testing) return
    setTesting(true)
    setError('')
    setTestResult(null)
    try {
      const result = await onTestConnection(buildPayload())
      setTestResult(result)
    } catch (err) {
      setTestResult({ ok: false, message: err.message || '测试连接失败' })
    } finally {
      setTesting(false)
    }
  }

  const handleSubmit = async () => {
    if (!isValid || saving) return
    setSaving(true)
    setError('')
    try {
      await onSubmit(buildPayload())
      onClose()
    } catch (err) {
      setError(err.message || '添加联系人失败')
    } finally {
      setSaving(false)
    }
  }

  return (
    <ModalShell
      title="添加联系人"
      icon={<Settings2 size={18} className="text-[#3370ff]" />}
      onClose={onClose}
      width="w-[520px]"
      footer={(
        <>
          <button onClick={onClose} className="px-4 py-2 rounded-lg text-sm text-slate-600 hover:bg-slate-100 transition-colors">取消</button>
          <button onClick={handleTestConnection} disabled={!canTest || testing || saving} className="inline-flex items-center gap-2 px-4 py-2 rounded-lg text-sm text-[#3370ff] bg-blue-50 hover:bg-blue-100 disabled:opacity-50 transition-colors">
            {testing ? <Loader2 size={14} className="animate-spin" /> : <Signal size={14} />}
            {testing ? '测试中...' : '测试连接'}
          </button>
          <button onClick={handleSubmit} disabled={!isValid || saving} className="px-5 py-2 rounded-lg bg-[#3370ff] hover:bg-[#2860e1] text-white text-sm font-medium disabled:opacity-50 transition-all shadow-sm">
            {saving ? '添加中...' : '添加联系人'}
          </button>
        </>
      )}
    >
      <div className="grid grid-cols-[72px_1fr] gap-3">
        <label className="block">
          <span className="block text-xs font-medium text-slate-500 mb-2">头像</span>
          <input
            value={form.avatar}
            onChange={e => setField('avatar', e.target.value)}
            maxLength={4}
            className="w-full px-3 py-2.5 bg-slate-50 border border-[#dee0e3] rounded-xl text-xl text-center outline-none focus:border-[#3370ff] focus:ring-2 focus:ring-blue-100 transition-all"
          />
        </label>
        <TextField label="联系人名称" value={form.name} onChange={value => setField('name', value)} placeholder="例如：产品顾问" autoFocus />
      </div>
      <SelectField label="平台类型" value={form.provider} onChange={value => setField('provider', value)} options={CUSTOM_PROVIDER_OPTIONS} />
      {isCliProvider && (
        <div className="rounded-xl border border-blue-100 bg-blue-50/50 px-3 py-2.5 text-[12px] text-slate-600 space-y-1">
          <div className="font-medium text-slate-700">
            {form.provider === 'claude_code' ? '🐚 Claude Code CLI' : form.provider === 'codex_cli' ? '🐚 Codex CLI' : '🔮 Gemini CLI'}
          </div>
          <div>
            CLI Agent 通过命令行工具运行，无需配置 API 密钥。AgentHub 启动时会自动探测系统中已安装的 CLI 工具。
          </div>
          <div className="text-[11px] text-slate-500">
            保存后可在联系人详情中查看 CLI 检测状态。如果自动探测失败，可手动填写命令路径。
          </div>
        </div>
      )}
      <TextField label={isCliProvider ? '底层模型名称（可选）' : '底层模型名称'} value={form.model} onChange={value => setField('model', value)} placeholder="例如：gpt-4o、qwen-plus、claude-sonnet-4-5" />
      {!isCliProvider && (
        <>
          <TextField label="API Base" value={form.apiBase} onChange={value => setField('apiBase', value)} placeholder="例如：https://api.example.com/v1" />
          <TextField
            label={requiresApiKey ? 'API Key' : 'API Key（可选，本地 vLLM/Ollama 留空即可）'}
            value={form.apiKey}
            onChange={value => setField('apiKey', value)}
            placeholder={requiresApiKey ? '粘贴这个 Agent 使用的 API Key' : '若服务端无需鉴权可留空'}
            type="password"
          />
        </>
      )}
      {testResult && (
        <div className={`text-[12px] border rounded-lg px-3 py-2 ${
          testResult.ok
            ? 'text-emerald-700 bg-emerald-50 border-emerald-100'
            : 'text-red-600 bg-red-50 border-red-100'
        }`}>
          {testResult.ok ? '连接状态：正常' : '连接状态：失败'}
          <div className="mt-1 break-words">{testResult.message}</div>
        </div>
      )}
      <TextField label="描述" value={form.description} onChange={value => setField('description', value)} placeholder="显示在联系人列表里的说明，可选" />
      <label className="block">
        <span className="block text-xs font-medium text-slate-500 mb-2">系统提示词</span>
        <textarea
          value={form.systemPrompt}
          onChange={e => setField('systemPrompt', e.target.value)}
          placeholder="可选：定义这个 Agent 的角色和回复风格"
          rows={4}
          className="w-full resize-none px-3.5 py-2.5 bg-slate-50 border border-[#dee0e3] rounded-xl text-sm text-slate-700 placeholder-slate-400 outline-none focus:border-[#3370ff] focus:ring-2 focus:ring-blue-100 transition-all"
        />
      </label>
      {error && <div className="text-[12px] text-red-600 bg-red-50 border border-red-100 rounded-lg px-3 py-2">{error}</div>}
      <div className="text-[11px] text-slate-400 bg-slate-50 border border-[#dee0e3] rounded-lg px-3 py-2">
        名称用于联系人和会话展示；底层模型名称会保留并用于真实 API 调用。
      </div>
    </ModalShell>
  )
}

function AgentDetailDrawer({
  agent,
  open,
  runtimeAgentConfig,
  onUpdateRuntimeAgentConfig,
  onTestConnection,
  onUpdateAgent,
  onClose,
}) {
  const [shownAgent, setShownAgent] = useState(agent)
  const [online, setOnline] = useState(false)
  const [testing, setTesting] = useState(false)
  const [editing, setEditing] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [testResult, setTestResult] = useState(null)
  const [cliInfo, setCliInfo] = useState(null)
  const [form, setForm] = useState(() => buildAgentDetailForm(agent))
  const currentAgent = agent || shownAgent
  const activeProvider = form.provider || currentAgent?.provider || 'openai_compatible'
  const showCliSettings = isCliAgentProvider(activeProvider)

  useEffect(() => {
    if (agent) setShownAgent(agent)
  }, [agent])

  useEffect(() => {
    if (!agent) return
    setForm(buildAgentDetailForm(agent))
    setOnline(false)
    setTesting(false)
    setEditing(false)
    setSaving(false)
    setError('')
    setTestResult(null)
    setCliInfo(null)
  }, [agent?.id, agent?.name])

  useEffect(() => {
    if (!open || !currentAgent || !isCliAgentProvider(currentAgent.provider)) {
      setCliInfo(null)
      return undefined
    }
    let cancelled = false
    const timer = window.setTimeout(() => {
      fetchCliInfo(currentAgent.provider)
        .then(info => {
          if (!cancelled) setCliInfo(info)
        })
        .catch(() => {
          if (!cancelled) setCliInfo(null)
        })
    }, 180)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [open, currentAgent?.id, currentAgent?.provider])

  const setField = (key, value) => {
    setForm(prev => ({ ...prev, [key]: value }))
    setError('')
  }

  const parsedTags = () => form.tags.split(',').map(tag => tag.trim()).filter(Boolean).slice(0, 8)

  const handleTest = async () => {
    if (!currentAgent || !onTestConnection) return
    setTesting(true)
    setError('')
    setTestResult(null)
    try {
      const result = await onTestConnection(currentAgent.name)
      setTestResult(result)
      setOnline(Boolean(result.ok))
    } catch (err) {
      const result = { ok: false, message: err.message || '测试连接失败' }
      setTestResult(result)
      setOnline(false)
    } finally {
      setTesting(false)
    }
  }

  const handleSave = async () => {
    if (!currentAgent?.custom || saving) return
    setSaving(true)
    setError('')
    try {
      await onUpdateAgent(currentAgent.name, {
        name: form.name.trim(),
        avatar: form.avatar.trim() || '🤖',
        provider: form.provider,
        tags: parsedTags(),
        description: form.description.trim(),
        model: form.model.trim(),
        apiBase: form.apiBase.trim(),
        systemPrompt: form.systemPrompt.trim(),
        commandPath: form.commandPath.trim(),
      })
      setEditing(false)
      onClose()
    } catch (err) {
      setError(err.message || '保存联系人失败')
    } finally {
      setSaving(false)
    }
  }

  if (!currentAgent) {
    return <aside aria-hidden="true" className="agent-detail-drawer" />
  }

  return (
    <aside
      aria-hidden={!open}
      className={`agent-detail-drawer ${open ? 'agent-detail-drawer--open' : ''}`}
    >
      <div className="flex h-full min-h-0 flex-col">
        <div className="flex shrink-0 items-center justify-between border-b border-[#dee0e3] px-5 py-4">
          <div className="flex min-w-0 items-center gap-2">
            <Bot size={18} className="shrink-0 text-[#3370ff]" />
            <h3 className="truncate text-[15px] font-semibold text-slate-800">联系人详情</h3>
          </div>
          <button
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-600"
            title="关闭"
          >
            <X size={16} />
          </button>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-5 space-y-4">
          <div className="flex items-start justify-between gap-4">
            <div className="flex items-center gap-3 min-w-0">
              {editing ? (
                <input
                  value={form.avatar}
                  onChange={e => setField('avatar', e.target.value)}
                  maxLength={4}
                  className="w-12 h-12 rounded-xl bg-slate-50 border border-[#dee0e3] text-center text-2xl outline-none focus:border-[#3370ff] focus:ring-2 focus:ring-blue-100"
                />
              ) : (
                <div className="w-12 h-12 rounded-xl bg-white border border-[#dee0e3] flex items-center justify-center text-2xl shadow-sm">{currentAgent.emoji}</div>
              )}
              <div className="min-w-0">
                {editing ? (
                  <input
                    value={form.name}
                    onChange={e => setField('name', e.target.value)}
                    className="w-full px-3 py-2 rounded-lg bg-slate-50 border border-[#dee0e3] text-sm font-medium text-slate-800 outline-none focus:border-[#3370ff]"
                  />
                ) : (
                  <h3 className="text-[16px] font-semibold text-slate-800 truncate">{currentAgent.name}</h3>
                )}
                <div className="mt-1 flex items-center gap-2 text-[12px]">
                  <span className={`inline-block w-2 h-2 rounded-full ${online ? 'bg-emerald-500' : 'bg-slate-300'}`} />
                  <span className={online ? 'text-emerald-600' : 'text-slate-400'}>{online ? '在线' : '离线'}</span>
                  <span className="text-slate-300">·</span>
                  <span className="text-slate-400">{currentAgent.custom ? '自定义 Agent' : '内置 Agent'}</span>
                </div>
              </div>
            </div>
            {currentAgent.custom && (
              <button onClick={() => setEditing(prev => !prev)} className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-[12px] text-slate-500 hover:text-[#3370ff] hover:bg-blue-50 transition-colors">
                <Edit3 size={13} />
                {editing ? '取消编辑' : '修改'}
              </button>
            )}
          </div>

          <div>
            <div className="text-xs font-medium text-slate-500 mb-2">标签</div>
            {editing ? (
              <input
                value={form.tags}
                onChange={e => setField('tags', e.target.value)}
                placeholder="用逗号分隔，例如：客服, 工具调用"
                className="w-full px-3.5 py-2.5 bg-slate-50 border border-[#dee0e3] rounded-xl text-sm text-slate-700 outline-none focus:border-[#3370ff]"
              />
            ) : (
              <div className="flex flex-wrap gap-1.5">
                {(currentAgent.tags || []).length ? currentAgent.tags.map(tag => (
                  <span key={tag} className="text-[11px] px-2 py-1 rounded-md bg-slate-100 text-slate-500 font-medium">{tag}</span>
                )) : <span className="text-[12px] text-slate-400">暂无标签</span>}
              </div>
            )}
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div className="rounded-xl border border-[#dee0e3] bg-slate-50 px-3 py-2">
              <div className="text-[11px] text-slate-400 mb-1">平台类型</div>
              {editing ? (
                <select value={form.provider} onChange={e => setField('provider', e.target.value)} className="w-full bg-white border border-[#dee0e3] rounded-lg px-2 py-1.5 text-[12px] outline-none focus:border-[#3370ff]">
                  {CUSTOM_PROVIDER_OPTIONS.map(option => (
                    <option key={option.value} value={option.value}>{option.label}</option>
                  ))}
                </select>
              ) : (
                <div className="text-[12px] text-slate-700 truncate">{currentAgent.provider}</div>
              )}
            </div>
            <div className="rounded-xl border border-[#dee0e3] bg-slate-50 px-3 py-2">
              <div className="text-[11px] text-slate-400 mb-1">底层模型</div>
              {editing ? (
                <input value={form.model} onChange={e => setField('model', e.target.value)} className="w-full bg-white border border-[#dee0e3] rounded-lg px-2 py-1.5 text-[12px] outline-none focus:border-[#3370ff]" />
              ) : (
                <div className="text-[12px] text-slate-700 truncate">{currentAgent.model || '未配置'}</div>
              )}
            </div>
            <div className="rounded-xl border border-[#dee0e3] bg-slate-50 px-3 py-2">
              <div className="text-[11px] text-slate-400 mb-1">API Base</div>
              {editing ? (
                <input value={form.apiBase} onChange={e => setField('apiBase', e.target.value)} className="w-full bg-white border border-[#dee0e3] rounded-lg px-2 py-1.5 text-[12px] outline-none focus:border-[#3370ff]" />
              ) : (
                <div className="text-[12px] text-slate-700 truncate">{currentAgent.apiBase || (currentAgent.custom ? '未配置' : '系统配置')}</div>
              )}
            </div>
          </div>

          {showCliSettings && (
            <>
              {cliInfo && (
                <div className={`rounded-xl border px-3 py-2.5 text-[12px] space-y-1.5 ${
                  cliInfo.available
                    ? 'bg-emerald-50 border-emerald-100 text-emerald-700'
                    : 'bg-amber-50 border-amber-100 text-amber-700'
                }`}>
                  <div className="font-medium">
                    {cliInfo.available ? '✅ CLI 已检测到' : '⚠️ CLI 未检测到'}
                  </div>
                  <div>
                    解析命令：<code className="font-mono bg-white/50 px-1 rounded">{cliInfo.resolvedCommand || '无'}</code>
                  </div>
                  <div>
                    来源：{cliInfo.source === 'agent' ? 'Agent 配置' : cliInfo.source === 'runtime' ? '运行时配置' : cliInfo.source === 'env' ? '环境变量' : cliInfo.source === 'auto' ? '自动探测' : '未配置'}
                  </div>
                  {!cliInfo.available && (
                    <div className="text-[11px]">
                      {cliInfo.helpText}
                      <br />
                      请在下方的命令路径中填写完整的 CLI 可执行文件路径，或在 {cliInfo.envName} 环境变量中配置。
                    </div>
                  )}
                </div>
              )}
              {editing ? (
                <TextField
                  label="命令路径（手动指定）"
                  value={form.commandPath}
                  onChange={value => setField('commandPath', value)}
                  placeholder={activeProvider === 'claude_code'
                    ? '例: claude 或 C:\\Users\\you\\AppData\\Roaming\\npm\\claude.CMD'
                    : activeProvider === 'gemini_cli'
                      ? '例: gemini 或 %APPDATA%\\npm\\gemini.CMD'
                      : '例: codex 或 C:\\Users\\you\\AppData\\Local\\OpenAI\\Codex\\bin\\codex.exe'}
                />
              ) : (
                typeof onUpdateRuntimeAgentConfig === 'function' && (
                  <CliSetupHint
                    provider={activeProvider}
                    runtimeConfig={runtimeAgentConfig}
                    onUpdateRuntimeAgentConfig={onUpdateRuntimeAgentConfig}
                  />
                )
              )}
            </>
          )}

          {editing ? (
            <>
              <TextField label="描述" value={form.description} onChange={value => setField('description', value)} placeholder="显示在联系人列表里的说明" />
              <label className="block">
                <span className="block text-xs font-medium text-slate-500 mb-2">系统提示词</span>
                <textarea
                  value={form.systemPrompt}
                  onChange={e => setField('systemPrompt', e.target.value)}
                  rows={4}
                  className="w-full resize-none px-3.5 py-2.5 bg-slate-50 border border-[#dee0e3] rounded-xl text-sm text-slate-700 outline-none focus:border-[#3370ff] focus:ring-2 focus:ring-blue-100 transition-all"
                />
              </label>
            </>
          ) : (
            <div className="rounded-xl border border-[#dee0e3] bg-slate-50 px-3 py-2">
              <div className="text-[11px] text-slate-400 mb-1">描述</div>
              <div className="text-[12px] text-slate-700 whitespace-pre-wrap">{currentAgent.description || '暂无描述'}</div>
            </div>
          )}

          {testResult && (
            <div className={`text-[12px] border rounded-lg px-3 py-2 ${
              testResult.ok
                ? 'text-emerald-700 bg-emerald-50 border-emerald-100'
                : 'text-red-600 bg-red-50 border-red-100'
            }`}>
              {testResult.ok ? '连接状态：正常' : '连接状态：失败'}
              <div className="mt-1 break-words">{testResult.message}</div>
            </div>
          )}
          {error && <div className="text-[12px] text-red-600 bg-red-50 border border-red-100 rounded-lg px-3 py-2">{error}</div>}
        </div>

        <div className="flex shrink-0 justify-end gap-2 border-t border-[#dee0e3] bg-slate-50 px-5 py-3">
          <button onClick={onClose} className="px-4 py-2 rounded-lg text-sm text-slate-600 hover:bg-slate-100 transition-colors">关闭</button>
          {editing ? (
            <button onClick={handleSave} disabled={saving || !form.name.trim()} className="px-5 py-2 rounded-lg bg-[#3370ff] hover:bg-[#2860e1] text-white text-sm font-medium disabled:opacity-50 transition-all shadow-sm">
              {saving ? '保存中...' : '保存修改'}
            </button>
          ) : (
            <button onClick={handleTest} disabled={testing} className="inline-flex items-center gap-2 px-4 py-2 rounded-lg text-sm text-[#3370ff] bg-blue-50 hover:bg-blue-100 disabled:opacity-50 transition-colors">
              {testing ? <Loader2 size={14} className="animate-spin" /> : <Signal size={14} />}
              {testing ? '测试中...' : '测试连接'}
            </button>
          )}
        </div>
      </div>
    </aside>
  )
}

function CliSetupHint({ provider, runtimeConfig, onUpdateRuntimeAgentConfig }) {
  const isClaude = provider === 'claude_code'
  const isGemini = provider === 'gemini_cli'
  const commandKey = isGemini ? 'geminiCommand' : isClaude ? 'claudeCodeCommand' : 'codexCommand'
  const label = isGemini ? 'Gemini CLI' : isClaude ? 'Claude Code CLI' : 'Codex CLI'
  const envName = isGemini ? 'GEMINI_COMMAND' : isClaude ? 'CLAUDE_CODE_COMMAND' : 'CODEX_COMMAND'
  const current = runtimeConfig?.[commandKey] || ''
  const fallback = isGemini ? 'gemini' : isClaude ? 'claude' : 'codex'
  const samplePath = isGemini
    ? 'gemini 或 %APPDATA%\\npm\\gemini.CMD'
    : isClaude
      ? 'C:\\Users\\you\\AppData\\Roaming\\npm\\claude.CMD'
      : 'C:\\Users\\you\\AppData\\Local\\OpenAI\\Codex\\bin\\codex.exe'

  const [commandPath, setCommandPath] = useState(current)
  const [status, setStatus] = useState('')
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    setCommandPath(current)
  }, [current])

  const handleSave = async () => {
    setSaving(true)
    setStatus('')
    try {
      const next = await onUpdateRuntimeAgentConfig({
        [commandKey]: commandPath.trim(),
      })
      setStatus(next?.[commandKey] ? '已保存，后端会优先使用这个命令路径。' : '已清空，后端将回退到自动探测。')
    } catch (err) {
      setStatus(err.message || '保存失败')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="rounded-xl border border-[#dee0e3] bg-slate-50 px-3 py-3 space-y-2">
      <div className="text-[12px] font-medium text-slate-700">{label}</div>
      <div className="text-[11px] text-slate-500">
        如果系统自动探测失败，就把完整命令路径填在这里。支持直接填 `{fallback}` 或完整 exe / cmd 路径。
      </div>
      <TextField
        label="命令路径"
        value={commandPath}
        onChange={setCommandPath}
        placeholder={`例如: ${samplePath}`}
      />
      <div className="flex items-center justify-between gap-2">
        <div className="text-[11px] text-slate-400 break-all">
          当前值：{current || '未配置'} {current ? ` · 来源：${envName}` : ''}
        </div>
        <button
          onClick={handleSave}
          disabled={saving}
          className="px-3 py-1.5 rounded-lg bg-[#3370ff] hover:bg-[#2860e1] text-white text-[12px] font-medium disabled:opacity-50"
        >
          {saving ? '保存中...' : '保存'}
        </button>
      </div>
      {status && <div className="text-[11px] text-slate-500">{status}</div>}
    </div>
  )
}

function QuickCreateMenu({ onChat, onGroup, onContact, onTools, showTools = true }) {
  const items = [
    { label: '新建单聊', description: '选择一个 Agent 开始对话', icon: <MessageCircle size={15} />, action: onChat },
    { label: '新建群聊', description: '选择多个 Agent 协作', icon: <Users size={15} />, action: onGroup },
    { label: '添加联系人', description: '配置自定义 Agent API', icon: <KeyRound size={15} />, action: onContact },
    showTools ? { label: '工具配置', description: '管理工具与依赖状态', icon: <Settings2 size={15} />, action: onTools } : null,
  ].filter(Boolean)

  return (
    <div className="absolute right-4 top-14 z-40 w-[220px] rounded-xl border border-[#dee0e3] bg-white shadow-xl p-1.5">
      {items.map(item => (
        <button
          key={item.label}
          onClick={item.action}
          className="w-full flex items-start gap-2.5 px-3 py-2.5 rounded-lg text-left hover:bg-[#f5f6f7] transition-colors"
        >
          <span className="mt-0.5 text-slate-400">{item.icon}</span>
          <span className="min-w-0">
            <span className="block text-[13px] font-medium text-slate-700">{item.label}</span>
            <span className="block text-[11px] text-slate-400 truncate">{item.description}</span>
          </span>
        </button>
      ))}
    </div>
  )
}

export default function SessionList({
  agents,
  sessions,
  activeId,
  activeAgentId,
  expandedAgentId,
  onToggleAgent,
  onSelectAgent,
  onSelectSession,
  onCreateTask,
  onStartChat,
  onCreateGroup,
  onAddAgent,
  onTestAgentConnection,
  onTestSavedAgentConnection,
  onUpdateAgent,
  runtimeAgentConfig,
  onUpdateRuntimeAgentConfig,
  onRenameSession,
  onArchiveSession,
  onRestoreSession,
  onTogglePinSession,
  onDeleteSession,
  settingsPanelRequest = 0,
}) {
  const [search, setSearch] = useState('')
  const [showCreateModal, setShowCreateModal] = useState(false)
  const [showChatPicker, setShowChatPicker] = useState(false)
  const [showGroupModal, setShowGroupModal] = useState(false)
  const [showAddAgentModal, setShowAddAgentModal] = useState(false)
  const [showCreateMenu, setShowCreateMenu] = useState(false)
  const [showSettingsPanel, setShowSettingsPanel] = useState(false)
  const [settingsSectionRequest, setSettingsSectionRequest] = useState(null)
  const [detailAgentId, setDetailAgentId] = useState(null)
  const [targetAgentId, setTargetAgentId] = useState(null)
  const [platformSettings, setPlatformSettings] = useState(() => readStoredPlatformSettings())
  const sidebarCompact = platformSettings.sidebarDensity === 'compact'

  useEffect(() => {
    if (!settingsPanelRequest) return
    setShowCreateMenu(false)
    setDetailAgentId(null)
    setSettingsSectionRequest(settingsPanelRequest)
    setShowSettingsPanel(true)
  }, [settingsPanelRequest?.id])

  const normalizedSearch = search.trim().toLowerCase()
  const sortedSessions = [...sessions].sort((a, b) => {
    if (Number(Boolean(b.pinned)) !== Number(Boolean(a.pinned))) {
      return Number(Boolean(b.pinned)) - Number(Boolean(a.pinned))
    }
    const bTime = new Date(b.last_active_at || b.created_at || 0).getTime()
    const aTime = new Date(a.last_active_at || a.created_at || 0).getTime()
    if (bTime !== aTime) return bTime - aTime
    return Number(b.id || 0) - Number(a.id || 0)
  })
  const sessionMatchesSearch = (session, agent) => {
    if (!normalizedSearch) return true
    const haystack = [
      session.title,
      session.name,
      session.preview,
      session.status === 'archived' ? '归档 已完成 archived completed' : '空闲 active',
      agent?.name,
      agent?.model,
      ...(agent?.tags || []),
    ].filter(Boolean).join(' ').toLowerCase()
    return haystack.includes(normalizedSearch)
  }
  const agentMatchesSearch = (agent, tasks) => {
    if (!normalizedSearch) return true
    const agentText = [
      agent.name,
      agent.model,
      agent.description,
      ...(agent.tags || []),
    ].filter(Boolean).join(' ').toLowerCase()
    return agentText.includes(normalizedSearch) || tasks.length > 0
  }

  const groupSessions = sortedSessions
    .filter(session => session.parent_agent_id === 'orchestrator_group')
    .filter(session => platformSettings.showArchivedTasks || session.status !== 'archived')
    .filter(session => sessionMatchesSearch(session, { name: '群聊', tags: ['群聊'] }))
  const detailAgent = agents.find(agent => agent.id === detailAgentId)

  const openModal = (modal) => {
    setShowCreateMenu(false)
    modal()
  }

  const handleCreateClick = (agentId) => {
    setShowSettingsPanel(false)
    setTargetAgentId(agentId)
    setShowCreateModal(true)
  }

  const handlePlatformSettingChange = (key, value) => {
    setPlatformSettings(prev => {
      const next = normalizePlatformSettings({ ...prev, [key]: value })
      savePlatformSettings(next)
      return next
    })
  }

  const handleResetPlatformSettings = () => {
    const next = normalizePlatformSettings(DEFAULT_PLATFORM_SETTINGS)
    setPlatformSettings(next)
    savePlatformSettings(next)
  }

  const openSettingsPanel = () => {
    setShowCreateMenu(false)
    setDetailAgentId(null)
    setSettingsSectionRequest(null)
    setShowSettingsPanel(true)
  }

  const openAddAgentFromSettings = () => {
    setShowSettingsPanel(false)
    setShowCreateMenu(false)
    setShowAddAgentModal(true)
  }

  return (
    <div className="relative h-full min-h-0 shrink-0">
      <div className="h-full min-h-0 w-[280px] border-r border-[#dee0e3] flex flex-col bg-[#f5f6f7] shrink-0 relative">
        <div className="px-4 pt-5 pb-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2.5">
              <button
                type="button"
                onClick={openSettingsPanel}
                className={`w-8 h-8 rounded-lg bg-[#3370ff] flex items-center justify-center shadow-sm shadow-blue-200 transition-all hover:bg-[#2860e1] hover:shadow-md ${
                  showSettingsPanel ? 'ring-2 ring-blue-100' : ''
                }`}
                title="打开平台设置"
              >
                <Sparkles size={15} className="text-white" />
              </button>
              <div>
                <h1 className="text-[15px] font-semibold text-slate-800 leading-tight">AgentHub</h1>
                <p className="text-[11px] text-slate-400">多 Agent 协作平台</p>
              </div>
            </div>
            <button
              onClick={() => {
                setShowSettingsPanel(false)
                setShowCreateMenu(prev => !prev)
              }}
              className="p-1.5 rounded-lg bg-white border border-[#dee0e3] hover:border-[#3370ff] hover:text-[#3370ff] text-slate-400 transition-all shadow-sm"
              title="新建"
            >
              <Plus size={16} />
            </button>
          </div>
          {showCreateMenu && (
            <QuickCreateMenu
              onChat={() => openModal(() => setShowChatPicker(true))}
              onGroup={() => openModal(() => setShowGroupModal(true))}
              onContact={() => openModal(() => setShowAddAgentModal(true))}
              onTools={() => openModal(() => setShowSettingsPanel(true))}
              showTools={platformSettings.showToolShortcut}
            />
          )}
        </div>

        <div className="px-3 pb-3">
          <div className="relative">
            <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
            <input
              value={search}
              onChange={e => setSearch(e.target.value)}
              placeholder="搜索 Agent 或任务..."
              className="w-full pl-8 pr-3 py-2 bg-white border border-[#dee0e3] rounded-lg text-[13px] text-slate-700 placeholder-slate-400 outline-none focus:border-[#3370ff] focus:ring-1 focus:ring-blue-100 transition-all"
            />
          </div>
        </div>

        <div className="flex min-h-0 flex-1 flex-col">
          <div className="shrink-0 px-4 py-1.5">
            <span className="text-[11px] font-medium text-slate-400 uppercase tracking-wider">AI 联系人</span>
          </div>

          <div className="sidebar-scroll min-h-[140px] flex-1 overflow-y-auto px-2 pb-2 space-y-0.5 [scrollbar-gutter:stable]">
            {agents.map(agent => {
              const allAgentTasks = sortedSessions
                .filter(session => session.parent_agent_id === agent.id)
                .filter(session => platformSettings.showArchivedTasks || session.status !== 'archived')
              const tasks = allAgentTasks
                .filter(session => sessionMatchesSearch(session, agent))
              if (!platformSettings.showEmptyAgents && allAgentTasks.length === 0 && !normalizedSearch) return null
              if (!agentMatchesSearch(agent, tasks)) return null
              const isExpanded = expandedAgentId === agent.id
              const hasActive = tasks.some(task => task.id === activeId)
              const isAgentActive = activeAgentId === agent.id
              const unreadCount = allAgentTasks.reduce((sum, task) => sum + Number(task.unread || 0), 0)
              const unreadLabel = platformSettings.showUnreadBadges ? formatUnreadCount(unreadCount) : ''

              return (
                <div key={agent.id}>
                  <button
                    onClick={() => {
                      onSelectAgent(agent.id)
                      if (platformSettings.expandAgentOnSelect && !isExpanded) onToggleAgent(agent.id)
                    }}
                    className={`w-full flex items-center gap-2.5 px-2.5 ${sidebarCompact ? 'py-1.5' : 'py-2.5'} rounded-xl text-left transition-all group ${
                      hasActive || isAgentActive ? 'bg-[#e4edff]' : 'hover:bg-white/60'
                    }`}
                  >
                    <span
                      role="button"
                      tabIndex={0}
                      title={isExpanded ? '收起任务' : '展开任务'}
                      onClick={(event) => {
                        event.stopPropagation()
                        onToggleAgent(agent.id)
                      }}
                      onKeyDown={(event) => {
                        if (event.key === 'Enter' || event.key === ' ') {
                          event.preventDefault()
                          event.stopPropagation()
                          onToggleAgent(agent.id)
                        }
                      }}
                      className="shrink-0 rounded-md p-0.5 hover:bg-white"
                    >
                      <ChevronDown size={14} className={`text-slate-400 transition-transform duration-200 ${isExpanded ? '' : '-rotate-90'}`} />
                    </span>
                    <span
                      role="button"
                      tabIndex={0}
                      title="查看联系人详情"
                      onClick={(event) => {
                        event.stopPropagation()
                        setShowSettingsPanel(false)
                        setDetailAgentId(agent.id)
                      }}
                      onKeyDown={(event) => {
                        if (event.key === 'Enter' || event.key === ' ') {
                          event.preventDefault()
                          event.stopPropagation()
                          setShowSettingsPanel(false)
                          setDetailAgentId(agent.id)
                        }
                      }}
                      className="relative text-lg shrink-0 w-7 h-7 rounded-lg bg-white border border-[#dee0e3] flex items-center justify-center hover:border-[#3370ff] hover:shadow-sm transition-all"
                    >
                      {agent.emoji}
                      {unreadLabel && (
                        <span className="absolute -right-1 -top-1 min-w-[15px] h-[15px] rounded-full bg-red-500 px-1 text-center text-[9px] font-semibold leading-[15px] text-white ring-2 ring-[#f5f6f7]">
                          {unreadLabel}
                        </span>
                      )}
                    </span>
                    <div className="flex-1 min-w-0">
                      <div className={`text-[13px] font-medium truncate ${isAgentActive ? 'text-[#3370ff]' : 'text-slate-700'}`}>{agent.name}</div>
                      <div className="flex gap-1 mt-0.5">
                        {(agent.custom ? [agent.model || 'custom'] : agent.tags).slice(0, 2).map(tag => (
                          <span key={tag} className="text-[10px] px-1.5 py-0.5 rounded-md bg-slate-200/70 text-slate-500 font-medium truncate max-w-[92px]">{tag}</span>
                        ))}
                      </div>
                    </div>
                    <span className="text-[11px] text-slate-400 font-medium shrink-0">{tasks.length}</span>
                  </button>

                  <div className={`transition-all duration-250 ease-out ${isExpanded ? 'max-h-[600px] opacity-100 overflow-visible' : 'max-h-0 opacity-0 overflow-hidden'}`}>
                    <div className="ml-9 mr-1.5 mt-0.5 mb-1 space-y-0.5 border-l-2 border-[#dee0e3] pl-3">
                      {tasks.map(task => (
                        <TaskRow
                          key={task.id}
                          task={task}
                          activeId={activeId}
                          compact={sidebarCompact}
                          icon={isActive => <Hash size={12} className={`shrink-0 ${isActive ? 'text-[#3370ff]' : 'text-slate-400'}`} />}
                          onSelect={onSelectSession}
                          onRename={onRenameSession}
                          onArchive={onArchiveSession}
                          onRestore={onRestoreSession}
                          onTogglePin={onTogglePinSession}
                          onDelete={onDeleteSession}
                        />
                      ))}
                      <button onClick={() => handleCreateClick(agent.id)} className={`w-full flex items-center gap-2.5 px-2.5 ${sidebarCompact ? 'py-1.5' : 'py-2'} rounded-lg text-left text-[13px] text-slate-400 hover:text-[#3370ff] hover:bg-white/60 transition-all`}>
                        <Plus size={12} className="shrink-0" />
                        <span>新建独立任务</span>
                      </button>
                    </div>
                  </div>
                </div>
              )
            })}
          </div>

          <div className="shrink-0 px-3 py-2">
            <div className="border-t border-[#dee0e3]" />
          </div>

          <div className="shrink-0 px-4 py-1.5">
            <span className="text-[11px] font-medium text-slate-400 uppercase tracking-wider">群聊</span>
          </div>

          <div className="sidebar-scroll min-h-[82px] max-h-[38%] overflow-y-auto px-2 pb-2 space-y-0.5 [scrollbar-gutter:stable]">
            {groupSessions.length === 0 ? (
              <p className="px-4 py-3 text-[12px] text-slate-400 text-center">暂无群聊</p>
            ) : (
              groupSessions.map(task => (
                <TaskRow
                  key={task.id}
                  task={task}
                  activeId={activeId}
                  compact={sidebarCompact}
                  icon={isActive => <Users size={14} className={`shrink-0 ${isActive ? 'text-[#3370ff]' : 'text-slate-400'}`} />}
                  onSelect={onSelectSession}
                  onRename={onRenameSession}
                  onArchive={onArchiveSession}
                  onRestore={onRestoreSession}
                  onTogglePin={onTogglePinSession}
                  onDelete={onDeleteSession}
                />
              ))
            )}
          </div>
        </div>

        {platformSettings.showStatusLegend && (
        <div className="px-4 py-2.5 border-t border-[#dee0e3] bg-white/50">
          <div className="flex items-center justify-center gap-3 text-[11px] text-slate-400">
            <StatusDot status="processing" />
            <StatusDot status="success" />
            <StatusDot status="failed" />
            <StatusDot status="idle" />
          </div>
        </div>
        )}
      </div>

      <PlatformSettingsPanel
        open={showSettingsPanel}
        settings={platformSettings}
        sectionRequest={settingsSectionRequest}
        onChange={handlePlatformSettingChange}
        onReset={handleResetPlatformSettings}
        onClose={() => setShowSettingsPanel(false)}
        onAddAgent={openAddAgentFromSettings}
      />

      {showCreateModal && (
        <CreateTaskModal
          agents={targetAgentId ? agents.filter(agent => agent.id === targetAgentId) : agents}
          onSubmit={(agentId, title) => { onCreateTask(agentId, title); setShowCreateModal(false) }}
          onClose={() => setShowCreateModal(false)}
        />
      )}

      {showChatPicker && (
        <ModalShell
          title="新建单聊"
          icon={<MessageCircle size={18} className="text-[#3370ff]" />}
          onClose={() => setShowChatPicker(false)}
          footer={<button onClick={() => setShowChatPicker(false)} className="px-4 py-2 rounded-lg text-sm text-slate-600 hover:bg-slate-100 transition-colors">关闭</button>}
        >
          <div className="space-y-1 max-h-[420px] overflow-y-auto">
            {agents.map(agent => (
              <button key={agent.id} onClick={() => { onStartChat(agent.id); setShowChatPicker(false) }} className="w-full flex items-center gap-3 px-3 py-3 rounded-xl text-left hover:bg-[#f5f6f7] transition-colors group">
                <div className="w-9 h-9 rounded-lg bg-white border border-[#dee0e3] flex items-center justify-center text-lg shadow-sm group-hover:shadow-md transition-shadow">{agent.emoji}</div>
                <div className="flex-1 min-w-0">
                  <div className="text-[13px] font-medium text-slate-700">{agent.name}</div>
                  <div className="text-[11px] text-slate-400 truncate">{agent.custom ? agent.model : agent.desc}</div>
                </div>
                <Bot size={14} className="text-slate-300 group-hover:text-[#3370ff] transition-colors" />
              </button>
            ))}
          </div>
        </ModalShell>
      )}

      {showGroupModal && (
        <CreateGroupModal
          agents={agents}
          onSubmit={(agentIds, title) => { onCreateGroup(agentIds, title); setShowGroupModal(false) }}
          onClose={() => setShowGroupModal(false)}
        />
      )}

      {showAddAgentModal && (
        <AddAgentModal
          onSubmit={onAddAgent}
          onTestConnection={onTestAgentConnection}
          onClose={() => setShowAddAgentModal(false)}
        />
      )}

      <AgentDetailDrawer
        agent={detailAgent}
        open={Boolean(detailAgent)}
        runtimeAgentConfig={runtimeAgentConfig}
        onUpdateRuntimeAgentConfig={onUpdateRuntimeAgentConfig}
        onTestConnection={onTestSavedAgentConnection}
        onUpdateAgent={onUpdateAgent}
        onClose={() => setDetailAgentId(null)}
      />
    </div>
  )
}
