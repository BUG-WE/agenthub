import { useEffect, useState } from 'react'
import { X, Search, User, Users } from 'lucide-react'
import { fetchAgents } from '../api'

const AGENT_ICONS = {
  'Orchestrator': '🤖',
  'BugWe': '🐛',
  'Claude': '🧠',
  'Codex': '🎨',
  'Qwen': '☁️',
}

const PROVIDER_LABELS = {
  'vllm': '本地 vLLM',
  'anthropic': 'Anthropic',
  'openai': 'OpenAI',
  'qwen': 'DashScope',
  'placeholder': '待配置',
}

export default function AgentPicker({ onSelect, onClose }) {
  const [agents, setAgents] = useState([])
  const [search, setSearch] = useState('')
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    fetchAgents()
      .then(data => {
        // Exclude Orchestrator from contact picker (only for group chat)
        setAgents(data.filter(a => a.name !== 'Orchestrator'))
      })
      .catch(err => console.error('Failed to fetch agents:', err))
      .finally(() => setLoading(false))
  }, [])

  const filtered = search.trim()
    ? agents.filter(a =>
        a.name.toLowerCase().includes(search.toLowerCase()) ||
        a.description.toLowerCase().includes(search.toLowerCase()) ||
        (a.tags || []).some(tag => tag.toLowerCase().includes(search.toLowerCase()))
      )
    : agents

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/20 backdrop-blur-sm animate-fade-in">
      <div className="w-[420px] bg-white rounded-3xl shadow-2xl overflow-hidden animate-scale-in">
        {/* Header */}
        <div className="px-6 py-5 border-b border-gray-100">
          <div className="flex items-center justify-between mb-4">
            <div className="flex items-center gap-2">
              <div className="w-8 h-8 rounded-xl bg-gradient-to-br from-blue-100 to-violet-100 flex items-center justify-center">
                <User size={16} className="text-blue-500" />
              </div>
              <h2 className="text-lg font-semibold text-gray-800">选择 Agent</h2>
            </div>
            <button
              onClick={onClose}
              className="p-2 rounded-xl hover:bg-gray-100 text-gray-400 hover:text-gray-600 transition-all"
            >
              <X size={18} />
            </button>
          </div>

          {/* Search */}
          <div className="relative">
            <Search size={16} className="absolute left-3.5 top-1/2 -translate-y-1/2 text-gray-400" />
            <input
              value={search}
              onChange={e => setSearch(e.target.value)}
              placeholder="搜索 Agent 名称..."
              autoFocus
              className="w-full pl-10 pr-4 py-2.5 bg-gray-50 border border-gray-200 rounded-xl text-sm text-gray-700 placeholder-gray-400 outline-none focus:border-blue-300 focus:ring-2 focus:ring-blue-100 transition-all"
            />
          </div>
        </div>

        {/* Agent list */}
        <div className="max-h-[420px] overflow-y-auto px-2 py-2">
          {loading ? (
            <div className="flex items-center justify-center py-16 text-gray-400 text-sm">
              加载中...
            </div>
          ) : filtered.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-16 text-gray-400">
              <Users size={32} className="mb-2 opacity-50" />
              <p className="text-sm">没有匹配的 Agent</p>
            </div>
          ) : (
            filtered.map(agent => (
              <button
                key={agent.name}
                onClick={() => onSelect(agent)}
                className="w-full flex items-center gap-4 px-4 py-3.5 rounded-2xl text-left hover:bg-gradient-to-r hover:from-blue-50 hover:to-violet-50 transition-all group"
              >
                {/* Avatar */}
                <div className="w-11 h-11 rounded-2xl bg-gradient-to-br from-gray-100 to-gray-200 flex items-center justify-center text-xl shrink-0 shadow-sm group-hover:shadow-md group-hover:scale-105 transition-all">
                  {AGENT_ICONS[agent.name] || agent.avatar || '🤖'}
                </div>

                {/* Info */}
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-semibold text-gray-800">{agent.name}</span>
                    <span className="text-[10px] px-1.5 py-0.5 rounded-full bg-gray-100 text-gray-500 font-medium">
                      {PROVIDER_LABELS[agent.provider] || agent.provider}
                    </span>
                  </div>
                  <p className="text-xs text-gray-400 mt-0.5 truncate">{agent.description}</p>
                  {(agent.tags || []).length > 0 && (
                    <div className="mt-1.5 flex flex-wrap gap-1">
                      {(agent.tags || []).slice(0, 3).map(tag => (
                        <span key={tag} className="rounded-md border border-gray-200 bg-white px-1.5 py-0.5 text-[10px] font-medium text-gray-500">
                          {tag}
                        </span>
                      ))}
                    </div>
                  )}
                </div>

                {/* Arrow hint */}
                <span className="text-gray-300 group-hover:text-blue-400 group-hover:translate-x-0.5 transition-all opacity-0 group-hover:opacity-100">
                  →
                </span>
              </button>
            ))
          )}
        </div>

        {/* Footer hint */}
        <div className="px-6 py-3 border-t border-gray-100 bg-gray-50/50">
          <p className="text-xs text-gray-400 text-center">
            选择一个 Agent 开始单聊，或在群聊中 @ 多个 Agent 协作
          </p>
        </div>
      </div>
    </div>
  )
}
