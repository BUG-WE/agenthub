import { useState } from 'react'
import { Search, ChevronDown, Plus, Hash, X, Users, Check } from 'lucide-react'

/* ── Status dot ─────────────────────────────────────────────────────────────── */
function StatusDot({ status }) {
  const base = 'inline-block w-2 h-2 rounded-full shrink-0'
  switch (status) {
    case 'processing': return <span className={`${base} bg-amber-400 animate-pulse`} />
    case 'success':   return <span className={`${base} bg-emerald-500`} />
    case 'failed':    return <span className={`${base} bg-red-500`} />
    default:          return <span className={`${base} bg-slate-300`} />
  }
}

/* ── Create Task Modal ──────────────────────────────────────────────────────── */
function CreateTaskModal({ agents, onSubmit, onClose }) {
  const [agentId, setAgentId] = useState(agents[0]?.id || '')
  const [title, setTitle] = useState('')

  const handleSubmit = () => {
    if (!title.trim() || !agentId) return
    onSubmit(agentId, title.trim())
    onClose()
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/15" onClick={onClose}>
      <div className="w-[380px] bg-white rounded-2xl shadow-2xl overflow-hidden" onClick={e => e.stopPropagation()}>
        <div className="px-5 py-4 border-b border-[#dee0e3] flex items-center justify-between">
          <h3 className="text-[15px] font-semibold text-slate-800">新建独立任务</h3>
          <button onClick={onClose} className="p-1.5 rounded-lg hover:bg-slate-100 text-slate-400 hover:text-slate-600 transition-colors"><X size={16} /></button>
        </div>
        <div className="p-5 space-y-4">
          <div>
            <label className="block text-xs font-medium text-slate-500 mb-2">选择父级 Agent</label>
            <div className="space-y-1">
              {agents.map(a => (
                <button key={a.id} onClick={() => setAgentId(a.id)}
                  className={`w-full flex items-center gap-3 px-3 py-2.5 rounded-xl text-left transition-all border ${
                    agentId === a.id ? 'border-[#3370ff] bg-[#e4edff]' : 'border-[#dee0e3] hover:border-slate-300 bg-white'
                  }`}>
                  <span className="text-lg">{a.emoji}</span>
                  <span className="text-sm font-medium text-slate-700">{a.name}</span>
                </button>
              ))}
            </div>
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-500 mb-2">任务描述</label>
            <input value={title} onChange={e => setTitle(e.target.value)} onKeyDown={e => e.key === 'Enter' && handleSubmit()}
              placeholder="例如：React 登录页开发" autoFocus
              className="w-full px-3.5 py-2.5 bg-slate-50 border border-[#dee0e3] rounded-xl text-sm text-slate-700 placeholder-slate-400 outline-none focus:border-[#3370ff] focus:ring-2 focus:ring-blue-100 transition-all" />
          </div>
        </div>
        <div className="px-5 py-3 bg-slate-50 border-t border-[#dee0e3] flex justify-end gap-2">
          <button onClick={onClose} className="px-4 py-2 rounded-lg text-sm text-slate-600 hover:bg-slate-100 transition-colors">取消</button>
          <button onClick={handleSubmit} disabled={!title.trim()}
            className="px-5 py-2 rounded-lg bg-[#3370ff] hover:bg-[#2860e1] text-white text-sm font-medium disabled:opacity-50 transition-all shadow-sm">创建任务</button>
        </div>
      </div>
    </div>
  )
}

/* ── Create Group Chat Modal ────────────────────────────────────────────────── */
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
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/15" onClick={onClose}>
      <div className="w-[400px] bg-white rounded-2xl shadow-2xl overflow-hidden" onClick={e => e.stopPropagation()}>
        <div className="px-5 py-4 border-b border-[#dee0e3] flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Users size={18} className="text-[#3370ff]" />
            <h3 className="text-[15px] font-semibold text-slate-800">创建群聊</h3>
          </div>
          <button onClick={onClose} className="p-1.5 rounded-lg hover:bg-slate-100 text-slate-400 hover:text-slate-600 transition-colors"><X size={16} /></button>
        </div>

        <div className="p-5 space-y-4">
          {/* Group name */}
          <div>
            <label className="block text-xs font-medium text-slate-500 mb-2">群聊名称</label>
            <input value={title} onChange={e => setTitle(e.target.value)} onKeyDown={e => e.key === 'Enter' && handleSubmit()}
              placeholder="例如：登录页全栈开发小组" autoFocus
              className="w-full px-3.5 py-2.5 bg-slate-50 border border-[#dee0e3] rounded-xl text-sm text-slate-700 placeholder-slate-400 outline-none focus:border-[#3370ff] focus:ring-2 focus:ring-blue-100 transition-all" />
          </div>

          {/* Agent multi-select */}
          <div>
            <label className="block text-xs font-medium text-slate-500 mb-2">选择参与 Agent ({selected.size} 个已选)</label>
            <div className="space-y-1 max-h-[240px] overflow-y-auto">
              {agents.map(a => {
                const isSel = selected.has(a.id)
                return (
                  <button key={a.id} onClick={() => toggleAgent(a.id)}
                    className={`w-full flex items-center gap-3 px-3 py-3 rounded-xl text-left transition-all border ${
                      isSel ? 'border-[#3370ff] bg-[#e4edff]' : 'border-[#dee0e3] hover:border-slate-300 bg-white'
                    }`}>
                    <span className="text-lg shrink-0">{a.emoji}</span>
                    <div className="flex-1 min-w-0">
                      <div className="text-[13px] font-medium text-slate-700">{a.name}</div>
                      <div className="text-[11px] text-slate-400 truncate">{a.tags.join(' · ')}</div>
                    </div>
                    <div className={`w-5 h-5 rounded-md border-2 flex items-center justify-center shrink-0 transition-all ${
                      isSel ? 'bg-[#3370ff] border-[#3370ff]' : 'border-[#dee0e3]'
                    }`}>
                      {isSel && <Check size={12} className="text-white" />}
                    </div>
                  </button>
                )
              })}
            </div>
          </div>
        </div>

        <div className="px-5 py-3 bg-slate-50 border-t border-[#dee0e3] flex justify-end gap-2">
          <button onClick={onClose} className="px-4 py-2 rounded-lg text-sm text-slate-600 hover:bg-slate-100 transition-colors">取消</button>
          <button onClick={handleSubmit} disabled={!title.trim() || selected.size === 0}
            className="px-5 py-2 rounded-lg bg-[#3370ff] hover:bg-[#2860e1] text-white text-sm font-medium disabled:opacity-50 transition-all shadow-sm">创建群聊</button>
        </div>
      </div>
    </div>
  )
}

/* ─── Main SessionList ──────────────────────────────────────────────────────── */
export default function SessionList({
  agents, sessions, activeId, expandedAgentId,
  onToggleAgent, onSelectSession, onCreateTask, onStartChat, onCreateGroup,
}) {
  const [search, setSearch] = useState('')
  const [showCreateModal, setShowCreateModal] = useState(false)
  const [showChatPicker, setShowChatPicker] = useState(false)
  const [showGroupModal, setShowGroupModal] = useState(false)
  const [targetAgentId, setTargetAgentId] = useState(null)

  const filteredAgents = search.trim()
    ? agents.filter(a =>
        a.name.toLowerCase().includes(search.toLowerCase()) ||
        a.tags.some(t => t.toLowerCase().includes(search.toLowerCase()))
      )
    : agents

  const groupSessions = sessions.filter(s => s.parent_agent_id === 'orchestrator_group')

  const handleCreateClick = (agentId) => {
    setTargetAgentId(agentId)
    setShowCreateModal(true)
  }

  return (
    <>
      <div className="w-[280px] border-r border-[#dee0e3] flex flex-col bg-[#f5f6f7] shrink-0">
        {/* ── Branding ────────────────────────────────────────────────────── */}
        <div className="px-4 pt-5 pb-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2.5">
              <div className="w-8 h-8 rounded-lg bg-[#3370ff] flex items-center justify-center shadow-sm shadow-blue-200">
                <span className="text-white font-bold text-[13px] tracking-tight">AH</span>
              </div>
              <div>
                <h1 className="text-[15px] font-semibold text-slate-800 leading-tight">AgentHub</h1>
                <p className="text-[11px] text-slate-400">多 Agent 协作平台</p>
              </div>
            </div>
            <button onClick={() => setShowChatPicker(true)}
              className="p-1.5 rounded-lg bg-white border border-[#dee0e3] hover:border-[#3370ff] hover:text-[#3370ff] text-slate-400 transition-all shadow-sm" title="新建单聊">
              <Plus size={16} />
            </button>
          </div>
        </div>

        {/* ── Search ──────────────────────────────────────────────────────── */}
        <div className="px-3 pb-3">
          <div className="relative">
            <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
            <input value={search} onChange={e => setSearch(e.target.value)} placeholder="搜索 Agent 或任务..."
              className="w-full pl-8 pr-3 py-2 bg-white border border-[#dee0e3] rounded-lg text-[13px] text-slate-700 placeholder-slate-400 outline-none focus:border-[#3370ff] focus:ring-1 focus:ring-blue-100 transition-all" />
          </div>
        </div>

        {/* ── AI 联系人 (single chat agents) ──────────────────────────────── */}
        <div className="px-4 py-1.5">
          <span className="text-[11px] font-medium text-slate-400 uppercase tracking-wider">AI 联系人</span>
        </div>

        <div className="flex-1 overflow-y-auto px-2 pb-2 space-y-0.5">
          {filteredAgents.map(agent => {
            const tasks = sessions.filter(s => s.parent_agent_id === agent.id)
            const isExpanded = expandedAgentId === agent.id
            const hasActive = tasks.some(t => t.id === activeId)

            return (
              <div key={agent.id}>
                <button onClick={() => onToggleAgent(agent.id)}
                  className={`w-full flex items-center gap-2.5 px-2.5 py-2.5 rounded-xl text-left transition-all group ${
                    hasActive ? 'bg-[#e4edff]' : 'hover:bg-white/60'
                  }`}>
                  <ChevronDown size={14} className={`text-slate-400 transition-transform duration-200 shrink-0 ${isExpanded ? '' : '-rotate-90'}`} />
                  <span className="text-lg shrink-0">{agent.emoji}</span>
                  <div className="flex-1 min-w-0">
                    <div className="text-[13px] font-medium text-slate-700 truncate">{agent.name}</div>
                    <div className="flex gap-1 mt-0.5">
                      {agent.tags.map(tag => (
                        <span key={tag} className="text-[10px] px-1.5 py-0.5 rounded-md bg-slate-200/70 text-slate-500 font-medium">{tag}</span>
                      ))}
                    </div>
                  </div>
                  <span className="text-[11px] text-slate-400 font-medium shrink-0">{tasks.length}</span>
                </button>

                <div className={`overflow-hidden transition-all duration-250 ease-out ${isExpanded ? 'max-h-[600px] opacity-100' : 'max-h-0 opacity-0'}`}>
                  <div className="ml-9 mr-1.5 mt-0.5 mb-1 space-y-0.5 border-l-2 border-[#dee0e3] pl-3">
                    {tasks.map(task => (
                      <button key={task.id} onClick={() => onSelectSession(task.id)}
                        className={`w-full flex items-center gap-2.5 px-2.5 py-2 rounded-lg text-left transition-all ${
                          activeId === task.id ? 'bg-[#e4edff]' : 'hover:bg-white/60'
                        }`}>
                        <Hash size={12} className={`shrink-0 ${activeId === task.id ? 'text-[#3370ff]' : 'text-slate-400'}`} />
                        <span className={`flex-1 text-[13px] truncate ${activeId === task.id ? 'text-[#3370ff] font-medium' : 'text-slate-600'}`}>{task.title}</span>
                        <StatusDot status={task.task_status} />
                      </button>
                    ))}
                    <button onClick={() => handleCreateClick(agent.id)}
                      className="w-full flex items-center gap-2.5 px-2.5 py-2 rounded-lg text-left text-[13px] text-slate-400 hover:text-[#3370ff] hover:bg-white/60 transition-all">
                      <Plus size={12} className="shrink-0" />
                      <span>新建独立任务</span>
                    </button>
                  </div>
                </div>
              </div>
            )
          })}

          {/* ── Divider ────────────────────────────────────────────────────── */}
          <div className="px-3 py-2">
            <div className="border-t border-[#dee0e3]" />
          </div>

          {/* ── 群聊 section ───────────────────────────────────────────────── */}
          <div className="px-2.5 py-1.5 flex items-center justify-between">
            <span className="text-[11px] font-medium text-slate-400 uppercase tracking-wider">群聊</span>
            <button onClick={() => setShowGroupModal(true)}
              className="flex items-center gap-1 text-[11px] text-slate-400 hover:text-[#3370ff] transition-colors font-medium">
              <Plus size={12} />
              创建群聊
            </button>
          </div>

          {groupSessions.length === 0 ? (
            <p className="px-4 py-3 text-[12px] text-slate-400 text-center">暂无群聊</p>
          ) : (
            groupSessions.map(task => (
              <button key={task.id} onClick={() => onSelectSession(task.id)}
                className={`w-full flex items-center gap-2.5 px-3 py-2.5 rounded-xl text-left transition-all ${
                  activeId === task.id ? 'bg-[#e4edff]' : 'hover:bg-white/60'
                }`}>
                <Users size={14} className={`shrink-0 ${activeId === task.id ? 'text-[#3370ff]' : 'text-slate-400'}`} />
                <span className={`flex-1 text-[13px] truncate ${activeId === task.id ? 'text-[#3370ff] font-medium' : 'text-slate-600'}`}>{task.title}</span>
                <StatusDot status={task.task_status} />
              </button>
            ))
          )}
        </div>

        {/* ── Bottom legend ────────────────────────────────────────────────── */}
        <div className="px-4 py-2.5 border-t border-[#dee0e3] bg-white/50">
          <div className="flex items-center gap-2 text-[11px] text-slate-400">
            <StatusDot status="processing" /><span>处理中</span>
            <StatusDot status="success" /><span>已完成</span>
            <StatusDot status="idle" /><span>待处理</span>
          </div>
        </div>
      </div>

      {/* ── Create task modal ──────────────────────────────────────────────── */}
      {showCreateModal && (
        <CreateTaskModal
          agents={targetAgentId ? agents.filter(a => a.id === targetAgentId) : agents}
          onSubmit={(agentId, title) => { onCreateTask(agentId, title); setShowCreateModal(false) }}
          onClose={() => setShowCreateModal(false)}
        />
      )}

      {/* ── Quick chat picker ──────────────────────────────────────────────── */}
      {showChatPicker && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/15" onClick={() => setShowChatPicker(false)}>
          <div className="w-[320px] bg-white rounded-2xl shadow-2xl overflow-hidden" onClick={e => e.stopPropagation()}>
            <div className="px-5 py-4 border-b border-[#dee0e3] flex items-center justify-between">
              <h3 className="text-[15px] font-semibold text-slate-800">新建单聊</h3>
              <button onClick={() => setShowChatPicker(false)} className="p-1.5 rounded-lg hover:bg-slate-100 text-slate-400 hover:text-slate-600 transition-colors"><X size={16} /></button>
            </div>
            <div className="p-3 space-y-1">
              {agents.map(agent => (
                <button key={agent.id} onClick={() => { onStartChat(agent.id); setShowChatPicker(false) }}
                  className="w-full flex items-center gap-3 px-3 py-3 rounded-xl text-left hover:bg-[#f5f6f7] transition-colors group">
                  <div className="w-9 h-9 rounded-lg bg-white border border-[#dee0e3] flex items-center justify-center text-lg shadow-sm group-hover:shadow-md transition-shadow">{agent.emoji}</div>
                  <div className="flex-1 min-w-0">
                    <div className="text-[13px] font-medium text-slate-700">{agent.name}</div>
                    <div className="text-[11px] text-slate-400 truncate">{agent.desc}</div>
                  </div>
                  <span className="text-slate-300 group-hover:text-[#3370ff] group-hover:translate-x-0.5 transition-all opacity-0 group-hover:opacity-100">→</span>
                </button>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* ── Create group modal ─────────────────────────────────────────────── */}
      {showGroupModal && (
        <CreateGroupModal
          agents={agents}
          onSubmit={(agentIds, title) => { onCreateGroup(agentIds, title); setShowGroupModal(false) }}
          onClose={() => setShowGroupModal(false)}
        />
      )}
    </>
  )
}
