import { useEffect, useRef, useState, useMemo } from 'react'
import { Send, Paperclip, AtSign, Bot } from 'lucide-react'
import MessageBubble from './MessageBubble'
import { fetchAgents } from '../api'

const AGENT_ICONS = {
  'User': '👨‍💻',
  'Orchestrator': '🤖',
  'BugWe': '🐛',
  'Claude': '🧠',
  'Codex': '🎨',
  'Qwen': '☁️',
}

export default function ChatPanel({ session, messages, onSend, onOpenArtifact, onOpenPreview, connected }) {
  const [input, setInput] = useState('')
  const [agents, setAgents] = useState([])           // full agent list from API
  const [mentionOpen, setMentionOpen] = useState(false)
  const [mentionQuery, setMentionQuery] = useState('')
  const [mentionIdx, setMentionIdx] = useState(0)
  const [mentionAnchor, setMentionAnchor] = useState(0) // cursor position after '@'
  const bottomRef = useRef(null)
  const inputRef = useRef(null)

  // ── Load agents on mount ──────────────────────────────────────────────────
  useEffect(() => {
    fetchAgents()
      .then(setAgents)
      .catch(err => console.error('Failed to fetch agents:', err))
  }, [])

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages])

  // ── Filtered agents for mention picker ────────────────────────────────────
  const filteredAgents = useMemo(() => {
    if (!mentionQuery) return agents
    const q = mentionQuery.toLowerCase()
    return agents.filter(
      a => a.name.toLowerCase().includes(q) || a.description.toLowerCase().includes(q)
    )
  }, [agents, mentionQuery])

  // ── Input handler with @mention detection ─────────────────────────────────
  const handleInputChange = (e) => {
    const value = e.target.value
    const cursor = e.target.selectionStart
    setInput(value)

    // Find the last '@' before cursor that isn't part of a word
    const beforeCursor = value.slice(0, cursor)
    const atIdx = beforeCursor.lastIndexOf('@')

    // Only trigger mention if '@' is at start, after space, or after Chinese punctuation
    if (atIdx >= 0 && atIdx < cursor) {
      const charBeforeAt = atIdx > 0 ? beforeCursor[atIdx - 1] : ' '
      const isValidBoundary = charBeforeAt === ' ' || charBeforeAt === '\n' ||
        charBeforeAt === '，' || charBeforeAt === '。' || charBeforeAt === '；' ||
        charBeforeAt === '、' || charBeforeAt === '（' || charBeforeAt === '「'

      // Check no space between '@' and cursor (still typing the mention)
      const querySinceAt = beforeCursor.slice(atIdx + 1)
      const hasSpace = querySinceAt.includes(' ')

      if (isValidBoundary && !hasSpace) {
        setMentionOpen(true)
        setMentionQuery(querySinceAt)
        setMentionAnchor(atIdx)
        setMentionIdx(0)
        return
      }
    }

    setMentionOpen(false)
  }

  // ── Select an agent from the picker ──────────────────────────────────────
  const handleMentionSelect = (agent) => {
    const before = input.slice(0, mentionAnchor)
    const selEnd = inputRef.current?.selectionStart ?? (mentionAnchor + mentionQuery.length + 1)
    const after = input.slice(selEnd)
    const insertion = `@${agent.name} `
    setInput(`${before}${insertion}${after}`)
    setMentionOpen(false)
    const newCursor = before.length + insertion.length
    setTimeout(() => {
      if (inputRef.current) {
        inputRef.current.focus()
        inputRef.current.setSelectionRange(newCursor, newCursor)
      }
    }, 0)
  }

  // ── Keyboard navigation for mention picker ───────────────────────────────
  const handleKeyDown = (e) => {
    if (mentionOpen && filteredAgents.length > 0) {
      if (e.key === 'ArrowDown') {
        e.preventDefault()
        setMentionIdx(prev => Math.min(prev + 1, filteredAgents.length - 1))
        return
      }
      if (e.key === 'ArrowUp') {
        e.preventDefault()
        setMentionIdx(prev => Math.max(prev - 1, 0))
        return
      }
      if (e.key === 'Enter' || e.key === 'Tab') {
        e.preventDefault()
        handleMentionSelect(filteredAgents[mentionIdx])
        return
      }
      if (e.key === 'Escape') {
        e.preventDefault()
        setMentionOpen(false)
        return
      }
    }

    if (e.key === 'Enter' && !e.shiftKey && !mentionOpen) {
      handleSend()
    }
  }

  const handleSend = () => {
    if (!input.trim()) return
    onSend(input.trim())
    setInput('')
    setMentionOpen(false)
  }

  if (!session) {
    return (
      <div className="flex-1 flex items-center justify-center bg-gradient-to-br from-gray-50 to-slate-100">
        <div className="text-center space-y-3">
          <div className="w-16 h-16 rounded-2xl bg-gradient-to-br from-blue-100 to-violet-100 flex items-center justify-center mx-auto">
            <Bot size={28} className="text-blue-500" />
          </div>
          <p className="text-gray-400 text-sm">选择一个会话开始协作</p>
        </div>
      </div>
    )
  }

  const agentCount = session.agents?.length || 1

  return (
    <div className="flex-1 flex flex-col bg-gradient-to-br from-gray-50 to-slate-50">
      {/* Header */}
      <div className="px-6 py-4 bg-white/80 backdrop-blur-sm border-b border-gray-100">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-base font-semibold text-gray-800">{session.title}</h2>
            <p className="text-xs text-gray-400 mt-0.5">
              <span className={`inline-block w-1.5 h-1.5 rounded-full mr-1 ${connected ? 'bg-green-400' : 'bg-red-400'}`} />
              {agentCount} 个 Agent {connected ? '在线' : '离线'}
            </p>
          </div>
          <div className="flex -space-x-2">
            {(session.agents || ['🤖']).map((a, i) => (
              <div key={i} className="w-7 h-7 rounded-full bg-gradient-to-br from-gray-100 to-gray-200 border-2 border-white flex items-center justify-center text-xs" title={a}>
                {AGENT_ICONS[a] || a.charAt(0)}
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Messages */}
      <div className="flex-1 overflow-y-auto px-6 py-4 space-y-4">
        {messages.map(msg => (
          <MessageBubble
            key={msg.id}
            message={msg}
            onOpenArtifact={onOpenArtifact}
            onOpenPreview={onOpenPreview}
          />
        ))}
        <div ref={bottomRef} />
      </div>

      {/* Input area */}
      <div className="relative px-6 py-4 bg-white/80 backdrop-blur-sm border-t border-gray-100">
        {/* Mention picker */}
        {mentionOpen && filteredAgents.length > 0 && (
          <div className="absolute bottom-full left-6 right-6 mb-2 bg-white border border-gray-200 rounded-2xl shadow-xl overflow-hidden z-50 animate-slide-in">
            <div className="px-4 py-2.5 border-b border-gray-100 text-xs text-gray-400 font-medium">
              选择要 @ 的 Agent
            </div>
            <div className="max-h-48 overflow-y-auto py-1">
              {filteredAgents.map((agent, i) => (
                <button
                  key={agent.name}
                  onClick={() => handleMentionSelect(agent)}
                  className={`w-full flex items-center gap-3 px-4 py-2.5 text-left transition-colors ${
                    i === mentionIdx
                      ? 'bg-blue-50 border-l-2 border-blue-500'
                      : 'hover:bg-gray-50 border-l-2 border-transparent'
                  }`}
                >
                  <span className="text-lg w-8 text-center">{agent.avatar}</span>
                  <div className="flex-1 min-w-0">
                    <div className="text-sm font-medium text-gray-800">{agent.name}</div>
                    <div className="text-xs text-gray-400 truncate">{agent.description}</div>
                  </div>
                  <span className="text-[10px] px-1.5 py-0.5 rounded-full bg-gray-100 text-gray-500">
                    {agent.provider}
                  </span>
                </button>
              ))}
            </div>
          </div>
        )}

        <div className="flex items-center gap-2 bg-gray-50 rounded-2xl px-4 py-2 border border-gray-200 focus-within:border-blue-300 focus-within:ring-2 focus-within:ring-blue-100 transition-all">
          <button className="p-1.5 text-gray-400 hover:text-gray-600 rounded-lg hover:bg-gray-100 transition-colors">
            <Paperclip size={18} />
          </button>
          <button
            onClick={() => {
              // Trigger @mention manually: insert '@' and open picker
              const cursor = inputRef.current?.selectionStart || input.length
              const before = input.slice(0, cursor)
              const after = input.slice(cursor)
              setInput(`${before}@${after}`)
              setMentionOpen(true)
              setMentionQuery('')
              setMentionAnchor(cursor)
              setMentionIdx(0)
              setTimeout(() => {
                inputRef.current?.focus()
                inputRef.current?.setSelectionRange(cursor + 1, cursor + 1)
              }, 0)
            }}
            className={`p-1.5 rounded-lg transition-colors ${
              mentionOpen
                ? 'text-blue-500 bg-blue-50'
                : 'text-gray-400 hover:text-blue-500 hover:bg-blue-50'
            }`}
            title="@ 召唤 Agent"
          >
            <AtSign size={18} />
          </button>
          <input
            ref={inputRef}
            value={input}
            onChange={handleInputChange}
            onKeyDown={handleKeyDown}
            placeholder="输入消息，@ 可召唤 Agent..."
            className="flex-1 bg-transparent text-sm text-gray-700 placeholder-gray-400 outline-none py-1"
          />
          <button
            onClick={handleSend}
            disabled={!input.trim()}
            className={`p-2 rounded-xl transition-all ${
              input.trim()
                ? 'bg-gradient-to-r from-blue-500 to-blue-600 text-white shadow-md shadow-blue-200 hover:scale-105'
                : 'bg-gray-200 text-gray-400'
            }`}
          >
            <Send size={16} />
          </button>
        </div>
      </div>
    </div>
  )
}
