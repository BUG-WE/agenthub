import { Edit3, MessageCircle, Tag, Trash2, Users, X } from 'lucide-react'
import { useState } from 'react'

function formatNumber(value) {
  return new Intl.NumberFormat('zh-CN').format(Number(value || 0))
}

function splitTags(value) {
  return String(value || '')
    .split(',')
    .map(tag => tag.trim())
    .filter(Boolean)
    .slice(0, 8)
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
    tags: (agent.tags || []).join(', '),
    description: agent.description || '',
    model: agent.model || '',
    systemPrompt: agent.systemPrompt || '',
  })
  const [saving, setSaving] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [error, setError] = useState('')

  const groupChatCount = sessions.filter(session =>
    session.type === 'group' &&
    ((session.agents || []).includes(agent.name) || (session.group_agents || []).includes(agent.id)),
  ).length
  const directTaskCount = sessions.filter(session => session.parent_agent_id === agent.id).length
  const groupCount = splitTags(form.tags).length

  const setField = (key, value) => {
    setForm(prev => ({ ...prev, [key]: value }))
    setError('')
  }

  const handleSave = async () => {
    if (saving) return
    setSaving(true)
    setError('')
    try {
      await onUpdateAgent(agent.name, {
        name: agent.custom ? form.name.trim() : undefined,
        avatar: form.avatar.trim() || agent.emoji || agent.avatar,
        tags: splitTags(form.tags),
        description: form.description.trim(),
        model: form.model.trim(),
        systemPrompt: form.systemPrompt.trim(),
      })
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

          <label className="block">
            <span className="mb-2 flex items-center gap-1.5 text-xs font-medium text-slate-500">
              <Tag size={12} />
              分组
            </span>
            <input
              value={form.tags}
              onChange={event => setField('tags', event.target.value)}
              placeholder="用逗号分隔，例如：代码, CLI Agent"
              className="w-full rounded-xl border border-[#dee0e3] bg-slate-50 px-3.5 py-2.5 text-sm text-slate-700 outline-none transition-all focus:border-[#3370ff] focus:ring-2 focus:ring-blue-100"
            />
          </label>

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
                分组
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
