import { Edit3, MessageCircle, Server, Tag, TerminalSquare, Trash2, Users, X } from 'lucide-react'
import { useState } from 'react'
import AgentToolSelector from './AgentToolSelector'

const PRESET_TAGS = [
  '翻译',
  '中文对话',
  '代码生成',
  '代码审查',
  '安全审查',
  '方案设计',
  '架构决策',
  '推理分析',
  '文案写作',
]

const PROVIDER_OPTIONS = [
  { value: 'openai_compatible', label: 'OpenAI-compatible' },
  { value: 'anthropic', label: 'Anthropic Claude' },
  { value: 'claude_code', label: 'Claude Code CLI' },
  { value: 'codex_cli', label: 'Codex CLI' },
  { value: 'gemini_cli', label: 'Gemini CLI' },
]

const CLI_PROVIDERS = new Set(['claude_code', 'codex_cli', 'gemini_cli'])
const CLI_DEFAULT_AGENTHUB_TOOLS = ['artifact.read', 'code.diff_analyze', 'session.search']
const CLI_NATIVE_CAPABILITIES = {
  claude_code: [
    { name: 'repo_read', label: '读取代码库' },
    { name: 'code_edit', label: '代码编辑' },
    { name: 'shell', label: '命令执行' },
  ],
  codex_cli: [
    { name: 'repo_read', label: '读取代码库' },
    { name: 'code_edit', label: '代码编辑' },
    { name: 'review', label: '代码审查' },
  ],
  gemini_cli: [
    { name: 'repo_read', label: '读取代码库' },
    { name: 'code_generate', label: '代码生成' },
    { name: 'multimodal', label: '多模态能力' },
  ],
}

function formatNumber(value) {
  return new Intl.NumberFormat('zh-CN').format(Number(value || 0))
}

function cleanTags(value) {
  const source = Array.isArray(value) ? value : String(value || '').split(',')
  const tags = []
  for (const item of source) {
    const tag = String(item || '').trim()
    if (tag && !tags.includes(tag)) tags.push(tag.slice(0, 32))
    if (tags.length >= 8) break
  }
  return tags
}

function splitTagInput(value) {
  return String(value || '')
    .split(/[,，]/)
    .map(tag => tag.trim())
    .filter(Boolean)
}

export default function AgentEditorModal({
  agent,
  sessions = [],
  onUpdateAgent,
  onDeleteAgent,
  onClose,
}) {
  const [form, setForm] = useState({
    name: agent.name || '',
    avatar: agent.emoji || agent.avatar || '',
    tags: cleanTags(agent.tags || []),
    description: agent.description || '',
    provider: agent.provider || 'openai_compatible',
    apiBase: agent.apiBase || '',
    apiKey: '',
    clearApiKey: false,
    model: agent.model || '',
    commandPath: agent.commandPath || '',
    workingDir: agent.workingDir || '',
    systemPrompt: agent.systemPrompt || '',
    toolNames: Array.isArray(agent.toolNames) ? agent.toolNames : null,
  })
  const [tagInput, setTagInput] = useState('')
  const [saving, setSaving] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [error, setError] = useState('')

  const groupChatCount = sessions.filter(session =>
    session.type === 'group' &&
    ((session.agents || []).includes(agent.name) || (session.group_agents || []).includes(agent.id)),
  ).length
  const directTaskCount = sessions.filter(session => session.parent_agent_id === agent.id).length
  const groupCount = form.tags.length
  const isCliProvider = CLI_PROVIDERS.has(form.provider)
  const defaultToolNames = isCliProvider && Array.isArray(agent.defaultToolNames) ? agent.defaultToolNames : null
  const nativeCapabilities = isCliProvider
    ? ((agent.nativeCapabilities || []).length ? agent.nativeCapabilities : (CLI_NATIVE_CAPABILITIES[form.provider] || []))
    : []
  const canEditProviderConfig = agent.custom
  const requiresApiKey = form.provider === 'anthropic'
  const apiKeyStatus = agent.custom
    ? '留空则保留已保存的 API Key；填写新值会替换。'
    : '内置 Agent 的 API Key 由后端环境配置管理。'

  const setField = (key, value) => {
    setForm(prev => ({ ...prev, [key]: value }))
    setError('')
  }

  const setTags = (nextTags) => {
    setForm(prev => ({ ...prev, tags: cleanTags(nextTags) }))
    setError('')
  }

  const addTags = (values) => {
    const incoming = Array.isArray(values) ? values : [values]
    setTags([...form.tags, ...incoming])
  }

  const removeTag = (tag) => {
    setTags(form.tags.filter(item => item !== tag))
  }

  const handleTagInputKeyDown = (event) => {
    if (event.key !== 'Enter') return
    event.preventDefault()
    const tags = splitTagInput(tagInput)
    if (!tags.length) return
    addTags(tags)
    setTagInput('')
  }

  const handleSave = async () => {
    if (saving) return
    if (agent.custom) {
      if (!form.name.trim()) {
        setError('联系人名称不能为空')
        return
      }
      if (!isCliProvider && (!form.apiBase.trim() || !form.model.trim())) {
        setError('HTTP Agent 需要配置 API Base 和模型名称')
        return
      }
      if (requiresApiKey && !form.apiKey.trim() && !form.clearApiKey) {
        // Existing keys are intentionally not exposed, so an empty field means
        // keep the saved value. Validation for missing persisted keys stays on
        // the backend connection test.
      }
    }
    setSaving(true)
    setError('')
    try {
      const payload = {
        name: agent.custom ? form.name.trim() : undefined,
        avatar: form.avatar.trim() || agent.emoji || agent.avatar,
        tags: cleanTags(form.tags),
        description: form.description.trim(),
        provider: agent.custom ? form.provider : undefined,
        apiBase: agent.custom && !isCliProvider ? form.apiBase.trim() : undefined,
        model: form.model.trim(),
        commandPath: isCliProvider ? form.commandPath.trim() : undefined,
        workingDir: isCliProvider ? form.workingDir.trim() : undefined,
        systemPrompt: form.systemPrompt.trim(),
        toolNames: form.toolNames,
      }
      if (agent.custom) {
        if (form.clearApiKey) {
          payload.apiKey = ''
        } else if (form.apiKey.trim()) {
          payload.apiKey = form.apiKey.trim()
        }
      }
      await onUpdateAgent(agent.name, payload)
      onClose()
    } catch (err) {
      setError(err.message || '保存联系人失败')
    } finally {
      setSaving(false)
    }
  }

  const handleDelete = async () => {
    if (deleting) return
    if (!window.confirm(`确定删除「${agent.name}」吗？历史会话不会被删除。`)) return
    setDeleting(true)
    setError('')
    try {
      await onDeleteAgent(agent.name)
      onClose()
    } catch (err) {
      setError(err.message || '删除联系人失败')
    } finally {
      setDeleting(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/15" onClick={onClose}>
      <div className="w-[540px] overflow-hidden rounded-2xl bg-white shadow-2xl" onClick={event => event.stopPropagation()}>
        <div className="flex items-center justify-between border-b border-[#dee0e3] px-5 py-4">
          <div className="flex items-center gap-2">
            <Edit3 size={17} className="text-[#3370ff]" />
            <h3 className="text-[15px] font-semibold text-slate-800">编辑联系人</h3>
          </div>
          <button onClick={onClose} className="rounded-lg p-1.5 text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-600" title="关闭">
            <X size={16} />
          </button>
        </div>

        <div className="max-h-[72vh] space-y-4 overflow-y-auto p-5">
          <div className="grid grid-cols-[72px_1fr] gap-3">
            <label className="block">
              <span className="mb-2 block text-xs font-medium text-slate-500">头像</span>
              <input
                value={form.avatar}
                onChange={event => setField('avatar', event.target.value)}
                maxLength={4}
                className="h-11 w-full rounded-xl border border-[#dee0e3] bg-slate-50 text-center text-xl outline-none transition-all focus:border-[#3370ff] focus:ring-2 focus:ring-blue-100"
              />
            </label>
            <label className="block">
              <span className="mb-2 block text-xs font-medium text-slate-500">名称</span>
              <input
                value={form.name}
                onChange={event => setField('name', event.target.value)}
                disabled={!agent.custom}
                className="h-11 w-full rounded-xl border border-[#dee0e3] bg-slate-50 px-3.5 text-sm font-medium text-slate-700 outline-none transition-all focus:border-[#3370ff] focus:ring-2 focus:ring-blue-100 disabled:text-slate-400"
              />
            </label>
          </div>

          <div className="block">
            <span className="mb-2 flex items-center gap-1.5 text-xs font-medium text-slate-500">
              <Tag size={12} />
              标签
            </span>
            <div className="rounded-xl border border-[#dee0e3] bg-slate-50 px-3 py-2.5 transition-all focus-within:border-[#3370ff] focus-within:ring-2 focus-within:ring-blue-100">
              <div className="flex min-h-8 flex-wrap items-center gap-1.5">
                {form.tags.map(tag => (
                  <span key={tag} className="inline-flex h-7 items-center gap-1 rounded-md border border-slate-200 bg-white px-2 text-[12px] font-medium text-slate-600">
                    {tag}
                    <button
                      type="button"
                      onClick={() => removeTag(tag)}
                      className="-mr-0.5 rounded p-0.5 text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-700"
                      title={`删除 ${tag}`}
                    >
                      <X size={12} />
                    </button>
                  </span>
                ))}
                <input
                  value={tagInput}
                  onChange={event => setTagInput(event.target.value)}
                  onKeyDown={handleTagInputKeyDown}
                  placeholder={form.tags.length ? '回车添加标签' : '输入标签后回车'}
                  className="h-7 min-w-[120px] flex-1 bg-transparent px-1 text-sm text-slate-700 outline-none placeholder:text-slate-400"
                />
              </div>
            </div>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {PRESET_TAGS.map(tag => {
                const active = form.tags.includes(tag)
                return (
                  <button
                    key={tag}
                    type="button"
                    disabled={active}
                    onClick={() => addTags(tag)}
                    className={`rounded-md border px-2 py-1 text-[11px] font-medium transition-colors ${
                      active
                        ? 'border-slate-200 bg-slate-100 text-slate-400'
                        : 'border-slate-200 bg-white text-slate-500 hover:border-[#3370ff] hover:text-[#3370ff]'
                    }`}
                  >
                    {tag}
                  </button>
                )
              })}
            </div>
          </div>

          <div className="rounded-xl border border-[#dee0e3] bg-white px-3 py-3">
            <div className="mb-3 flex items-center gap-1.5 text-xs font-medium text-slate-500">
              {isCliProvider ? <TerminalSquare size={13} /> : <Server size={13} />}
              连接配置
            </div>
            <div className="space-y-3">
              <label className="block">
                <span className="mb-2 block text-xs font-medium text-slate-500">平台类型</span>
                <select
                  value={form.provider}
                  onChange={event => {
                    const provider = event.target.value
                    setForm(prev => ({
                      ...prev,
                      provider,
                      apiKey: '',
                      clearApiKey: false,
                      toolNames: CLI_PROVIDERS.has(provider) ? CLI_DEFAULT_AGENTHUB_TOOLS : null,
                      commandPath: CLI_PROVIDERS.has(provider) ? prev.commandPath : '',
                      workingDir: CLI_PROVIDERS.has(provider) ? prev.workingDir : '',
                    }))
                    setError('')
                  }}
                  disabled={!canEditProviderConfig}
                  className="w-full rounded-xl border border-[#dee0e3] bg-slate-50 px-3.5 py-2.5 text-sm text-slate-700 outline-none transition-all focus:border-[#3370ff] focus:ring-2 focus:ring-blue-100 disabled:text-slate-400"
                >
                  {PROVIDER_OPTIONS.map(option => (
                    <option key={option.value} value={option.value}>{option.label}</option>
                  ))}
                </select>
              </label>

              {isCliProvider ? (
                <>
                <label className="block">
                  <span className="mb-2 block text-xs font-medium text-slate-500">CLI 命令路径</span>
                  <input
                    value={form.commandPath}
                    onChange={event => setField('commandPath', event.target.value)}
                    placeholder={form.provider === 'claude_code'
                      ? '例如 claude 或 C:\\Users\\you\\AppData\\Roaming\\npm\\claude.CMD'
                      : form.provider === 'gemini_cli'
                        ? '例如 gemini 或 %APPDATA%\\npm\\gemini.CMD'
                        : '例如 codex 或 C:\\Users\\you\\AppData\\Local\\OpenAI\\Codex\\bin\\codex.exe'}
                    className="w-full rounded-xl border border-[#dee0e3] bg-slate-50 px-3.5 py-2.5 text-sm text-slate-700 outline-none transition-all focus:border-[#3370ff] focus:ring-2 focus:ring-blue-100"
                  />
                  <span className="mt-1.5 block text-[11px] text-slate-400">
                    留空时使用全局配置、环境变量或自动探测；填写后优先使用这个联系人自己的命令路径。
                  </span>
                </label>
                <label className="block">
                  <span className="mb-2 block text-xs font-medium text-slate-500">工作区目录</span>
                  <input
                    value={form.workingDir}
                    onChange={event => setField('workingDir', event.target.value)}
                    placeholder="例如 D:\\MyProject\\agenthub\\workspace，留空使用项目 workspace"
                    className="w-full rounded-xl border border-[#dee0e3] bg-slate-50 px-3.5 py-2.5 text-sm text-slate-700 outline-none transition-all focus:border-[#3370ff] focus:ring-2 focus:ring-blue-100"
                  />
                  <span className="mt-1.5 block text-[11px] text-slate-400">
                    Codex CLI 会以这个目录作为 -C 工作根；Claude/Gemini CLI 会在这个目录启动。留空默认使用 AgentHub 项目内的 workspace。
                  </span>
                </label>
                </>
              ) : (
                <>
                  <label className="block">
                    <span className="mb-2 block text-xs font-medium text-slate-500">API Base</span>
                    <input
                      value={form.apiBase}
                      onChange={event => setField('apiBase', event.target.value)}
                      disabled={!canEditProviderConfig}
                      placeholder="例如 https://api.example.com/v1"
                      className="w-full rounded-xl border border-[#dee0e3] bg-slate-50 px-3.5 py-2.5 text-sm text-slate-700 outline-none transition-all focus:border-[#3370ff] focus:ring-2 focus:ring-blue-100 disabled:text-slate-400"
                    />
                  </label>
                  <label className="block">
                    <span className="mb-2 block text-xs font-medium text-slate-500">API Key</span>
                    <input
                      value={form.apiKey}
                      onChange={event => setField('apiKey', event.target.value)}
                      disabled={!canEditProviderConfig || form.clearApiKey}
                      placeholder="留空保留已保存密钥"
                      type="password"
                      className="w-full rounded-xl border border-[#dee0e3] bg-slate-50 px-3.5 py-2.5 text-sm text-slate-700 outline-none transition-all focus:border-[#3370ff] focus:ring-2 focus:ring-blue-100 disabled:text-slate-400"
                    />
                    <span className="mt-1.5 block text-[11px] text-slate-400">{apiKeyStatus}</span>
                    {canEditProviderConfig && (
                      <label className="mt-2 flex items-center gap-2 text-[12px] text-slate-500">
                        <input
                          type="checkbox"
                          checked={form.clearApiKey}
                          onChange={event => setField('clearApiKey', event.target.checked)}
                          className="h-3.5 w-3.5 rounded border-slate-300 text-[#3370ff] focus:ring-[#3370ff]"
                        />
                        清空已保存 API Key
                      </label>
                    )}
                  </label>
                </>
              )}
            </div>
          </div>

          <label className="block">
            <span className="mb-2 block text-xs font-medium text-slate-500">模型 / 标识</span>
            <input
              value={form.model}
              onChange={event => setField('model', event.target.value)}
              placeholder="例如 gpt-4o、codex、claude-sonnet"
              className="w-full rounded-xl border border-[#dee0e3] bg-slate-50 px-3.5 py-2.5 text-sm text-slate-700 outline-none transition-all focus:border-[#3370ff] focus:ring-2 focus:ring-blue-100"
            />
          </label>

          <label className="block">
            <span className="mb-2 block text-xs font-medium text-slate-500">备注</span>
            <textarea
              value={form.description}
              onChange={event => setField('description', event.target.value)}
              rows={3}
              className="w-full resize-none rounded-xl border border-[#dee0e3] bg-slate-50 px-3.5 py-2.5 text-sm text-slate-700 outline-none transition-all focus:border-[#3370ff] focus:ring-2 focus:ring-blue-100"
            />
          </label>

          <label className="block">
            <span className="mb-2 block text-xs font-medium text-slate-500">系统提示词</span>
            <textarea
              value={form.systemPrompt}
              onChange={event => setField('systemPrompt', event.target.value)}
              rows={4}
              className="w-full resize-none rounded-xl border border-[#dee0e3] bg-slate-50 px-3.5 py-2.5 text-sm text-slate-700 outline-none transition-all focus:border-[#3370ff] focus:ring-2 focus:ring-blue-100"
            />
          </label>

          <AgentToolSelector
            value={form.toolNames}
            defaultValue={defaultToolNames}
            nativeCapabilities={nativeCapabilities}
            provider={form.provider}
            onChange={value => setField('toolNames', value)}
            compact
          />

          <div className="grid grid-cols-3 gap-2">
            <div className="rounded-xl border border-[#dee0e3] bg-slate-50 px-3 py-2">
              <div className="flex items-center gap-1.5 text-[11px] text-slate-400">
                <MessageCircle size={12} />
                单聊任务
              </div>
              <div className="mt-1 text-[15px] font-semibold text-slate-800">{formatNumber(directTaskCount)}</div>
            </div>
            <div className="rounded-xl border border-[#dee0e3] bg-slate-50 px-3 py-2">
              <div className="flex items-center gap-1.5 text-[11px] text-slate-400">
                <Users size={12} />
                群聊
              </div>
              <div className="mt-1 text-[15px] font-semibold text-slate-800">{formatNumber(groupChatCount)}</div>
            </div>
            <div className="rounded-xl border border-[#dee0e3] bg-slate-50 px-3 py-2">
              <div className="flex items-center gap-1.5 text-[11px] text-slate-400">
                <Tag size={12} />
                标签
              </div>
              <div className="mt-1 text-[15px] font-semibold text-slate-800">{formatNumber(groupCount)}</div>
            </div>
          </div>

          {error && <div className="rounded-lg border border-red-100 bg-red-50 px-3 py-2 text-[12px] text-red-600">{error}</div>}
        </div>

        <div className="flex items-center justify-between border-t border-[#dee0e3] bg-slate-50 px-5 py-3">
          <button
            onClick={handleDelete}
            disabled={deleting}
            className="inline-flex items-center gap-2 rounded-lg px-3 py-2 text-sm text-red-500 transition-colors hover:bg-red-50 disabled:opacity-50"
          >
            <Trash2 size={14} />
            {deleting ? '处理中...' : '删除联系人'}
          </button>
          <div className="flex gap-2">
            <button onClick={onClose} className="rounded-lg px-4 py-2 text-sm text-slate-600 transition-colors hover:bg-slate-100">取消</button>
            <button onClick={handleSave} disabled={saving || !form.name.trim()} className="rounded-lg bg-[#3370ff] px-5 py-2 text-sm font-medium text-white shadow-sm transition-colors hover:bg-[#2860e1] disabled:opacity-50">
              {saving ? '保存中...' : '保存'}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
