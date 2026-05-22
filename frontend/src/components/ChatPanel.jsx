import { useEffect, useRef, useState } from 'react'
import { Send, Paperclip, AtSign, Bot } from 'lucide-react'
import MessageBubble from './MessageBubble'

export default function ChatPanel({ session, messages, onSend, onOpenArtifact, onOpenPreview }) {
  const [input, setInput] = useState('')
  const bottomRef = useRef(null)

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages])

  const handleSend = () => {
    if (!input.trim()) return
    onSend(input.trim())
    setInput('')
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
            <p className="text-xs text-gray-400 mt-0.5">{agentCount} 个 Agent 在线</p>
          </div>
          <div className="flex -space-x-2">
            {(session.agents || ['🤖']).map((a, i) => (
              <div key={i} className="w-7 h-7 rounded-full bg-gray-100 border-2 border-white flex items-center justify-center text-xs">
                {a}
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

      {/* Input */}
      <div className="px-6 py-4 bg-white/80 backdrop-blur-sm border-t border-gray-100">
        <div className="flex items-center gap-2 bg-gray-50 rounded-2xl px-4 py-2 border border-gray-200 focus-within:border-blue-300 focus-within:ring-2 focus-within:ring-blue-100 transition-all">
          <button className="p-1.5 text-gray-400 hover:text-gray-600 rounded-lg hover:bg-gray-100 transition-colors">
            <Paperclip size={18} />
          </button>
          <button className="p-1.5 text-gray-400 hover:text-blue-500 rounded-lg hover:bg-blue-50 transition-colors">
            <AtSign size={18} />
          </button>
          <input
            value={input}
            onChange={e => setInput(e.target.value)}
            onKeyDown={e => e.key === 'Enter' && !e.shiftKey && handleSend()}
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
