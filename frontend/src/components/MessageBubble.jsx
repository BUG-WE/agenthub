import { memo, useEffect, useState } from 'react'
import { CheckCircle2, Circle, Code2, Download, ExternalLink, FileText, Globe2, Loader2, Maximize2, Pin, PinOff, Quote, RotateCcw } from 'lucide-react'
import MarkdownMessage from './MarkdownMessage'
import { HtmlThumbnail } from '../artifacts/HtmlPreview'
import AgentFoldCard from './AgentFoldCard'
import CopyButton from './CopyButton'
import PMNoteCard, { canRenderPMNote } from './PMNoteCard'
import ReasoningPanel from './ReasoningPanel'

function taskStatusSteps(status) {
  if (!status) return []
  if (Array.isArray(status)) return status
  return Array.isArray(status.steps) ? status.steps : []
}

function TaskStatusCard({ status }) {
  const steps = taskStatusSteps(status)
  if (!steps || steps.length === 0) return null
  const isArtifactGeneration = status?.kind === 'artifact_generation'
  if (isArtifactGeneration) return <ArtifactOperationRow status={status} />

  return (
    <div className="bg-white border border-[#dee0e3] rounded-xl p-4 space-y-2 min-w-[280px] shadow-sm">
      <div className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider mb-3">
        任务流水线
      </div>
      {steps.map((step, i) => {
        const isLast = i === steps.length - 1
        return (
          <div key={i} className="flex items-start gap-2.5">
            <div className="flex flex-col items-center shrink-0 pt-0.5">
              {step.status === 'success' && <CheckCircle2 size={14} className="text-emerald-500" />}
              {step.status === 'processing' && <Loader2 size={14} className="text-amber-500 animate-spin" />}
              {step.status === 'pending' && <Circle size={14} className="text-slate-300" />}
              {!isLast && <div className="w-px h-5 bg-[#dee0e3] mt-0.5" />}
            </div>
            <span className={`text-[13px] leading-5 ${
              step.status === 'processing' ? 'text-amber-700 font-medium' :
              step.status === 'success' ? 'text-slate-600' :
              'text-slate-400'
            }`}>
              {step.name}
            </span>
          </div>
        )
      })}
    </div>
  )
}

function ArtifactOperationRow({ status }) {
  const action = status?.action || (status?.artifactType === 'diff' ? '正在修改' : '正在创建')
  const filename = status?.filename || '产物'
  const additions = Number(status?.additions || 0)
  const deletions = Number(status?.deletions || 0)

  return (
    <div className="flex items-center gap-2 px-1 py-1 text-[13px] leading-5 text-slate-400">
      <Loader2 size={14} className="shrink-0 animate-spin text-slate-400" />
      <span className="shrink-0">{action}</span>
      <span className="min-w-0 truncate font-medium text-[#3370ff]">{filename}</span>
      <span className="shrink-0 font-medium text-emerald-600">+{additions}</span>
      <span className="shrink-0 font-medium text-red-500">-{deletions}</span>
    </div>
  )
}

function artifactItems(artifact) {
  if (!artifact) return []
  if (artifact.type === 'collection' && Array.isArray(artifact.items)) return artifact.items
  return [artifact]
}

function artifactBody(artifact) {
  return artifact.code || artifact.content || ''
}

function artifactIcon(type) {
  if (type === 'html') return Globe2
  if (type === 'file') return FileText
  return Code2
}

function artifactActionLabel(type) {
  if (type === 'diff') return '查看 Diff'
  if (type === 'html') return '打开预览'
  if (type === 'file') return '查看附件'
  return '查看源码'
}

function downloadFilenameFor(artifact) {
  const explicit = (artifact.filename || '').trim()
  if (explicit) return explicit
  const base = (artifact.title || 'agenthub-artifact').trim() || 'agenthub-artifact'
  if (artifact.type === 'html') {
    return /\.html?$/i.test(base) ? base : `${base.replace(/\.[^./\\]+$/, '')}.html`
  }
  return base.includes('.') ? base : `${base}.txt`
}

function downloadArtifact(artifact) {
  const body = artifactBody(artifact)
  const filename = downloadFilenameFor(artifact)
  const defaultMime = artifact.type === 'html' ? 'text/html;charset=utf-8' : 'text/plain;charset=utf-8'
  const mimeType = artifact.mimeType || defaultMime
  const blob = artifact.encoding === 'base64'
    ? new Blob([Uint8Array.from(atob(body), char => char.charCodeAt(0))], { type: mimeType })
    : new Blob([body], { type: mimeType })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}

function ArtifactCard({ artifact, onOpen }) {
  const Icon = artifactIcon(artifact.type)
  const body = artifactBody(artifact)
  const isHtml = artifact.type === 'html'
  const lines = body.split('\n').slice(0, 8)
  const canDownload = artifact.type === 'file' || artifact.type === 'html'

  return (
    <div className="bg-[#f8f9fb] border border-[#dee0e3] rounded-xl overflow-hidden shadow-sm min-w-[320px] max-w-full">
      <div className="flex items-center justify-between px-4 py-2.5 border-b border-[#dee0e3] bg-white/60">
        <div className="flex items-center gap-2 min-w-0">
          <Icon size={14} className="text-slate-500 shrink-0" />
          <span className="text-[12px] font-medium text-slate-600 truncate">{artifact.title || '未命名产物'}</span>
        </div>
        <span className="text-[10px] px-1.5 py-0.5 rounded-md bg-slate-100 text-slate-500 uppercase font-medium shrink-0 ml-2">
          {artifact.type}
        </span>
      </div>

      {isHtml ? (
        <HtmlThumbnail code={body} title={artifact.title} onClick={onOpen} />
      ) : (
        <pre className="px-4 py-3 text-[12px] text-slate-500 font-mono leading-5 overflow-hidden max-h-[140px] select-none">
          {body ? (
            <>
              {lines.map((line, i) => (
                <div key={i} className="flex">
                  <span className="text-slate-300 w-7 text-right mr-3 shrink-0 select-none">{i + 1}</span>
                  <span className="truncate">{line || ' '}</span>
                </div>
              ))}
              {body.split('\n').length > 8 && <span className="text-slate-400">...</span>}
            </>
          ) : (
            <span className="text-slate-400">附件内容将在详情中显示</span>
          )}
        </pre>
      )}

      <div className="px-4 py-2.5 border-t border-[#dee0e3] bg-white/40 flex items-center gap-3">
        <button
          onClick={onOpen}
          className="flex items-center gap-1.5 text-[12px] text-[#3370ff] hover:text-[#2860e1] font-medium transition-colors"
        >
          <Maximize2 size={12} />
          {artifactActionLabel(artifact.type)}
        </button>
        {body && (
          <CopyButton
            text={body}
            variant="compact"
            label="复制"
            title={artifact.type === 'diff' ? '复制 diff' : '复制代码'}
            size={12}
          />
        )}
        {canDownload && (
          <button
            onClick={() => downloadArtifact(artifact)}
            className="flex items-center gap-1.5 text-[12px] text-slate-500 hover:text-slate-700 font-medium transition-colors"
          >
            <Download size={12} />
            下载
          </button>
        )}
        <span className="text-[11px] text-slate-400 truncate">{artifact.filename || ''}</span>
      </div>
    </div>
  )
}

function messagePlainText(message) {
  return [
    message?.content || '',
    ...(artifactItems(message?.artifact).map(item => artifactBody(item))),
  ].filter(Boolean).join('\n\n')
}

function ReplyPreview({ snapshot, isUser, onJump }) {
  if (!snapshot) return null
  const preview = snapshot.content || (snapshot.has_artifact ? '[产物]' : snapshot.has_attachments ? '[附件]' : '')
  return (
    <button
      type="button"
      onClick={() => onJump?.(snapshot.id)}
      className={`max-w-full rounded-lg border-l-2 px-3 py-1.5 text-left transition-colors ${
        isUser
          ? 'bg-white/10 border-white/50 text-white/80 hover:bg-white/15'
          : 'bg-slate-50 border-[#3370ff] text-slate-500 hover:bg-slate-100'
      }`}
    >
      <div className={`text-[11px] font-medium ${isUser ? 'text-white/85' : 'text-[#3370ff]'}`}>
        回复 {snapshot.sender}
      </div>
      <div className="mt-0.5 line-clamp-2 text-[11px] leading-4">{preview}</div>
    </button>
  )
}

function DeploymentCard({ deployment, onOpen }) {
  const inline = deployment.inline || !deployment.url
  return (
    <div className="bg-white border border-emerald-200 rounded-xl p-4 shadow-sm min-w-[280px] max-w-full">
      <div className="flex items-center gap-2 mb-3">
        <span className="relative flex h-2.5 w-2.5">
          <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75" />
          <span className="relative inline-flex rounded-full h-2.5 w-2.5 bg-emerald-500" />
        </span>
        <span className="text-[11px] font-semibold text-emerald-700 uppercase tracking-wider">
          {inline ? '内联预览已就绪' : '预览已就绪'}
        </span>
      </div>
      {inline ? (
        <div className="text-[12px] text-slate-500 mb-3 leading-relaxed">
          {deployment.artifactTitle || '页面'} 已在沙箱中渲染，可放大查看。
        </div>
      ) : (
        <div className="text-[13px] text-slate-500 mb-3 font-mono truncate bg-slate-50 rounded-lg px-3 py-1.5 border border-[#dee0e3]">
          {deployment.url}
        </div>
      )}
      <button
        onClick={onOpen}
        className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-50 text-emerald-700 text-[12px] font-medium hover:bg-emerald-100 transition-colors"
      >
        <ExternalLink size={12} />
        打开预览
      </button>
    </div>
  )
}

function formatAttachmentSize(bytes) {
  if (!bytes) return ''
  if (bytes < 1024) return `${bytes}B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)}KB`
  return `${(bytes / 1024 / 1024).toFixed(1)}MB`
}

function AttachmentList({ attachments, isUser }) {
  if (!attachments || attachments.length === 0) return null
  const images = attachments.filter(a => a.kind === 'image' || (a.mime || '').startsWith('image/'))
  const files = attachments.filter(a => !(a.kind === 'image' || (a.mime || '').startsWith('image/')))
  const align = isUser ? 'items-end' : 'items-start'

  return (
    <div className={`flex flex-col gap-2 ${align}`}>
      {images.length > 0 && (
        <div className="flex flex-wrap gap-2 max-w-full">
          {images.map(img => (
            <a
              key={img.id}
              href={img.url}
              target="_blank"
              rel="noreferrer"
              title={img.filename}
              className="block rounded-xl overflow-hidden border border-[#dee0e3] bg-white shadow-sm hover:shadow-md transition-shadow"
            >
              <img
                src={img.url}
                alt={img.filename}
                loading="lazy"
                className="max-h-[240px] max-w-[320px] object-contain bg-slate-50"
              />
            </a>
          ))}
        </div>
      )}
      {files.map(f => (
        <a
          key={f.id}
          href={f.url}
          download={f.filename}
          className={`flex items-center gap-2.5 px-3 py-2 rounded-xl border max-w-[320px] transition-colors ${
            isUser
              ? 'bg-[#ECEAE6] border-[#DED9D2] text-[#1F1D1B] hover:bg-[#F6F4F1]'
              : 'bg-white border-[#dee0e3] text-slate-700 hover:bg-slate-50 shadow-sm'
          }`}
        >
          <FileText size={16} className={isUser ? 'text-[#6B6660] shrink-0' : 'text-slate-400 shrink-0'} />
          <div className="min-w-0 flex-1">
            <div className="text-[12px] font-medium truncate">{f.filename}</div>
            <div className={`text-[10px] ${isUser ? 'text-[#6B6660]' : 'text-slate-400'}`}>
              {formatAttachmentSize(f.size)}{f.mime ? ` · ${f.mime}` : ''}
            </div>
          </div>
          <Download size={13} className={isUser ? 'text-[#6B6660] shrink-0' : 'text-slate-400 shrink-0'} />
        </a>
      ))}
    </div>
  )
}

function agentVisualKey(sender) {
  const value = String(sender || '').toLowerCase()
  if (value.includes('bugwe')) return 'bugwe'
  if (value.includes('codex')) return 'codex'
  if (value.includes('claude')) return 'claude'
  if (value.includes('qwen')) return 'qwen'
  if (value.includes('orchestrator') || value.includes('agenthub') || value.includes('pm')) return 'orch'
  return 'agent'
}

const AGENT_AVATAR_BG = {
  bugwe: '#E8F2EA',
  codex: '#EAEEF6',
  claude: '#F3ECE5',
  qwen: '#E9F0EF',
  orch: '#F6E9E3',
  agent: '#FFFFFF',
  user: '#E6E9F0',
}

function inferMessageStatus({ content, taskStatus, artifact, deployment, reasoningStreaming, messageStreaming }) {
  const steps = taskStatusSteps(taskStatus)
  if (steps.some(step => step.status === 'processing')) return 'running'
  if (steps.some(step => step.status === 'failed')) return 'failed'
  if (steps.some(step => step.status === 'blocked')) return 'blocked'
  if (messageStreaming || reasoningStreaming || (!content && !artifact && !deployment)) return 'running'
  return 'ok'
}

function statusBadgeClass(status) {
  if (status === 'running') return 'bg-[#C96442] animate-pulse shadow-[0_0_0_0_rgba(201,100,66,0.5)]'
  if (status === 'ok') return 'bg-[#4F9D69]'
  if (status === 'failed') return 'bg-[#C2554D]'
  if (status === 'blocked') return 'bg-[#C08A2D]'
  return 'bg-[#9A938B]'
}

function agentTaskRole(message) {
  if (message.taskTitle) return message.taskTitle
  if (message.taskId) return message.taskId
  return ''
}

function MessageBubble({
  message,
  foldable = false,
  defaultCollapsed = false,
  onOpenArtifact,
  onOpenPreview,
  onReply,
  onTogglePin,
  onRegenerate,
  onJumpToMessage,
}) {
  const { sender, avatar, content, isUser, taskStatus, artifact, deployment, attachments, reasoning, replySnapshot, pinned, streaming: messageStreaming } = message
  const artifacts = artifactItems(artifact)
  const kind = message.kind || 'message'
  const isTaskPlan = kind === 'task_plan'
  const isNote = kind === 'note'
  const [collapsed, setCollapsed] = useState(Boolean(defaultCollapsed))
  // Reasoning is mid-stream when we have think text but the visible body has not started yet.
  const reasoningStreaming = !isUser && !content && Boolean(reasoning)

  useEffect(() => {
    setCollapsed(Boolean(defaultCollapsed))
  }, [message.id, defaultCollapsed])

  if (isTaskPlan) return null

  // Structured PM notices (summary / decision / failure / rework / cutoff)
  // render as purpose-built cards inline in the chat stream, without the
  // standard agent-bubble chrome (avatar, sender label, fold/collapse).
  // Falls through to the legacy text bubble below when meta is missing or
  // intentionally left as plain Markdown, such as plan_analysis.
  if (isNote && canRenderPMNote(message.meta)) {
    const subtype = message.meta.subtype
    const isInline = subtype === 'decision' || subtype === 'failure' || subtype === 'rework' || subtype === 'cutoff'
    return (
      <div id={`message-${message.id}`} className={`px-6 ${isInline ? 'py-1' : 'py-2.5'} scroll-mt-20`}>
        <div className="mx-auto w-full max-w-[840px]">
          <PMNoteCard message={message} />
        </div>
      </div>
    )
  }

  if (!isUser) {
    const collapsePreview = (content || reasoning || '').replace(/\s+/g, ' ').trim()
    const displaySender = isNote ? 'PM 调度器' : sender
    const displayAvatar = isNote ? '🤖' : avatar
    const visualKey = agentVisualKey(isNote ? 'PM 调度器' : sender)
    const status = inferMessageStatus({ content, taskStatus, artifact, deployment, reasoningStreaming, messageStreaming })
    const role = isNote ? '调度与复盘' : agentTaskRole(message)
    const streaming = status === 'running'
    const canToggle = Boolean(foldable || defaultCollapsed)
    const showCollapsedBody = canToggle && collapsed
    const foldBody = (
      <>
        {(reasoning || reasoningStreaming) && (
          <ReasoningPanel reasoning={reasoning} streaming={reasoningStreaming} />
        )}

        {replySnapshot && <ReplyPreview snapshot={replySnapshot} isUser={false} onJump={onJumpToMessage} />}

        {content && (
          <div className="text-[#1F1D1B]">
            <MarkdownMessage content={content} isUser={false} />
          </div>
        )}
      </>
    )

    return (
      <div id={`message-${message.id}`} className="group/message px-6 py-2.5 scroll-mt-20">
        <div className="mx-auto flex w-full max-w-[840px] items-start gap-2.5">
          <div className="relative mt-0.5 h-8 w-8 shrink-0">
            <span
              className="flex h-8 w-8 items-center justify-center rounded-full border border-[#ECE9E4] text-[17px]"
              style={{ backgroundColor: AGENT_AVATAR_BG[visualKey] }}
            >
              <span className="leading-none">{displayAvatar}</span>
            </span>
            <span className={`absolute -bottom-0.5 -right-0.5 h-[11px] w-[11px] rounded-full border-2 border-[#FAFAF9] ${statusBadgeClass(status)}`} />
          </div>

          <div className="min-w-0 flex-1 space-y-2">
            <div className="mt-px flex items-center gap-1.5 text-[12px] font-semibold text-[#6B6660]">
              <span>{displaySender}</span>
              {role && (
                <>
                  <span className="font-normal text-[#9A938B]">·</span>
                  <span className="min-w-0 truncate font-normal text-[#9A938B]">{role}</span>
                </>
              )}
            </div>

            <AgentFoldCard
              collapsed={showCollapsedBody}
              status={status}
              preview={collapsePreview}
              streaming={streaming}
              canToggle={canToggle}
              onToggle={() => setCollapsed(value => !value)}
            >
              {!showCollapsedBody && foldBody}
            </AgentFoldCard>

            {!showCollapsedBody && (
              <div className="flex items-center gap-1 opacity-0 transition-opacity group-hover/message:opacity-100">
                <button
                  type="button"
                  onClick={() => onReply?.(message)}
                  className="rounded-md p-1 text-[#9A938B] hover:bg-[#F6F4F1] hover:text-[#6B6660]"
                  title="回复"
                >
                  <Quote size={13} />
                </button>
                <button
                  type="button"
                  onClick={() => onTogglePin?.(message)}
                  className={`rounded-md p-1 hover:bg-[#F6F4F1] ${pinned ? 'text-[#1F1D1B]' : 'text-[#9A938B] hover:text-[#6B6660]'}`}
                  title={pinned ? '取消 Pin' : 'Pin'}
                >
                  {pinned ? <PinOff size={13} /> : <Pin size={13} />}
                </button>
                {!isNote && (
                  <button
                    type="button"
                    onClick={() => onRegenerate?.(message)}
                    className="rounded-md p-1 text-[#9A938B] hover:bg-[#F6F4F1] hover:text-[#6B6660]"
                    title="重新生成"
                  >
                    <RotateCcw size={13} />
                  </button>
                )}
                <CopyButton text={() => messagePlainText(message)} title="复制消息" />
              </div>
            )}

            {!showCollapsedBody && taskStatus && <TaskStatusCard status={taskStatus} />}
            {!showCollapsedBody && artifacts.map((item, index) => (
              <ArtifactCard
                key={item.id || `${item.title || item.type}-${index}`}
                artifact={item}
                onOpen={() => onOpenArtifact(item)}
              />
            ))}
            {!showCollapsedBody && deployment && !(deployment.inline || !deployment.url) && (
              <DeploymentCard deployment={deployment} onOpen={() => onOpenPreview(deployment)} />
            )}
          </div>
        </div>
      </div>
    )
  }

  return (
    <div id={`message-${message.id}`} className="group/message px-6 py-2 scroll-mt-20">
      <div className="mx-auto flex w-full max-w-[840px] flex-row-reverse items-start gap-2.5">
        <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full border border-[#ECE9E4] bg-[#E6E9F0] text-[15px] text-[#1F1D1B]">
          <span className="leading-none">{avatar}</span>
        </div>

        <div className="flex max-w-[640px] flex-col items-end space-y-1.5">

          <AttachmentList attachments={attachments} isUser={isUser} />

          <div className="flex flex-row-reverse items-center gap-1 opacity-0 transition-opacity group-hover/message:opacity-100">
            <button
              type="button"
              onClick={() => onReply?.(message)}
              className="rounded-md p-1 text-[#9A938B] hover:bg-white hover:text-[#6B6660]"
              title="回复"
            >
              <Quote size={13} />
            </button>
            <button
              type="button"
              onClick={() => onTogglePin?.(message)}
              className={`rounded-md p-1 hover:bg-white ${pinned ? 'text-[#1F1D1B]' : 'text-[#9A938B] hover:text-[#6B6660]'}`}
              title={pinned ? '取消 Pin' : 'Pin'}
            >
              {pinned ? <PinOff size={13} /> : <Pin size={13} />}
            </button>
            {!isUser && (
              <button
                type="button"
                onClick={() => onRegenerate?.(message)}
                className="rounded-md p-1 text-[#9A938B] hover:bg-white hover:text-[#6B6660]"
                title="重新生成"
              >
                <RotateCcw size={13} />
              </button>
            )}
            <CopyButton text={() => messagePlainText(message)} title="复制消息" />
          </div>

          {replySnapshot && <ReplyPreview snapshot={replySnapshot} isUser={isUser} onJump={onJumpToMessage} />}

          {content && (
            <div className="rounded-[14px] bg-[#ECEAE6] px-3.5 py-2.5 text-[14px] leading-6 text-[#1F1D1B]">
              <MarkdownMessage content={content} isUser={isUser} />
            </div>
          )}

          {taskStatus && <TaskStatusCard status={taskStatus} />}
          {artifacts.map((item, index) => (
            <ArtifactCard
              key={item.id || `${item.title || item.type}-${index}`}
              artifact={item}
              onOpen={() => onOpenArtifact(item)}
            />
          ))}
          {deployment && !(deployment.inline || !deployment.url) && (
            <DeploymentCard deployment={deployment} onOpen={() => onOpenPreview(deployment)} />
          )}
        </div>
      </div>
    </div>
  )
}

export default memo(MessageBubble)
