import { useEffect, useRef, useState } from 'react'
import { Send, Bot, RefreshCcw, Users, WifiOff } from 'lucide-react'
import MessageBubble from './MessageBubble'
import AttachmentPicker, { uploadFilesAsAttachments } from './AttachmentPicker'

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
    <div className="flex gap-3 px-6 py-3">
      <div className="w-8 h-8 rounded-lg bg-slate-100 shrink-0 animate-pulse" />
      <div className="space-y-2.5 flex-1 max-w-[60%]">
        <div className="h-3 bg-slate-100 rounded-full w-24 animate-pulse" />
        <div className="h-3 bg-slate-100 rounded-full w-full animate-pulse" />
        <div className="h-3 bg-slate-100 rounded-full w-3/4 animate-pulse" />
        <div className="h-3 bg-slate-100 rounded-full w-1/2 animate-pulse" />
      </div>
    </div>
  )
}

export default function ChatPanel({ session, agents, onSend, onOpenArtifact, onOpenPreview, connected, onReconnect }) {
  const [input, setInput] = useState('')
  const [attachments, setAttachments] = useState([])
  const bottomRef = useRef(null)

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [session?.messages])

  // Drop the pending attachment tray when the user switches sessions —
  // otherwise we'd silently send last session's files to the next chat.
  useEffect(() => {
    setAttachments([])
  }, [session?.id])

  const canSend = connected && (input.trim().length > 0 || attachments.length > 0)

  const handleSend = () => {
    if (!canSend) return
    onSend(input.trim(), null, attachments)
    setInput('')
    setAttachments([])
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

  const parentAgent = agents.find(a => a.id === session.parent_agent_id)
  const isGroup = session.parent_agent_id === 'orchestrator_group'
  const groupMembers = isGroup
    ? (session.group_agents || []).map(id => agents.find(a => a.id === id)).filter(Boolean)
    : []
  const lastMsg = session.messages[session.messages.length - 1]
  const isProcessing = session.task_status === 'processing'
  const showSkeleton = isProcessing && lastMsg && !lastMsg.isUser

  return (
    <div className="flex-1 flex flex-col bg-[#fafbfc] min-w-0">
      {/* ── Header ─────────────────────────────────────────────────────────── */}
      <div className="px-5 py-3.5 bg-white border-b border-[#dee0e3] shrink-0">
        <div className="flex items-center justify-between">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              {isGroup && <Users size={16} className="text-[#3370ff] shrink-0" />}
              <h2 className="text-[15px] font-semibold text-slate-800 truncate">{session.title}</h2>
              <StatusDot status={session.task_status} />
            </div>
            <div className="text-[12px] text-slate-400 mt-0.5 flex items-center gap-1.5">
              <span className={`inline-block w-1.5 h-1.5 rounded-full ${connected ? 'bg-emerald-400' : 'bg-red-400'}`} />
              {isGroup ? (
                <>
                  <span>🤖 Orchestrator · </span>
                  {groupMembers.map(m => (
                    <span key={m.id} className="inline-flex items-center gap-0.5" title={m.name}>
                      {m.emoji}
                    </span>
                  ))}
                  <span className="text-slate-300">群聊</span>
                </>
              ) : (
                <>
                  <span>{parentAgent?.emoji || '🤖'}</span>
                  <span>{parentAgent?.name || 'Agent'}</span>
                </>
              )}
            </div>
          </div>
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
      <div className="flex-1 overflow-y-auto py-4 space-y-1">
        {session.messages.length === 0 ? (
          <div className="flex items-center justify-center h-full">
            <p className="text-sm text-slate-400">发送第一条消息开始协作</p>
          </div>
        ) : (
          session.messages.map(msg => (
            <MessageBubble
              key={msg.id}
              message={msg}
              onOpenArtifact={onOpenArtifact}
              onOpenPreview={onOpenPreview}
            />
          ))
        )}
        {showSkeleton && <TypingSkeleton />}
        <div ref={bottomRef} />
      </div>

      {/* ── Input bar ──────────────────────────────────────────────────────── */}
      <div className="px-4 py-3 bg-white border-t border-[#dee0e3] shrink-0">
        <div className="bg-[#f5f6f7] rounded-xl px-3 py-2 border border-[#dee0e3] focus-within:border-[#3370ff] focus-within:ring-2 focus-within:ring-blue-100 transition-all">
          <AttachmentPicker
            attachments={attachments}
            onChange={setAttachments}
            disabled={!connected}
          />
          <div className="flex items-center gap-2">
            <input
              value={input}
              onChange={e => setInput(e.target.value)}
              onKeyDown={e => e.key === 'Enter' && !e.shiftKey && handleSend()}
              onPaste={handlePaste}
              placeholder={connected ? '输入消息或粘贴图片，Enter 发送...' : '正在连接后端...'}
              className="flex-1 bg-transparent text-sm text-slate-700 placeholder-slate-400 outline-none py-1"
            />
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
    </div>
  )
}
